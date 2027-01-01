package com.example.positiveonlysocial.di

import android.content.Context
import com.example.positiveonlysocial.api.APIProvider
import com.example.positiveonlysocial.api.PositiveOnlySocialAPI
import com.example.positiveonlysocial.api.StatefulStubbedAPI
import com.example.positiveonlysocial.data.auth.AuthenticationManager
import com.example.positiveonlysocial.data.security.InstallId
import com.example.positiveonlysocial.data.security.KeychainHelper
import com.example.positiveonlysocial.data.security.KeychainHelperProtocol
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

object DependencyProvider {

    private var appContext: Context? = null

    // 1. Call this method once in your Application class
    fun initialize(context: Context) {
        // Crucial: Use .applicationContext to prevent memory leaks!
        this.appContext = context.applicationContext
    }

    // Flag to force UI testing mode
    var isUITesting: Boolean = false

    val api: PositiveOnlySocialAPI by lazy {
        APIProvider.returnGoodVibesOnlyAPI(com.example.positiveonlysocial.data.constants.Constants.BASE_URL, isUITesting)
    }

    val keychainHelper: KeychainHelperProtocol by lazy {
        // 2. Check if context is available before using it
        val context = appContext ?: throw IllegalStateException("DependencyProvider.initialize(context) must be called before accessing properties.")

        KeychainHelper(context)
    }

    val authManager: AuthenticationManager by lazy {
        AuthenticationManager(keychainHelper)
    }

    private val storedInstallId: String? by lazy { appContext?.let { InstallId(it.noBackupFilesDir).value } }

    /**
     * Sent with every sign-in; see [InstallId]. Null in previews, which have no
     * context. Suspends because the first call reads or creates a file, and the
     * auth screens build their requests on the main thread.
     */
    suspend fun installId(): String? = withContext(Dispatchers.IO) { storedInstallId }
}
