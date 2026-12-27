package com.example.positiveonlysocial.models.viewmodels

import androidx.lifecycle.viewModelScope
import com.example.positiveonlysocial.MainDispatcherRule
import com.example.positiveonlysocial.api.PositiveOnlySocialAPI
import com.example.positiveonlysocial.data.model.NotificationPreference
import com.example.positiveonlysocial.data.model.NotificationPreferencesResponse
import com.example.positiveonlysocial.data.model.SetNotificationPreferenceRequest
import com.example.positiveonlysocial.data.model.UserSession
import com.example.positiveonlysocial.data.security.KeychainHelperProtocol
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.cancel
import kotlinx.coroutines.test.runTest
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.mockito.kotlin.any
import org.mockito.kotlin.doSuspendableAnswer
import org.mockito.kotlin.mock
import org.mockito.kotlin.never
import org.mockito.kotlin.stub
import org.mockito.kotlin.times
import org.mockito.kotlin.verify
import org.mockito.kotlin.whenever
import retrofit2.Response

@OptIn(ExperimentalCoroutinesApi::class)
class NotificationSettingsViewModelTest {

    @get:Rule
    val mainDispatcherRule = MainDispatcherRule()

    private lateinit var viewModel: NotificationSettingsViewModel
    private lateinit var api: PositiveOnlySocialAPI
    private lateinit var keychainHelper: KeychainHelperProtocol

    private val prefs = listOf(
        NotificationPreference("all", "Push notifications", true),
        NotificationPreference("post_rejected", "Post moderation", true, "all"),
        NotificationPreference("new_like", "Likes", true, "all")
    )
    private val likesOff = SetNotificationPreferenceRequest("new_like", false)

    @Before
    fun setup() {
        api = mock()
        keychainHelper = mock()
        whenever(keychainHelper.load(any<Class<UserSession>>(), any(), any()))
            .thenReturn(UserSession("token123", "ada", "1", false, null, null))
        viewModel = NotificationSettingsViewModel(api, keychainHelper)
    }

    private suspend fun load() {
        whenever(api.getNotificationPreferences("token123"))
            .thenReturn(Response.success(NotificationPreferencesResponse(prefs)))
        viewModel.load()
    }

    private fun enabled(type: String) = viewModel.preferences.value.single { it.type == type }.enabled

    private fun serverError(message: String) = "{\"error\":\"$message\"}".toResponseBody()

    @Test
    fun `load populates the toggles and clears loading`() = runTest {
        load()

        assertEquals(prefs, viewModel.preferences.value)
        assertFalse(viewModel.isLoading.value)
        assertNull(viewModel.errorMessage.value)
    }

    @Test
    fun `load failure surfaces the backend error message`() = runTest {
        whenever(api.getNotificationPreferences("token123"))
            .thenReturn(Response.error(400, serverError("Something went wrong")))

        viewModel.load()

        assertEquals("Something went wrong", viewModel.errorMessage.value)
        assertFalse(viewModel.isLoading.value)
    }

    @Test
    fun `update flips immediately and ignores a re-toggle while saving`() = runTest {
        load()
        val gate = CompletableDeferred<Unit>()
        api.stub {
            onBlocking { setNotificationPreference("token123", likesOff) } doSuspendableAnswer {
                gate.await()
                Response.success(null)
            }
        }

        viewModel.update("new_like", false)
        assertEquals(false, enabled("new_like"))
        assertEquals(setOf("new_like"), viewModel.savingTypes.value)
        viewModel.update("new_like", true)
        gate.complete(Unit)

        assertEquals(false, enabled("new_like"))
        assertEquals(emptySet<String>(), viewModel.savingTypes.value)
        verify(api, times(1)).setNotificationPreference(any(), any())
    }

    @Test
    fun `a failed update reverts only its own toggle`() = runTest {
        load()
        val gate = CompletableDeferred<Unit>()
        api.stub {
            onBlocking { setNotificationPreference("token123", likesOff) } doSuspendableAnswer {
                gate.await()
                Response.error(400, serverError("Nope"))
            }
        }
        whenever(api.setNotificationPreference(
            "token123", SetNotificationPreferenceRequest("post_rejected", false)))
            .thenReturn(Response.success(null))

        viewModel.update("new_like", false)
        // Saved while the first is still in flight, so it must survive the revert.
        viewModel.update("post_rejected", false)
        gate.complete(Unit)

        assertEquals(true, enabled("new_like"))
        assertEquals(false, enabled("post_rejected"))
        assertEquals("Nope", viewModel.errorMessage.value)

        viewModel.clearError()
        assertNull(viewModel.errorMessage.value)
    }

    @Test
    fun `leaving the screen does not cancel a save in flight`() = runTest {
        load()
        val gate = CompletableDeferred<Unit>()
        var saved = false
        api.stub {
            onBlocking { setNotificationPreference("token123", likesOff) } doSuspendableAnswer {
                gate.await()
                saved = true
                Response.success(null)
            }
        }

        viewModel.update("new_like", false)
        // What clearing the ViewModel does when its screen is popped.
        viewModel.viewModelScope.cancel()
        gate.complete(Unit)

        assertEquals(true, saved)
        assertEquals(false, enabled("new_like"))
        assertNull(viewModel.errorMessage.value)
    }

    @Test
    fun `load waits for a save from an earlier visit`() = runTest {
        load()
        val gate = CompletableDeferred<Unit>()
        api.stub {
            onBlocking { setNotificationPreference("token123", likesOff) } doSuspendableAnswer {
                gate.await()
                Response.success(null)
            }
        }
        viewModel.update("new_like", false)
        viewModel.viewModelScope.cancel()

        // The screen is reopened before the save finishes.
        val reopened = NotificationSettingsViewModel(api, keychainHelper)
        reopened.load()
        verify(api, times(1)).getNotificationPreferences("token123")
        assertEquals(true, reopened.isLoading.value)

        gate.complete(Unit)
        verify(api, times(2)).getNotificationPreferences("token123")
        assertFalse(reopened.isLoading.value)
    }

    @Test
    fun `update is ignored while the list is reloading`() = runTest {
        load()
        val gate = CompletableDeferred<Unit>()
        api.stub {
            onBlocking { getNotificationPreferences("token123") } doSuspendableAnswer {
                gate.await()
                Response.success(NotificationPreferencesResponse(prefs))
            }
        }
        viewModel.load()
        // A second request while one is running must not start another load.
        viewModel.load()
        verify(api, times(2)).getNotificationPreferences("token123")

        viewModel.update("new_like", false)

        assertEquals(true, enabled("new_like"))
        verify(api, never()).setNotificationPreference(any(), any())
        gate.complete(Unit)
        assertFalse(viewModel.isLoading.value)
    }
}
