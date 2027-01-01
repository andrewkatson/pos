package com.example.positiveonlysocial.models.viewmodels

import android.util.Log
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.example.positiveonlysocial.api.ApiErrors
import com.example.positiveonlysocial.api.PositiveOnlySocialAPI
import com.example.positiveonlysocial.data.auth.GoogleSignInFailure
import com.example.positiveonlysocial.data.auth.PasskeyFailure
import com.example.positiveonlysocial.data.constants.Constants
import com.example.positiveonlysocial.data.model.FinishAddingPasskeyRequest
import com.example.positiveonlysocial.data.model.Passkey
import com.example.positiveonlysocial.data.model.PasskeysResponse
import com.example.positiveonlysocial.data.model.StartAddingPasskeyRequest
import com.example.positiveonlysocial.data.model.UserSession
import com.example.positiveonlysocial.data.security.KeychainHelperProtocol
import com.google.gson.JsonObject
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import retrofit2.Response

private const val TAG = "PasskeysViewModel"

/** Lists, adds and removes the signed-in account's passkeys (issue #694). Reached from Settings. */
class PasskeysViewModel(
    private val api: PositiveOnlySocialAPI,
    private val keychainHelper: KeychainHelperProtocol,
    private val account: String = "userSessionToken",
    private val now: () -> Long = System::currentTimeMillis,
) : ViewModel() {

    /** Null until loaded; adding needs to know what the account confirms with. */
    private val _list = MutableStateFlow<PasskeysResponse?>(null)
    val list: StateFlow<PasskeysResponse?> = _list.asStateFlow()

    private val _loadFailed = MutableStateFlow(false)
    val loadFailed: StateFlow<Boolean> = _loadFailed.asStateFlow()

    private val _isBusy = MutableStateFlow(false)
    val isBusy: StateFlow<Boolean> = _isBusy.asStateFlow()

    private val _errorMessage = MutableStateFlow<String?>(null)
    val errorMessage: StateFlow<String?> = _errorMessage.asStateFlow()

    private val _statusMessage = MutableStateFlow<String?>(null)
    val statusMessage: StateFlow<String?> = _statusMessage.asStateFlow()

    /** Whether the add dialog is open, and what went wrong in it. */
    private val _isAdding = MutableStateFlow(false)
    val isAdding: StateFlow<Boolean> = _isAdding.asStateFlow()

    private val _addErrorMessage = MutableStateFlow<String?>(null)
    val addErrorMessage: StateFlow<String?> = _addErrorMessage.asStateFlow()

    /**
     * Once the backend has accepted the confirmation its go-ahead is kept, so
     * closing the system sheet and trying again doesn't ask for everything a
     * second time (a two-factor code can't be reused).
     */
    private val _approval = MutableStateFlow<Approval?>(null)
    val approval: StateFlow<Approval?> = _approval.asStateFlow()

    class Approval(val options: JsonObject, val expires: Long)

    private class ShownError(message: String) : Exception(message)

    private val service = "positive-only-social.Positive-Only-Social"

    private fun token(): String =
        keychainHelper.load(UserSession::class.java, service, account)?.sessionToken
            ?: throw ShownError("You must be logged in to manage passkeys.")

    private fun <T> Response<T>.orThrow(fallback: String): T {
        val body = body()
        if (isSuccessful && body != null) return body
        val message = ApiErrors.messageFor(this, fallback)
        throw ShownError(if (message == Constants.GOOGLE_SIGN_IN_UNAVAILABLE) GOOGLE_UNAVAILABLE else message)
    }

    private fun messageFor(e: Exception, fallback: String): String = when (e) {
        is ShownError, is PasskeyFailure, is GoogleSignInFailure -> e.message ?: fallback
        else -> {
            Log.e(TAG, fallback, e)
            ApiErrors.messageFor(e, fallback)
        }
    }

    fun clearError() {
        _errorMessage.value = null
    }

    fun load() {
        _loadFailed.value = false
        viewModelScope.launch {
            try {
                _list.value = api.getPasskeys(token()).orThrow(LOAD_FAILED)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _loadFailed.value = true
                _errorMessage.value = messageFor(e, LOAD_FAILED)
            }
        }
    }

    fun remove(passkey: Passkey) {
        if (_isBusy.value) return
        _isBusy.value = true
        _statusMessage.value = null
        viewModelScope.launch {
            try {
                api.deletePasskey(token(), passkey.passkeyId).orThrow(REMOVE_FAILED)
                _list.value = _list.value?.let { list ->
                    list.copy(passkeys = list.passkeys.filter { it.passkeyId != passkey.passkeyId })
                }
                _statusMessage.value = "Removed \"${passkey.name}\". It may still show up in your " +
                    "password manager; you can delete it there too."
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _errorMessage.value = messageFor(e, REMOVE_FAILED)
            } finally {
                _isBusy.value = false
            }
        }
    }

    fun startAdding() {
        _statusMessage.value = null
        _isAdding.value = true
    }

    fun stopAdding() {
        if (_isBusy.value) return
        _isAdding.value = false
        _approval.value = null
        _addErrorMessage.value = null
    }

    /**
     * Confirms it's the owner, then lets the device make the passkey.
     *
     * [password] or [googleIdToken] is the proof; neither is used once the
     * backend has given its go-ahead. [googleIdToken] is handed the nonce for
     * Google to sign. [code] is ignored unless two-factor is on.
     * [createPasskey] shows the system sheet.
     */
    fun add(
        name: String,
        password: String?,
        googleIdToken: (suspend (nonce: String) -> String)?,
        code: String,
        isRecoveryCode: Boolean,
        createPasskey: suspend (JsonObject) -> JsonObject,
    ) {
        if (_isBusy.value) return
        _addErrorMessage.value = null
        _approval.value?.let {
            if (it.expires <= now()) {
                _approval.value = null
                _addErrorMessage.value = "That took a while, so please confirm it's you again."
                return
            }
        }
        _isBusy.value = true
        viewModelScope.launch {
            try {
                val token = token()
                val options = _approval.value?.options ?: run {
                    val needsCode = _list.value?.totpEnabled == true
                    val trimmed = code.trim()
                    val answer = api.startAddingPasskey(
                        token,
                        StartAddingPasskeyRequest(
                            password = password,
                            idToken = googleIdToken?.let {
                                it(api.getPasskeyGoogleNonce(token).orThrow(ADD_FAILED).nonce)
                            },
                            totpCode = trimmed.takeIf { needsCode && !isRecoveryCode },
                            recoveryCode = trimmed.lowercase().takeIf { needsCode && isRecoveryCode },
                        )
                    ).orThrow(ADD_FAILED)
                    _approval.value = Approval(answer.publicKey, now() + APPROVAL_LIFETIME_MS)
                    answer.publicKey
                }
                val credential = createPasskey(options)
                // Presenting the passkey uses the go-ahead up, whatever the answer.
                _approval.value = null
                val passkey = api.finishAddingPasskey(token, FinishAddingPasskeyRequest(credential, name.trim()))
                    .orThrow(ADD_FAILED).passkey
                _list.value = _list.value?.let { it.copy(passkeys = it.passkeys + passkey) }
                _statusMessage.value = "Added \"${passkey.name}\". You can now sign in with it."
                _isAdding.value = false
            } catch (e: CancellationException) {
                throw e
            } catch (e: GoogleSignInFailure.Cancelled) {
                // Closing Google's sheet is a choice, not a failure.
            } catch (e: Exception) {
                _addErrorMessage.value = messageFor(e, ADD_FAILED)
            } finally {
                _isBusy.value = false
            }
        }
    }

    companion object {
        /**
         * How long the backend's go-ahead lasts (PASSKEY_CHALLENGE_MINUTES, 5),
         * less a margin for the system sheet itself.
         */
        const val APPROVAL_LIFETIME_MS = 4 * 60 * 1000L

        /** Mirrors MAX_PASSKEY_NAME_LENGTH. */
        const val MAX_NAME_LENGTH = 50

        private const val LOAD_FAILED = "Could not load your passkeys."
        private const val REMOVE_FAILED = "Could not remove that passkey."
        private const val ADD_FAILED = "Could not add a passkey."
        private const val GOOGLE_UNAVAILABLE = "Google sign-in isn't available right now. Please try again later."

        /** Authenticator codes are 6 digits; recovery codes are 10 hex characters. */
        fun isCodeValid(code: String, isRecoveryCode: Boolean): Boolean =
            Regex(if (isRecoveryCode) "[0-9a-fA-F]{10}" else "[0-9]{6}").matches(code.trim())
    }
}
