package com.example.positiveonlysocial.data.auth

import android.content.Context
import android.os.Build
import android.util.Log
import androidx.credentials.CreatePublicKeyCredentialRequest
import androidx.credentials.CreatePublicKeyCredentialResponse
import androidx.credentials.CredentialManager
import androidx.credentials.GetCredentialRequest
import androidx.credentials.GetPublicKeyCredentialOption
import androidx.credentials.PublicKeyCredential
import androidx.credentials.exceptions.CreateCredentialCancellationException
import androidx.credentials.exceptions.CreateCredentialException
import androidx.credentials.exceptions.GetCredentialCancellationException
import androidx.credentials.exceptions.GetCredentialException
import androidx.credentials.exceptions.NoCredentialException
import androidx.credentials.exceptions.domerrors.InvalidStateError
import androidx.credentials.exceptions.publickeycredential.CreatePublicKeyCredentialDomException
import com.google.gson.JsonObject
import com.google.gson.JsonParser
import java.util.Base64
import java.util.UUID

private const val TAG = "PasskeyProvider"

/** What can go wrong between our screens and the system's passkey sheet (issue #694). */
sealed class PasskeyFailure(message: String) : Exception(message) {
    /** The user closed the sheet: a choice, not a failure. */
    object Cancelled : PasskeyFailure("No passkey was saved. Try again when you're ready.")
    object AlreadyExists : PasskeyFailure("This device already has a passkey for your account.")
    object NoPasskey : PasskeyFailure("There's no passkey for Vibes on this device. Please use another way to sign in.")
    object Failed : PasskeyFailure("Your device couldn't use a passkey right now. Please try again.")
}

/**
 * Creates and uses passkeys. Options and answers are the WebAuthn spec's JSON
 * form, which Credential Manager and the backend both speak, so they are passed
 * along untouched.
 *
 * An interface so that previews and tests never try to drive a real sheet.
 */
interface PasskeyProviding {
    /** False where Android has no passkeys; everything that needs one is then hidden. */
    val isSupported: Boolean

    suspend fun create(context: Context, options: JsonObject): JsonObject

    suspend fun signIn(context: Context, options: JsonObject): JsonObject
}

/**
 * The real thing, through Credential Manager. Android only lets this app use
 * smiling.social passkeys because that site's `.well-known/assetlinks.json`
 * grants it `delegate_permission/common.get_login_creds`.
 */
class PasskeyProvider(
    private val credentialManagerFactory: (Context) -> CredentialManager = { CredentialManager.create(it) },
    sdk: Int = Build.VERSION.SDK_INT,
) : PasskeyProviding {

    // The app runs on Android 8, where Credential Manager has no passkeys.
    override val isSupported: Boolean = sdk >= Build.VERSION_CODES.P

    override suspend fun create(context: Context, options: JsonObject): JsonObject {
        val activity = context.findActivity() ?: throw PasskeyFailure.Failed
        val response = try {
            credentialManagerFactory(activity)
                .createCredential(activity, CreatePublicKeyCredentialRequest(options.toString()))
        } catch (e: CreateCredentialException) {
            Log.w(TAG, "Could not create a passkey: ${e.type}", e)
            throw failureFor(e)
        }
        return (response as? CreatePublicKeyCredentialResponse)?.registrationResponseJson.parsed()
    }

    override suspend fun signIn(context: Context, options: JsonObject): JsonObject {
        val activity = context.findActivity() ?: throw PasskeyFailure.Failed
        val request = GetCredentialRequest(listOf(GetPublicKeyCredentialOption(options.toString())))
        val response = try {
            credentialManagerFactory(activity).getCredential(activity, request)
        } catch (e: GetCredentialException) {
            Log.w(TAG, "Could not use a passkey: ${e.type}", e)
            throw failureFor(e)
        }
        return (response.credential as? PublicKeyCredential)?.authenticationResponseJson.parsed()
    }

    private fun String?.parsed(): JsonObject =
        this?.let { JsonParser.parseString(it).asJsonObject } ?: throw PasskeyFailure.Failed

    companion object {
        internal fun failureFor(e: CreateCredentialException): PasskeyFailure = when {
            e is CreateCredentialCancellationException -> PasskeyFailure.Cancelled
            // What the spec answers when an excluded credential is already there.
            e is CreatePublicKeyCredentialDomException && e.domError is InvalidStateError ->
                PasskeyFailure.AlreadyExists
            else -> PasskeyFailure.Failed
        }

        internal fun failureFor(e: GetCredentialException): PasskeyFailure = when (e) {
            is GetCredentialCancellationException -> PasskeyFailure.Cancelled
            is NoCredentialException -> PasskeyFailure.NoPasskey
            else -> PasskeyFailure.Failed
        }
    }
}

/**
 * Stands in for the device in previews and tests. It remembers the last passkey
 * it made and signs nothing; StatefulStubbedAPI checks no signatures.
 */
class StubbedPasskeyProvider : PasskeyProviding {
    private var credentialId: String? = null

    override val isSupported: Boolean = true

    override suspend fun create(context: Context, options: JsonObject): JsonObject {
        val id = UUID.randomUUID().toString()
        credentialId = id
        return credential(id, options)
    }

    override suspend fun signIn(context: Context, options: JsonObject): JsonObject =
        credential(credentialId ?: throw PasskeyFailure.NoPasskey, options)

    private fun credential(id: String, options: JsonObject): JsonObject {
        val clientData = """{"challenge":"${options["challenge"].asString}"}"""
        val encoded = Base64.getUrlEncoder().withoutPadding().encodeToString(clientData.toByteArray())
        return JsonObject().apply {
            addProperty("id", id)
            addProperty("rawId", id)
            addProperty("type", "public-key")
            add("response", JsonObject().apply { addProperty("clientDataJSON", encoded) })
        }
    }
}
