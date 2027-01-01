package com.example.positiveonlysocial.data.auth

import android.content.Context
import androidx.credentials.exceptions.CreateCredentialCancellationException
import androidx.credentials.exceptions.CreateCredentialUnknownException
import androidx.credentials.exceptions.GetCredentialCancellationException
import androidx.credentials.exceptions.GetCredentialUnknownException
import androidx.credentials.exceptions.NoCredentialException
import androidx.credentials.exceptions.domerrors.InvalidStateError
import androidx.credentials.exceptions.domerrors.NotAllowedError
import androidx.credentials.exceptions.publickeycredential.CreatePublicKeyCredentialDomException
import com.google.gson.JsonObject
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.mockito.kotlin.mock

/** The parts of passkeys (issue #694) that don't need the system's own sheet. */
class PasskeyProviderTest {

    @Test
    fun `passkeys need Android 9`() {
        assertFalse(PasskeyProvider(sdk = 26).isSupported)
        assertFalse(PasskeyProvider(sdk = 27).isSupported)
        assertTrue(PasskeyProvider(sdk = 28).isSupported)
    }

    @Test
    fun `a context with no activity is a reported failure, not a crash`() = runTest {
        val provider = PasskeyProvider(sdk = 35)
        for (call in listOf<suspend () -> Any>(
            { provider.create(mock<Context>(), JsonObject()) },
            { provider.signIn(mock<Context>(), JsonObject()) },
        )) {
            try {
                call()
                throw AssertionError("expected Failed")
            } catch (e: PasskeyFailure) {
                assertEquals(PasskeyFailure.Failed, e)
            }
        }
    }

    @Test
    fun `system errors are translated`() {
        assertEquals(PasskeyFailure.Cancelled, PasskeyProvider.failureFor(CreateCredentialCancellationException()))
        assertEquals(
            PasskeyFailure.AlreadyExists,
            PasskeyProvider.failureFor(CreatePublicKeyCredentialDomException(InvalidStateError()))
        )
        assertEquals(
            PasskeyFailure.Failed,
            PasskeyProvider.failureFor(CreatePublicKeyCredentialDomException(NotAllowedError()))
        )
        assertEquals(PasskeyFailure.Failed, PasskeyProvider.failureFor(CreateCredentialUnknownException()))

        assertEquals(PasskeyFailure.Cancelled, PasskeyProvider.failureFor(GetCredentialCancellationException()))
        assertEquals(PasskeyFailure.NoPasskey, PasskeyProvider.failureFor(NoCredentialException()))
        assertEquals(PasskeyFailure.Failed, PasskeyProvider.failureFor(GetCredentialUnknownException()))
    }
}
