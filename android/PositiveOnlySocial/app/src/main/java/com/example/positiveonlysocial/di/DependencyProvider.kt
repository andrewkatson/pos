package com.example.positiveonlysocial.di

import android.content.Context
import com.example.positiveonlysocial.api.APIProvider
import com.example.positiveonlysocial.api.PositiveOnlySocialAPI
import com.example.positiveonlysocial.api.StatefulStubbedAPI
import com.example.positiveonlysocial.data.auth.AuthenticationManager
import com.example.positiveonlysocial.data.security.InstallId
import com.example.positiveonlysocial.data.security.KeychainHelper
import com.example.positiveonlysocial.data.security.KeychainHelperProtocol
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Deferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async

object DependencyProvider {

    private var appContext: Context? = null

    // 1. Call this method once in your Application class
    fun initialize(context: Context) {
        // Crucial: Use .applicationContext to prevent memory leaks!
        val appContext = context.applicationContext
        this.appContext = appContext
        installIdLoad = CoroutineScope(Dispatchers.IO).async { InstallId(appContext.noBackupFilesDir).value }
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

    private var installIdLoad: Deferred<String?>? = null

    /**
     * Sent with every sign-in; see [InstallId]. Null in previews, which never
     * call [initialize]. Loading starts at app launch, off the main thread, so
     * this has normally finished and returns at once.
     */
    suspend fun installId(): String? = installIdLoad?.await()
}
