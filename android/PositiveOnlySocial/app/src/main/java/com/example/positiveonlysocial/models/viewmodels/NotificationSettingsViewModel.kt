package com.example.positiveonlysocial.models.viewmodels

import android.util.Log
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.example.positiveonlysocial.api.ApiErrors
import com.example.positiveonlysocial.api.PositiveOnlySocialAPI
import com.example.positiveonlysocial.data.model.NotificationPreference
import com.example.positiveonlysocial.data.model.SetNotificationPreferenceRequest
import com.example.positiveonlysocial.data.model.UserSession
import com.example.positiveonlysocial.data.security.KeychainHelperProtocol
import kotlinx.coroutines.Job
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.joinAll
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.concurrent.ConcurrentHashMap

private const val TAG = "NotificationSettingsVM"

/**
 * Loads the signed-in user's per-type push toggles and saves changes to them
 * (issues #342/#343). Reached from Settings.
 */
class NotificationSettingsViewModel(
    private val api: PositiveOnlySocialAPI,
    private val keychainHelper: KeychainHelperProtocol,
    private val account: String = "userSessionToken"
) : ViewModel() {

    private val _preferences = MutableStateFlow<List<NotificationPreference>>(emptyList())
    val preferences: StateFlow<List<NotificationPreference>> = _preferences.asStateFlow()

    private val _isLoading = MutableStateFlow(false)
    val isLoading: StateFlow<Boolean> = _isLoading.asStateFlow()

    private val _errorMessage = MutableStateFlow<String?>(null)
    val errorMessage: StateFlow<String?> = _errorMessage.asStateFlow()

    /**
     * Types with a save in flight. The UI disables their switch, and [update]
     * ignores a re-toggle while present, so concurrent saves for one type can't
     * race.
     */
    private val _savingTypes = MutableStateFlow<Set<String>>(emptySet())
    val savingTypes: StateFlow<Set<String>> = _savingTypes.asStateFlow()

    private val service = "positive-only-social.Positive-Only-Social"

    fun clearError() {
        _errorMessage.value = null
    }

    private fun session(): UserSession? =
        keychainHelper.load(UserSession::class.java, service, account)

    /**
     * Loads the toggles, one per push type the backend reports. Waits for any
     * outstanding save first, so a reopened screen can't show (or race) a value
     * that is about to change. Ignored while a load is already running (the
     * screen asks again after a rotation), so loads can't overlap.
     */
    fun load() {
        if (_isLoading.value) return
        _isLoading.value = true
        _errorMessage.value = null
        viewModelScope.launch {
            try {
                pendingSaves.toList().joinAll()
                val userSession = session()
                if (userSession == null) {
                    Log.e(TAG, "No active session found — cannot load notification preferences")
                    return@launch
                }
                val response = api.getNotificationPreferences(userSession.sessionToken)
                if (response.isSuccessful) {
                    _preferences.value = response.body()?.preferences.orEmpty()
                } else {
                    _errorMessage.value = ApiErrors.messageFor(response, fallback = LOAD_FAILED)
                }
            } catch (e: Exception) {
                _errorMessage.value = ApiErrors.messageFor(e, fallback = LOAD_FAILED)
                Log.e(TAG, "Error loading notification preferences", e)
            } finally {
                _isLoading.value = false
            }
        }
    }

    /**
     * Turns one push type on or off. Optimistic: flips immediately and reverts
     * (surfacing an error) if the save fails. Ignored while the list is
     * reloading, since the response would overwrite the change.
     */
    fun update(type: String, enabled: Boolean) {
        if (_isLoading.value || type in _savingTypes.value) return
        // Only this type is reverted on failure, so a save of another type that
        // overlaps this one keeps its new value.
        val previous = _preferences.value.find { it.type == type }?.enabled
        _errorMessage.value = null
        setLocal(type, enabled)
        _savingTypes.value = _savingTypes.value + type
        val job = viewModelScope.launch {
            // Leaving the screen clears this ViewModel and cancels its scope; a
            // save already under way must still reach the backend.
            withContext(NonCancellable) { save(type, enabled, previous) }
        }
        pendingSaves += job
        job.invokeOnCompletion { pendingSaves -= job }
    }

    private suspend fun save(type: String, enabled: Boolean, previous: Boolean?) {
        try {
            val userSession = session()
            if (userSession == null) {
                setLocal(type, previous)
                _errorMessage.value = "You must be logged in to change notification settings."
                return
            }
            val response = api.setNotificationPreference(
                userSession.sessionToken, SetNotificationPreferenceRequest(type, enabled))
            if (!response.isSuccessful) {
                setLocal(type, previous)
                _errorMessage.value = ApiErrors.messageFor(response, fallback = UPDATE_FAILED)
            }
        } catch (e: Exception) {
            setLocal(type, previous)
            _errorMessage.value = ApiErrors.messageFor(e, fallback = UPDATE_FAILED)
            Log.e(TAG, "Error updating notification preference", e)
        } finally {
            _savingTypes.value = _savingTypes.value - type
        }
    }

    private fun setLocal(type: String, enabled: Boolean?) {
        _preferences.value = _preferences.value.map {
            if (it.type == type) it.copy(enabled = enabled) else it
        }
    }

    private companion object {
        /**
         * Saves not yet finished, shared by every instance because a save
         * outlives its screen: the user can leave and reopen it meanwhile.
         */
        val pendingSaves: MutableSet<Job> = ConcurrentHashMap.newKeySet()

        const val LOAD_FAILED = "Could not load notification settings."
        const val UPDATE_FAILED = "Could not update notification settings."
    }
}
