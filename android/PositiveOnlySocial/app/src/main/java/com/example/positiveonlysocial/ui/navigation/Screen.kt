package com.example.positiveonlysocial.ui.navigation

import android.net.Uri

sealed class Screen(val route: String) {
    object Login : Screen("login")
    object Welcome : Screen("welcome")
    object Register : Screen("register")
    object CheckEmail : Screen("check_email/{email}?membershipNumber={membershipNumber}") {
        // Encoded because an email may contain reserved URI characters; the
        // navigation library decodes route arguments before handing them to
        // the destination. The membership number (issue #198) is an optional
        // query argument — present only right after registration.
        fun createRoute(email: String, membershipNumber: Int? = null): String {
            val base = "check_email/${Uri.encode(email)}"
            return if (membershipNumber != null) "$base?membershipNumber=$membershipNumber" else base
        }
    }
    object RequestReset : Screen("request_reset")
    object VerifyReset : Screen("verify_reset/{usernameOrEmail}") {
        fun createRoute(usernameOrEmail: String) = "verify_reset/$usernameOrEmail"
    }
    object ResetPassword : Screen("reset_password/{usernameOrEmail}") {
        fun createRoute(usernameOrEmail: String) = "reset_password/$usernameOrEmail"
    }
    object Home : Screen("home")
    object Feed : Screen("feed")
    object NewPost : Screen("new_post")
    object PostDetail : Screen("post_detail/{postId}") {
        fun createRoute(postId: String) = "post_detail/$postId"
    }
    object Profile : Screen("profile/{username}") {
        fun createRoute(username: String) = "profile/$username"
    }
    // The tag feed opened by tapping a #hashtag in a caption (issue #379). The
    // tag is URI-encoded because it may contain non-ASCII characters.
    object TagFeed : Screen("tag_feed/{tag}") {
        fun createRoute(tag: String) = "tag_feed/${Uri.encode(tag)}"
    }
    object Settings : Screen("settings")
    object Appeals : Screen("appeals")
    object BlockedUsers : Screen("blocked_users")
    // Where the account is signed in (issue #699).
    object SignedInDevices : Screen("signed_in_devices")
    // The push notification toggles (issue #593).
    object NotificationSettings : Screen("notification_settings")
    // See, add and remove passkeys (issue #694).
    object Passkeys : Screen("passkeys")
    // Incoming follow requests for a private account (issue #96).
    object FollowRequests : Screen("follow_requests")

    // The signed-in user's own followers/following list — mode is "followers"
    // or "following". Only your own lists are viewable (issue #8).
    object FollowList : Screen("follow_list/{mode}") {
        fun createRoute(mode: String) = "follow_list/$mode"
    }
}
