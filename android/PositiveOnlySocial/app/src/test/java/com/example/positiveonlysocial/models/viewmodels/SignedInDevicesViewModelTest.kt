package com.example.positiveonlysocial.models.viewmodels

import com.example.positiveonlysocial.MainDispatcherRule
import com.example.positiveonlysocial.api.PositiveOnlySocialAPI
import com.example.positiveonlysocial.data.model.GenericResponse
import com.example.positiveonlysocial.data.model.SignedInDevice
import com.example.positiveonlysocial.data.model.SignedInDevicesResponse
import com.example.positiveonlysocial.data.model.UserSession
import com.example.positiveonlysocial.data.security.KeychainHelperProtocol
import com.example.positiveonlysocial.ui.main.deviceDetails
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.runTest
import okhttp3.MediaType.Companion.toMediaTypeOrNull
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
import org.mockito.kotlin.whenever
import retrofit2.Response
import java.time.Instant

@OptIn(ExperimentalCoroutinesApi::class)
class SignedInDevicesViewModelTest {

    @get:Rule
    val mainDispatcherRule = MainDispatcherRule()

    private lateinit var viewModel: SignedInDevicesViewModel
    private lateinit var mockApi: PositiveOnlySocialAPI

    private val thisDevice = SignedInDevice("this", "Vibes for Android", "203.0.113.7", null, null, true)
    private val laptop = SignedInDevice("laptop", "Chrome on macOS", "198.51.100.1", null, null, false)
    private val earlier = SignedInDevice("earlier", "Earlier sign-ins", null, null, null, false)
    private val devices = listOf(thisDevice, laptop, earlier)

    private fun <T> failure(): Response<T> = Response.error(
        400, "{\"error\":\"Something went wrong\"}".toResponseBody("application/json".toMediaTypeOrNull())
    )

    @Before
    fun setup() = runTest {
        mockApi = mock()
        val keychainHelper: KeychainHelperProtocol = mock()
        whenever(keychainHelper.load(any<Class<UserSession>>(), any(), any()))
            .thenReturn(UserSession("token123", "ada", "1", false, null, null))
        whenever(mockApi.getSignedInDevices("token123"))
            .thenReturn(Response.success(SignedInDevicesResponse(devices)))
        viewModel = SignedInDevicesViewModel(mockApi, keychainHelper)
    }

    @Test
    fun `load populates the devices`() = runTest {
        viewModel.load()

        assertEquals(devices, viewModel.devices.value)
        assertFalse(viewModel.isLoading.value)
        assertNull(viewModel.errorMessage.value)
    }

    @Test
    fun `load failure shows the backend error`() = runTest {
        whenever(mockApi.getSignedInDevices("token123")).thenReturn(failure())

        viewModel.load()

        assertEquals("Something went wrong", viewModel.errorMessage.value)
        assertFalse(viewModel.isLoading.value)
    }

    @Test
    fun `signing a device out removes it`() = runTest {
        whenever(mockApi.signOutDevice("token123", "laptop"))
            .thenReturn(Response.success(GenericResponse("Signed out", null)))
        viewModel.load()

        viewModel.signOut("laptop")

        assertEquals(listOf(thisDevice, earlier), viewModel.devices.value)
        assertEquals(emptySet<String>(), viewModel.signingOut.value)
    }

    @Test
    fun `a failed sign-out keeps the device listed`() = runTest {
        whenever(mockApi.signOutDevice("token123", "laptop")).thenReturn(failure())
        viewModel.load()

        viewModel.signOut("laptop")

        assertEquals(devices, viewModel.devices.value)
        assertEquals("Something went wrong", viewModel.errorMessage.value)
        assertEquals(emptySet<String>(), viewModel.signingOut.value)
    }

    @Test
    fun `signing out the others leaves this device`() = runTest {
        whenever(mockApi.signOutOtherDevices("token123"))
            .thenReturn(Response.success(GenericResponse("Signed out", null)))
        viewModel.load()

        viewModel.signOutOthers()

        assertEquals(listOf(thisDevice), viewModel.devices.value)
        assertFalse(viewModel.isSigningOutOthers.value)
    }

    @Test
    fun `a reload overtaken by a sign-out does not bring the device back`() = runTest {
        whenever(mockApi.signOutDevice("token123", "laptop"))
            .thenReturn(Response.success(GenericResponse("Signed out", null)))
        viewModel.load()
        val staleAnswer = CompletableDeferred<Unit>()
        var calls = 0
        whenever(mockApi.getSignedInDevices("token123")).doSuspendableAnswer {
            calls += 1
            if (calls == 1) staleAnswer.await()
            Response.success(SignedInDevicesResponse(if (calls == 1) devices else devices - laptop))
        }

        viewModel.load()
        viewModel.signOut("laptop")
        staleAnswer.complete(Unit)

        assertEquals(listOf(thisDevice, earlier), viewModel.devices.value)
        assertEquals(2, calls)
        assertFalse(viewModel.isLoading.value)
    }

    @Test
    fun `details leave out what is not known`() {
        val now = Instant.parse("2027-01-15T12:00:00Z")
        assertEquals(
            "Last active 3 hr ago · 198.51.100.1",
            deviceDetails(laptop.copy(lastActiveTime = "2027-01-15T08:59:00.123Z"), now)
        )
        assertEquals("", deviceDetails(earlier, now))
    }
}
