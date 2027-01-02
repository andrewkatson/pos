package com.example.positiveonlysocial.models.viewmodels

import android.util.Log
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.example.positiveonlysocial.api.ApiErrors
import com.example.positiveonlysocial.api.PositiveOnlySocialAPI
import com.example.positiveonlysocial.data.model.SignedInDevice
import com.example.positiveonlysocial.data.model.UserSession
import com.example.positiveonlysocial.data.security.KeychainHelperProtocol
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import retrofit2.Response

private const val TAG = "SignedInDevicesVM"
private const val REQUEST_FAILED = "Request failed. Please try again."

/**
 * Loads where the account is signed in and signs other devices out (issue
 * #699). Reached from Settings.
 */
class SignedInDevicesViewModel(
    private val api: PositiveOnlySocialAPI,
    private val keychainHelper: KeychainHelperProtocol,
    private val account: String = "userSessionToken"
) : ViewModel() {

    private val _devices = MutableStateFlow<List<SignedInDevice>>(emptyList())
    val devices: StateFlow<List<SignedInDevice>> = _devices.asStateFlow()

    private val _isLoading = MutableStateFlow(false)
    val isLoading: StateFlow<Boolean> = _isLoading.asStateFlow()

    private val _errorMessage = MutableStateFlow<String?>(null)
    val errorMessage: StateFlow<String?> = _errorMessage.asStateFlow()

    /**
     * The devices with a sign-out in flight, so each row's button can be
     * disabled independently (several may overlap).
     */
    private val _signingOut = MutableStateFlow<Set<String>>(emptySet())
    val signingOut: StateFlow<Set<String>> = _signingOut.asStateFlow()

    private val _isSigningOutOthers = MutableStateFlow(false)
    val isSigningOutOthers: StateFlow<Boolean> = _isSigningOutOthers.asStateFlow()

    /** How many sign-outs have succeeded, so [load] can tell its answer is out of date. */
    private var completedSignOuts = 0

    private val service = "positive-only-social.Positive-Only-Social"

    fun clearError() {
        _errorMessage.value = null
    }

    /** Loads (or reloads) the list of devices. */
    fun load() {
        _isLoading.value = true
        viewModelScope.launch {
            do {
                // A device signed out meanwhile may still be in the answer: ask again.
                val signOuts = completedSignOuts
                request({ api.getSignedInDevices(it) }) { response ->
                    if (signOuts == completedSignOuts) _devices.value = response.body()?.devices ?: emptyList()
                }
            } while (signOuts != completedSignOuts)
            _isLoading.value = false
        }
    }

    /** Signs one other device out and removes it from the list. */
    fun signOut(deviceIdentifier: String) {
        _signingOut.update { it + deviceIdentifier }
        viewModelScope.launch {
            request({ api.signOutDevice(it, deviceIdentifier) }) {
                completedSignOuts += 1
                _devices.update { devices -> devices.filterNot { it.deviceIdentifier == deviceIdentifier } }
            }
            _signingOut.update { it - deviceIdentifier }
        }
    }

    /** Signs out every device except this one. */
    fun signOutOthers() {
        _isSigningOutOthers.value = true
        viewModelScope.launch {
            request({ api.signOutOtherDevices(it) }) {
                completedSignOuts += 1
                _devices.update { devices -> devices.filter { it.isCurrent } }
            }
            _isSigningOutOthers.value = false
        }
    }

    /** Makes [call] with the session token, then runs [onSuccess] or shows the error. */
    private suspend fun <T> request(call: suspend (String) -> Response<T>, onSuccess: (Response<T>) -> Unit) {
        _errorMessage.value = null // drop any stale error
        try {
            val session = keychainHelper.load(UserSession::class.java, service, account)
            if (session == null) {
                _errorMessage.value = "You must be logged in to see your devices."
                return
            }
            val response = call(session.sessionToken)
            if (response.isSuccessful) onSuccess(response)
            else _errorMessage.value = ApiErrors.messageFor(response, fallback = REQUEST_FAILED)
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            _errorMessage.value = ApiErrors.messageFor(e, fallback = REQUEST_FAILED)
            Log.e(TAG, "Signed-in devices request failed", e)
        }
    }
}
