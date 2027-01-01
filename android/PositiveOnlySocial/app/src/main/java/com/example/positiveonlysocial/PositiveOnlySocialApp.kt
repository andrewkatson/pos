package com.example.positiveonlysocial

import android.app.Application
import com.example.positiveonlysocial.api.APIProvider
import com.example.positiveonlysocial.di.DependencyProvider
import com.example.positiveonlysocial.fcm.PushRegistrar
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch

/**
 * Custom Application class.
 * This is the entry point of your app.
 */
class PositiveOnlySocialApp : Application() {
    override fun onCreate() {
        super.onCreate()

        DependencyProvider.initialize(this)

        // Initialize FCM (issues #342/#343) and register the current device if a
        // session already exists (returning user). A no-op when push isn't
        // configured; onNewToken + the Home screen cover the other cases.
        PushRegistrar.initialize(this)
        PushRegistrar.registerCurrentToken()

        // A banned account has its sessions revoked server-side; drop the
        // local session and let the navigation layer return to Welcome.
        APIProvider.onAccountBanned = {
            CoroutineScope(Dispatchers.IO).launch {
                DependencyProvider.authManager.forceLogout()
            }
        }

        // An unverified email blocks every authenticated endpoint, so a
        // session that hits email_not_verified is useless — drop it too.
        APIProvider.onEmailNotVerified = {
            CoroutineScope(Dispatchers.IO).launch {
                DependencyProvider.authManager.forceLogout()
            }
        }

        // Signed out from another device (issue #699).
        APIProvider.onSessionEnded = { token ->
            CoroutineScope(Dispatchers.IO).launch {
                DependencyProvider.authManager.onSessionEnded(token)
            }
        }
    }
}