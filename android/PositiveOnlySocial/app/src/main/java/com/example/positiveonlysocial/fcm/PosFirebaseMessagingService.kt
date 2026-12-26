package com.example.positiveonlysocial.fcm

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import com.example.positiveonlysocial.MainActivity
import com.example.positiveonlysocial.R
import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage

/**
 * Receives FCM push (issues #342/#343).
 *
 * - onNewToken: the token rotated (or was first issued); re-register it.
 * - onMessageReceived: fires while the app is foregrounded — build a
 *   notification whose tap carries the post id (or, for follow activity —
 *   #604 — the actor's username) to MainActivity. Rejections and social
 *   activity (new posts, comments, likes, follows — #444/#604) get separate
 *   channels so the user can mute one in system settings without the other. In the
 *   background the system displays the message's notification block itself and
 *   delivers the data payload as launch-intent extras, which MainActivity reads.
 */
class PosFirebaseMessagingService : FirebaseMessagingService() {

    override fun onNewToken(token: String) {
        PushRegistrar.uploadToken(token)
    }

    override fun onMessageReceived(message: RemoteMessage) {
        // On Android 13+ posting a notification without POST_NOTIFICATIONS just
        // no-ops (the user can deny it — see MainActivity), so skip the work and
        // never risk a SecurityException on a denied permission.
        if (!canPostNotifications()) return

        val postId = message.data[KEY_POST_IDENTIFIER]
        val username = message.data[KEY_USERNAME]
        val type = message.data[KEY_TYPE]
        val isActivity = type in ACTIVITY_TYPES
        // Activity is keyed by a string tag (see PushNotificationKeys), so two
        // pieces of activity can never collide; a rejection keeps its one slot.
        val tag = PushNotificationKeys.tagFor(type, postId, username)
        val notificationId = if (tag != null) ACTIVITY_NOTIFICATION_ID else NOTIFICATION_ID
        val title = message.notification?.title ?: "Vibes"
        val body = message.notification?.body ?: ""

        val intent = Intent(this, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
            // Android routes by post_identifier only (the web deep_link isn't
            // used here), matching the extras FCM places on a background tap.
            // `type` rides along so the tap handler can gate on it, the way iOS
            // does — a future push type carrying post_identifier for another
            // reason must not deep-link to a post.
            if (postId != null) putExtra(KEY_POST_IDENTIFIER, postId)
            if (username != null) putExtra(KEY_USERNAME, username)
            type?.let { putExtra(KEY_TYPE, it) }
            // A distinct data URI per tag makes each notification's
            // PendingIntent its own (extras don't count when Android matches
            // PendingIntents); otherwise FLAG_UPDATE_CURRENT would rewrite every
            // earlier notification's extras to this one. The URI is never read:
            // the intent is explicit and carries no VIEW action, so it isn't
            // mistaken for a shared link.
            if (tag != null) data = Uri.fromParts(NOTIFICATION_URI_SCHEME, tag, null)
        }
        val pendingIntent = PendingIntent.getActivity(
            this, notificationId, intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)

        val channelId = if (isActivity) ACTIVITY_CHANNEL_ID else CHANNEL_ID
        ensureChannels(this)
        val notification = NotificationCompat.Builder(this, channelId)
            .setSmallIcon(R.mipmap.ic_launcher)
            .setContentTitle(title)
            .setContentText(body)
            .setAutoCancel(true)
            .setContentIntent(pendingIntent)
            .build()

        val manager = getSystemService(NOTIFICATION_SERVICE) as NotificationManager
        manager.notify(tag, notificationId, notification)
    }

    /** Below API 33 POST_NOTIFICATIONS is auto-granted (normal permission); on
     * 33+ it's a runtime grant the user may have denied. */
    private fun canPostNotifications(): Boolean {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) return true
        return ContextCompat.checkSelfPermission(
            this, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED
    }


    companion object {
        // Data keys from the backend payload (user_system/push.build_rejection_payload).
        // Android routes by post_identifier; the web-only deep_link is ignored here.
        const val KEY_POST_IDENTIFIER = "post_identifier"
        const val KEY_TYPE = "type"
        // Follow activity (#604) names the actor instead of a post.
        const val KEY_USERNAME = "username"
        // Push types that deep-link to a post (backend PUSH_TYPE_* kinds); the
        // tap handler gates on these so a future type can't misroute.
        const val TYPE_POST_REJECTED = "post_rejected"
        val POST_TYPES = setOf(TYPE_POST_REJECTED, "new_post", "new_comment", "new_mention", "new_like")
        // Follow activity (#604): a request opens the follow-request list; a
        // new follower, or an accepted request, the other person's profile.
        const val TYPE_FOLLOW_REQUEST = "follow_request"
        val PROFILE_TYPES = setOf("new_follower", "follow_accepted")
        // Everything on the "Activity" channel rather than "Post moderation".
        val ACTIVITY_TYPES =
            setOf("new_post", "new_comment", "new_mention", "new_like", TYPE_FOLLOW_REQUEST) + PROFILE_TYPES
        // Must match the channel ids the backend names in FCM payloads
        // (user_system/push.ANDROID_CHANNEL_*): a message that arrives while the
        // app is in the background is shown by the system on that channel.
        private const val CHANNEL_ID = "post_moderation"
        private const val ACTIVITY_CHANNEL_ID = "activity"

        /** Register both channels. Called at launch (MainActivity) so they
         * exist before any background message names them — otherwise the
         * system falls back to FCM's default channel — and again before
         * posting a foreground notification. Re-creating is a no-op. */
        fun ensureChannels(context: Context) {
            val manager = context.getSystemService(NOTIFICATION_SERVICE) as NotificationManager
            // minSdk is 26, so the channel API is always available.
            manager.createNotificationChannel(NotificationChannel(
                CHANNEL_ID, "Post moderation", NotificationManager.IMPORTANCE_DEFAULT))
            manager.createNotificationChannel(NotificationChannel(
                ACTIVITY_CHANNEL_ID, "Activity", NotificationManager.IMPORTANCE_DEFAULT))
        }
        private const val NOTIFICATION_ID = 342
        // Shared by every activity notification; the tag tells them apart.
        private const val ACTIVITY_NOTIFICATION_ID = 444
        private const val NOTIFICATION_URI_SCHEME = "pos-notification"
    }
}
