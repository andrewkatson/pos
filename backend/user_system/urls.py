from django.urls import path
import logging
from . import views

logger = logging.getLogger(__name__)
logger.info("Initializing user_system URL routes")

urlpatterns = [
    # =========================================================================
    # AUTHENTICATION
    # =========================================================================
    # POST /register/
    path('register/', views.register, name='register'),

    # POST /verify-identity/ (Token in header)
    path('verify-identity/', views.verify_identity, name='verify_identity'),

    # POST /verify-email/
    path('verify-email/', views.verify_email, name='verify_email'),

    # POST /resend-verification-email/
    path('resend-verification-email/', views.resend_verification_email, name='resend_verification_email'),

    # POST /verify-email-change/ — confirm a new email address from its emailed link (issue #594)
    path('verify-email-change/', views.confirm_email_change, name='confirm_email_change'),


    # POST /login/
    path('login/', views.login_user, name='login_user'),

    # POST /login/google/
    path('login/google/', views.login_user_google, name='login_user_google'),

    # POST /login/remember/
    path('login/remember/', views.login_user_with_remember_me, name='login_user_with_remember_me'),

    # POST /login/2fa/
    path('login/2fa/', views.login_user_2fa, name='login_user_2fa'),

    # Passkeys (issue #694)
    # POST /login/passkey/options/ — start signing in with a passkey
    path('login/passkey/options/', views.passkey_login_options, name='passkey_login_options'),

    # POST /login/passkey/
    path('login/passkey/', views.login_user_passkey, name='login_user_passkey'),

    # GET /passkeys/ (Token in header)
    path('passkeys/', views.get_passkeys, name='get_passkeys'),

    # POST /passkeys/google-nonce/ (Token in header) — what a Google-only account has Google sign first
    path('passkeys/google-nonce/', views.passkey_google_nonce, name='passkey_google_nonce'),

    # POST /passkeys/register/options/ (Token in header) — start adding a passkey; re-authenticates
    path('passkeys/register/options/', views.passkey_registration_options, name='passkey_registration_options'),

    # POST /passkeys/register/ (Token in header)
    path('passkeys/register/', views.register_passkey, name='register_passkey'),

    # POST /passkeys/<uuid:passkey_id>/delete/ (Token in header)
    path('passkeys/<uuid:passkey_id>/delete/', views.delete_passkey, name='delete_passkey'),

    # POST /2fa/totp/setup/ (Token in header)
    path('2fa/totp/setup/', views.setup_totp, name='setup_totp'),

    # POST /2fa/totp/confirm/ (Token in header)
    path('2fa/totp/confirm/', views.confirm_totp, name='confirm_totp'),

    # POST /2fa/disable/ (Token in header)
    path('2fa/disable/', views.disable_totp, name='disable_totp'),

    # POST /logout/ (Token in header)
    path('logout/', views.logout_user, name='logout_user'),

    # POST /policies/accept/ (Token in header) — record the privacy policy
    # re-accept (issue #620); the accepted version is read back from me/
    path('policies/accept/', views.accept_policies, name='accept_policies'),

    # POST /user/delete/ (Token in header)
    path('user/delete/', views.delete_user, name='delete_user'),

    # =========================================================================
    # PASSWORD RESET
    # =========================================================================
    # POST /password/request-reset/
    path('password/request-reset/', views.request_reset, name='request_reset'),

    # POST /password/verify-reset/
    path('password/verify-reset/', views.verify_reset, name='verify_reset'),

    # POST /password/reset/
    path('password/reset/', views.reset_password, name='reset_password'),

    # POST /password/change/ (Token in header) — change password from Settings
    path('password/change/', views.change_password, name='change_password'),

    # =========================================================================
    # POSTS
    # =========================================================================
    # POST /posts/upload-url/ (Token in header)
    path('posts/upload-url/', views.create_upload_url, name='create_upload_url'),

    # GET /posts/uncompressed-quota/ (Token in header)
    path('posts/uncompressed-quota/', views.get_uncompressed_quota, name='get_uncompressed_quota'),

    # POST /posts/create/ (Token in header)
    path('posts/create/', views.make_post, name='make_post'),

    # GET /posts/<uuid:post_identifier>/status/ (Token in header)
    path('posts/<uuid:post_identifier>/status/', views.get_post_status, name='get_post_status'),

    # POST /posts/<uuid:post_identifier>/delete/ (Token in header)
    path('posts/<uuid:post_identifier>/delete/', views.delete_post, name='delete_post'),

    # POST /posts/<uuid:post_identifier>/comments/lock/ (Token in header)
    # — owner only, stops new comments/replies (issue #492)
    path('posts/<uuid:post_identifier>/comments/lock/', views.lock_comments, name='lock_comments'),

    # POST /posts/<uuid:post_identifier>/comments/unlock/ (Token in header)
    # — owner only, re-allows new comments/replies (issue #492)
    path('posts/<uuid:post_identifier>/comments/unlock/', views.unlock_comments, name='unlock_comments'),

    # POST /posts/<uuid:post_identifier>/edit/ (Token in header) — owner-only
    # caption edit, re-classified before it replaces anything (issue #462)
    path('posts/<uuid:post_identifier>/edit/', views.edit_post, name='edit_post'),

    # POST /posts/<uuid:post_identifier>/replace-image/ (Token in header) —
    # owner only, swaps the photo for the uncompressed original once it has been
    # checked (issue #651)
    path('posts/<uuid:post_identifier>/replace-image/', views.replace_post_image, name='replace_post_image'),

    # POST /posts/<uuid:post_identifier>/audience/ (Token in header) — owner
    # only, changes who may see the post (issue #650)
    path('posts/<uuid:post_identifier>/audience/', views.set_post_audience, name='set_post_audience'),

    # POST /posts/<uuid:post_identifier>/report/ (Token in header)
    path('posts/<uuid:post_identifier>/report/', views.report_post, name='report_post'),

    # POST /posts/<uuid:post_identifier>/report/retract/ (Token in header)
    path('posts/<uuid:post_identifier>/report/retract/', views.retract_report_post, name='retract_report_post'),

    # POST /posts/<uuid:post_identifier>/like/ (Token in header)
    path('posts/<uuid:post_identifier>/like/', views.like_post, name='like_post'),

    # POST /posts/<uuid:post_identifier>/unlike/ (Token in header)
    path('posts/<uuid:post_identifier>/unlike/', views.unlike_post, name='unlike_post'),

    # GET /posts/<uuid:post_identifier>/likes/<int:batch>/ (Token in header)
    # — who liked the post, owner only
    path('posts/<uuid:post_identifier>/likes/<int:batch>/', views.get_post_likers, name='get_post_likers'),

    # POST /posts/<uuid:post_identifier>/save/ (Token in header)
    path('posts/<uuid:post_identifier>/save/', views.save_post, name='save_post'),

    # POST /posts/<uuid:post_identifier>/unsave/ (Token in header)
    path('posts/<uuid:post_identifier>/unsave/', views.unsave_post, name='unsave_post'),

    # GET /posts/saved/<int:batch>/ (Token in header)
    path('posts/saved/<int:batch>/', views.get_saved_posts, name='get_saved_posts'),

    # =========================================================================
    # FEEDS & POST RETRIEVAL
    # =========================================================================
    # GET /feed/<int:batch>/ (Token in header)
    path('feed/<int:batch>/', views.get_posts_in_feed, name='get_posts_in_feed'),

    # GET /feed/followed/<int:batch>/ (Token in header)
    path('feed/followed/<int:batch>/', views.get_posts_for_followed_users, name='get_posts_for_followed_users'),

    # GET /feed/top/<int:batch>/?period=day|week|month|year (Token in header)
    path('feed/top/<int:batch>/', views.get_top_posts, name='get_top_posts'),

    # GET /feed/top/profiles/<int:batch>/ (Token in header) — most-followed accounts (issue #588)
    path('feed/top/profiles/<int:batch>/', views.get_top_profiles, name='get_top_profiles'),

    # GET /users/<str:username>/posts/<int:batch>/ (Token in header)
    path('users/<str:username>/posts/<int:batch>/', views.get_posts_for_user, name='get_posts_for_user'),

    # GET /posts/<uuid:post_identifier>/details/
    path('posts/<uuid:post_identifier>/details/', views.get_post_details, name='get_post_details'),

    # GET /tags/<str:tag>/posts/<int:batch>/ (Token in header)
    path('tags/<str:tag>/posts/<int:batch>/', views.get_posts_for_tag, name='get_posts_for_tag'),

    # =========================================================================
    # COMMENTS
    # =========================================================================
    # POST /posts/<uuid:post_identifier>/comment/ (Token in header)
    path('posts/<uuid:post_identifier>/comment/', views.comment_on_post, name='comment_on_post'),

    # POST /posts/<uuid:post_identifier>/threads/<uuid:comment_thread_identifier>/reply/ (Token in header)
    path('posts/<uuid:post_identifier>/threads/<uuid:comment_thread_identifier>/reply/',
         views.reply_to_comment_thread, name='reply_to_comment_thread'),

    # GET /posts/<uuid:post_identifier>/comments/<int:batch>/ (Token in header)
    path('posts/<uuid:post_identifier>/comments/<int:batch>/', views.get_comments_for_post,
         name='get_comments_for_post'),

    # GET /threads/<uuid:comment_thread_identifier>/comments/<int:batch>/ (Token in header)
    path('threads/<uuid:comment_thread_identifier>/comments/<int:batch>/', views.get_comments_for_thread,
         name='get_comments_for_thread'),

    # POST /.../comments/<uuid:comment_identifier>/like/ (Token in header)
    path(
        'posts/<uuid:post_identifier>/threads/<uuid:comment_thread_identifier>/comments/<uuid:comment_identifier>/like/',
        views.like_comment, name='like_comment'),

    # POST /.../comments/<uuid:comment_identifier>/unlike/ (Token in header)
    path(
        'posts/<uuid:post_identifier>/threads/<uuid:comment_thread_identifier>/comments/<uuid:comment_identifier>/unlike/',
        views.unlike_comment, name='unlike_comment'),

    # GET /.../comments/<uuid:comment_identifier>/likes/<int:batch>/ (Token in header)
    # — who liked the comment, owner only
    path(
        'posts/<uuid:post_identifier>/threads/<uuid:comment_thread_identifier>/comments/<uuid:comment_identifier>/likes/<int:batch>/',
        views.get_comment_likers, name='get_comment_likers'),

    # POST /.../comments/<uuid:comment_identifier>/delete/ (Token in header)
    path(
        'posts/<uuid:post_identifier>/threads/<uuid:comment_thread_identifier>/comments/<uuid:comment_identifier>/delete/',
        views.delete_comment, name='delete_comment'),

    # POST /.../comments/<uuid:comment_identifier>/edit/ (Token in header) —
    # author-only, re-classified before it replaces anything (issue #462)
    path(
        'posts/<uuid:post_identifier>/threads/<uuid:comment_thread_identifier>/comments/<uuid:comment_identifier>/edit/',
        views.edit_comment, name='edit_comment'),

    # POST /.../comments/<uuid:comment_identifier>/audience/ (Token in header)
    # — author only, changes who may see the comment (issue #650)
    path(
        'posts/<uuid:post_identifier>/threads/<uuid:comment_thread_identifier>/comments/<uuid:comment_identifier>/audience/',
        views.set_comment_audience, name='set_comment_audience'),

    # POST /.../comments/<uuid:comment_identifier>/report/ (Token in header)
    path(
        'posts/<uuid:post_identifier>/threads/<uuid:comment_thread_identifier>/comments/<uuid:comment_identifier>/report/',
        views.report_comment, name='report_comment'),

    # POST /.../comments/<uuid:comment_identifier>/report/retract/ (Token in header)
    path(
        'posts/<uuid:post_identifier>/threads/<uuid:comment_thread_identifier>/comments/<uuid:comment_identifier>/report/retract/',
        views.retract_report_comment, name='retract_report_comment'),

    # =========================================================================
    # PUBLIC SHARE VIEWS (issue #381) — no token, IP rate limited
    # =========================================================================
    # These back a shared https://smiling.social/post/<id> link for a recipient
    # who has no account. They serve only public, approved, non-shadow-banned
    # content whose author is not a verified minor — an account that never
    # verified an age has an unknown one and stays in the general pool, so
    # "not a verified minor" is the rule, not "an adult". Everything else answers
    # exactly like a missing post: a 404, or the generic card from a preview. See the PUBLIC SHARE VIEWS section in views.py.

    # GET /public/posts/<uuid:post_identifier>/details/
    path('public/posts/<uuid:post_identifier>/details/', views.get_public_post_details,
         name='get_public_post_details'),

    # GET /public/posts/<uuid:post_identifier>/comments/<int:batch>/
    path('public/posts/<uuid:post_identifier>/comments/<int:batch>/', views.get_public_comments_for_post,
         name='get_public_comments_for_post'),

    # GET /public/threads/<uuid:comment_thread_identifier>/comments/<int:batch>/
    path('public/threads/<uuid:comment_thread_identifier>/comments/<int:batch>/',
         views.get_public_comments_for_thread, name='get_public_comments_for_thread'),

    # GET /public/posts/<uuid:post_identifier>/preview/ — Open Graph HTML for
    # link-preview crawlers, which CloudFront routes here by user-agent.
    path('public/posts/<uuid:post_identifier>/preview/', views.get_post_link_preview,
         name='get_post_link_preview'),

    # A shared https://smiling.social/profile/<username> link (issue #510): the
    # profile header, the user's public post grid, and the crawler preview. An
    # account that is shadow banned or a verified minor answers like
    # an unregistered name (a 404, or the generic card from the preview); see the "Shared profiles" notes in views.py.

    # GET /public/profiles/<str:username>/details/
    path('public/profiles/<str:username>/details/', views.get_public_profile_details,
         name='get_public_profile_details'),

    # GET /public/profiles/<str:username>/posts/<int:batch>/
    path('public/profiles/<str:username>/posts/<int:batch>/', views.get_public_posts_for_user,
         name='get_public_posts_for_user'),

    # GET /public/profiles/<str:username>/preview/ — Open Graph HTML for
    # link-preview crawlers, which CloudFront routes here by user-agent.
    path('public/profiles/<str:username>/preview/', views.get_profile_link_preview,
         name='get_profile_link_preview'),

    # =========================================================================
    # USER & PROFILE
    # =========================================================================
    # GET /users/search/<str:username_fragment>/ (Token in header)
    path('users/search/<str:username_fragment>/', views.get_users_matching_fragment,
         name='get_users_matching_fragment'),

    # POST /users/<str:username_to_follow>/follow/ (Token in header)
    path('users/<str:username_to_follow>/follow/', views.follow_user, name='follow_user'),

    # POST /users/<str:username_to_unfollow>/unfollow/ (Token in header)
    path('users/<str:username_to_unfollow>/unfollow/', views.unfollow_user, name='unfollow_user'),

    # POST /users/<str:username>/category/ (Token in header) — issue #392
    path('users/<str:username>/category/', views.set_follow_category, name='set_follow_category'),

    # POST /users/<str:username_to_toggle_block>/block/ (Token in header)
    path('users/<str:username_to_toggle_block>/block/', views.toggle_block, name='toggle_block'),

    # POST /users/<str:username>/report/ (Token in header) — report an account (issue #602)
    path('users/<str:username>/report/', views.report_account, name='report_account'),

    # POST /users/<str:username>/report/retract/ (Token in header)
    path('users/<str:username>/report/retract/', views.retract_report_account, name='retract_report_account'),

    # GET /users/blocked/ (Token in header)
    path('users/blocked/', views.get_blocked_users, name='get_blocked_users'),
    # Private accounts & follow requests (issue #96).
    # GET /users/follow-requests/ (Token in header) — the requester's own incoming requests
    path('users/follow-requests/', views.get_follow_requests, name='get_follow_requests'),
    # POST /users/<str:username>/follow-request/approve/ (Token in header)
    path('users/<str:username>/follow-request/approve/', views.approve_follow_request,
         name='approve_follow_request'),
    # POST /users/<str:username>/follow-request/deny/ (Token in header)
    path('users/<str:username>/follow-request/deny/', views.deny_follow_request,
         name='deny_follow_request'),
    # POST /users/<str:username>/follow-request/cancel/ (Token in header) — withdraw your own request
    path('users/<str:username>/follow-request/cancel/', views.cancel_follow_request,
         name='cancel_follow_request'),
    # POST /profile/private/ (Token in header) — turn the private account setting on or off
    path('profile/private/', views.set_account_privacy, name='set_account_privacy'),

    # GET /me/ (Token in header) — the signed-in account's own username + email
    path('me/', views.get_current_user, name='get_current_user'),
    # POST /me/username/ (Token in header) — rename the account (issue #594)
    path('me/username/', views.change_username, name='change_username'),
    # POST /me/email/ (Token in header) — ask to move to a new email; it takes
    # effect once the link sent to the new address is followed
    path('me/email/', views.request_email_change, name='request_email_change'),
    # POST /me/email/cancel/ (Token in header) — withdraw a pending email change
    path('me/email/cancel/', views.cancel_email_change, name='cancel_email_change'),

    # Signed-in devices (issue #699).
    # GET /me/devices/ (Token in header) — where the account is signed in
    path('me/devices/', views.get_signed_in_devices, name='get_signed_in_devices'),
    # POST /me/devices/sign-out-others/ (Token in header) — every device but this one
    path('me/devices/sign-out-others/', views.sign_out_other_devices, name='sign_out_other_devices'),
    # POST /me/devices/<uuid:device_identifier>/sign-out/ (Token in header)
    path('me/devices/<uuid:device_identifier>/sign-out/', views.sign_out_device, name='sign_out_device'),

    # POST /profile/photo/ (Token in header)
    path('profile/photo/', views.set_profile_photo, name='set_profile_photo'),

    # POST /profile/photo/remove/ (Token in header)
    path('profile/photo/remove/', views.remove_profile_photo, name='remove_profile_photo'),

    # POST /profile/bio/ (Token in header) — set or clear the caller's bio
    path('profile/bio/', views.set_bio, name='set_bio'),
    # POST /profile/mood/ (Token in header) — set or clear the caller's mood
    path('profile/mood/', views.set_mood, name='set_mood'),

    # Positive interest tags (issues #446/#35).
    # GET /interests/options/ — public: the curated bucket vocabulary (registration needs it).
    path('interests/options/', views.get_interest_options, name='get_interest_options'),
    # GET /interests/ (Token in header) — the caller's current interest selection.
    path('interests/', views.get_interests, name='get_interests'),
    # POST /interests/set/ (Token in header) — replace the caller's interest selection.
    path('interests/set/', views.set_interests, name='set_interests'),

    # =========================================================================
    # PUSH NOTIFICATIONS (issue #342)
    # =========================================================================
    # POST /devices/register/ (Token in header) — register/refresh a push token
    path('devices/register/', views.register_device, name='register_device'),

    # GET/POST /notifications/preferences/ (Token in header) — per-type push
    # notification toggles shown in Settings
    path('notifications/preferences/', views.notification_preferences, name='notification_preferences'),

    # GET /users/followers/ (Token in header) — the requester's own followers
    path('users/followers/', views.get_followers, name='get_followers'),

    # GET /users/following/ (Token in header) — the requester's own following
    path('users/following/', views.get_following, name='get_following'),

    # GET /users/<str:username>/profile/ (Token in header)
    path('users/<str:username>/profile/', views.get_profile_details, name='get_profile_details'),

    # =========================================================================
    # APPEALS
    # =========================================================================
    # GET /appeals/hidden/posts/<int:batch>/ (Token in header)
    path('appeals/hidden/posts/<int:batch>/', views.get_hidden_posts, name='get_hidden_posts'),

    # GET /appeals/hidden/comments/<int:batch>/ (Token in header)
    path('appeals/hidden/comments/<int:batch>/', views.get_hidden_comments, name='get_hidden_comments'),

    # GET /appeals/mine/<int:batch>/ (Token in header)
    path('appeals/mine/<int:batch>/', views.get_my_appeals, name='get_my_appeals'),

    # POST /appeals/submit/ (Token in header)
    path('appeals/submit/', views.submit_appeal, name='submit_appeal'),
]