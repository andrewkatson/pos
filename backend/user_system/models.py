import logging
import uuid
from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import models, transaction
from django.db.models import Q
from django.utils import timezone
from .constants import (
    NEVER_RUN, BAN_TYPE_OUTRIGHT, BAN_TYPE_SHADOW,
    HIDDEN_REASON_NONE, HIDDEN_REASON_REPORTS, HIDDEN_REASON_CLASSIFIER,
    HIDDEN_REASON_PENDING_CLASSIFICATION, HIDDEN_REASON_CLASSIFIER_FINAL,
    NON_APPEALABLE_HIDDEN_REASONS,
    POST_STATUS_PENDING, POST_STATUS_APPROVED, POST_STATUS_REJECTED,
    POST_STATUS_REJECTED_FINAL,
    APPEAL_STATUS_PENDING, APPEAL_STATUS_APPROVED, APPEAL_STATUS_DENIED,
    APPEAL_TARGET_POST, APPEAL_TARGET_COMMENT, APPEAL_TARGET_BAN,
    REVIEW_TARGET_ACCOUNT,
    REVIEW_STATUS_PENDING, REVIEW_STATUS_CLEARED, REVIEW_STATUS_ESCALATED,
    REVIEW_STATUS_HIDDEN, REVIEW_STATUS_DISMISSED, TERMINAL_REVIEW_STATUSES,
    FOLLOW_CATEGORY_CHOICES, FOLLOW_CATEGORY_FOLLOWING,
    POST_AUDIENCE_CHOICES, POST_AUDIENCE_PUBLIC,
    MAX_TAG_LENGTH,
    MAX_FREEFORM_INTEREST_LENGTH,
    PROFILE_IMAGE_STATUS_NONE,
    DEFAULT_STYLE_KEY,
    DEVICE_PLATFORM_CHOICES, MAX_DEVICE_TOKEN_LENGTH,
    DEFAULT_UNCOMPRESSED_IMAGE_LIMIT,
    DEFAULT_PASSKEY_NAME, MAX_PASSKEY_NAME_LENGTH,
    IMAGE_REPLACEMENT_DIFFERENT, IMAGE_REPLACEMENT_FAILED, IMAGE_REPLACEMENT_PENDING, IMAGE_REPLACEMENT_REJECTED,
)

logger = logging.getLogger(__name__)


def notify_user_of_outright_ban(ban):
    """Email a user that their account has been suspended.

    Only outright bans are announced — shadow bans are intentionally silent so
    the user stays unaware. A mail failure must never block the ban, so it is
    logged and swallowed (matching the new-device login email behaviour).
    """
    if ban.ban_type != BAN_TYPE_OUTRIGHT or not ban.is_in_effect():
        return
    if not ban.user.email:
        return

    if ban.expires:
        duration = f"until {ban.expires:%Y-%m-%d %H:%M UTC}"
    else:
        duration = "permanently"
    reason = (ban.reason or "").strip()
    reason_line = f"\n\nReason: {reason}" if reason else ""

    body = (
        "Your account has been suspended for violating our community "
        f"guidelines. The suspension is in effect {duration}.{reason_line}\n\n"
        "If you believe this was a mistake, you can reply to this email to "
        "appeal."
    )
    try:
        send_mail(
            "Your account has been suspended",
            body,
            settings.EMAIL_HOST_USER,
            [ban.user.email],
        )
    except Exception:
        logger.exception(f"Failed to send ban notification email for user_id {ban.user_id}")


def notify_user_of_appeal_resolution(appeal, outcome_label):
    """Email the appellant that their appeal was approved or denied.

    Best-effort, like the ban email: a mail failure is logged and swallowed so
    it never blocks resolving the appeal.
    """
    user = appeal.appellant
    if not user.email:
        return
    note = (appeal.resolution_note or "").strip()
    note_line = f"\n\nNote from the moderation team: {note}" if note else ""
    body = (
        f"Your appeal has been reviewed and was {outcome_label}.{note_line}"
    )
    try:
        send_mail(
            "Update on your appeal",
            body,
            settings.EMAIL_HOST_USER,
            [user.email],
        )
    except Exception:
        logger.exception(f"Failed to send appeal resolution email for appeal_id {appeal.appeal_identifier}")


# The model to explicitly define the "follow" relationship
class UserFollow(models.Model):
    user_from = models.ForeignKey(settings.AUTH_USER_MODEL, related_name='following_set', on_delete=models.CASCADE)
    user_to = models.ForeignKey(settings.AUTH_USER_MODEL, related_name='followers_set', on_delete=models.CASCADE)
    # The relationship category the follower (user_from) assigns to the person
    # they follow (user_to). Drives both feed filtering and post audience
    # (issue #392). Defaults to the plain "following" bucket, so an ordinary
    # follow keeps working unchanged.
    category = models.CharField(max_length=16, choices=FOLLOW_CATEGORY_CHOICES,
                                default=FOLLOW_CATEGORY_FOLLOWING)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'user_system'
        constraints = [
            models.UniqueConstraint(fields=['user_from', 'user_to'], name='unique_followers')
        ]


# A pending request to follow a private account (issue #96). Kept apart from
# UserFollow on purpose: every audience/visibility join reads UserFollow, so a
# pending request must never look like a follow edge to any of them. Approving
# the request turns it into a UserFollow carrying the category the requester
# asked for; denying or cancelling just deletes it.
class FollowRequest(models.Model):
    user_from = models.ForeignKey(settings.AUTH_USER_MODEL, related_name='follow_requests_sent',
                                  on_delete=models.CASCADE)
    user_to = models.ForeignKey(settings.AUTH_USER_MODEL, related_name='follow_requests_received',
                                on_delete=models.CASCADE)
    # The relationship category the requester picked when asking (follow_user
    # accepts one), applied to the follow edge once the request is approved.
    category = models.CharField(max_length=16, choices=FOLLOW_CATEGORY_CHOICES,
                                default=FOLLOW_CATEGORY_FOLLOWING)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'user_system'
        constraints = [
            models.UniqueConstraint(fields=['user_from', 'user_to'], name='unique_follow_requests')
        ]
        # Serves the owner's keyset-paginated request list
        # (WHERE user_to = ? AND id < ? ORDER BY id DESC LIMIT n) straight off the
        # index, so a page costs the same however large the backlog.
        indexes = [
            models.Index(fields=['user_to', '-id'], name='follow_request_owner_idx'),
        ]


# The model to explicitly define the "block" relationship
class UserBlock(models.Model):
    user_blocker = models.ForeignKey(settings.AUTH_USER_MODEL, related_name='blocking_set', on_delete=models.CASCADE)
    user_blocked = models.ForeignKey(settings.AUTH_USER_MODEL, related_name='blocked_by_set', on_delete=models.CASCADE)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'user_system'
        constraints = [
            models.UniqueConstraint(fields=['user_blocker', 'user_blocked'], name='unique_blocks')
        ]


# The non-admin user class (no changes needed here)
class PositiveOnlySocialUser(AbstractUser):
    verification_token = models.TextField(null=True, blank=True, default=None)
    verification_token_expires = models.DateTimeField(null=True, blank=True, default=None)
    reset_token = models.TextField(null=True, blank=True, default=None)
    reset_token_expires = models.DateTimeField(null=True, blank=True, default=None)
    report_id = models.TextField(null=True)
    verification_report_status = models.TextField(default=NEVER_RUN)
    identity_is_verified = models.BooleanField(default=False)
    is_adult = models.BooleanField(default=False)
    verification_failed_attempts = models.IntegerField(default=0)
    verification_lockout_until = models.DateTimeField(null=True, blank=True, default=None)

    # Email-address verification. Distinct from identity_is_verified (age/identity)
    # and from verification_token above (password reset). Login and all
    # authenticated endpoints are refused until the address is verified.
    #
    # The default is True (grandfathered-safe): any account created by a path
    # other than registration — a superuser, a fixture, or old app code still
    # running mid rolling-deploy — is usable rather than permanently locked out
    # with no token to verify. Registration is the only path that gates: it
    # issues a verification token, which explicitly flips this to False (see
    # _issue_email_verification_token in views).
    email_verified = models.BooleanField(default=True)
    email_verification_token = models.TextField(null=True, blank=True, default=None)
    email_verification_token_expires = models.DateTimeField(null=True, blank=True, default=None)

    # Changing the registered email (issue #594). A requested address waits here
    # until its owner clicks the link sent to it; `email` (and so login, password
    # reset and every notice) keeps using the current address meanwhile, and the
    # account stays verified throughout. Only the token's SHA-256 hash is kept,
    # the same scheme as email_verification_token. Requesting another change
    # replaces all three; confirming or cancelling clears them.
    pending_email = models.EmailField(null=True, blank=True, default=None)
    pending_email_token = models.TextField(null=True, blank=True, default=None, db_index=True)
    pending_email_token_expires = models.DateTimeField(null=True, blank=True, default=None)

    # When the username was last changed (issue #594), for the cooldown between
    # renames. Null for an account that has kept the name it started with.
    username_changed_time = models.DateTimeField(null=True, blank=True, default=None)

    # Time-based one-time-password (TOTP) two-factor authentication. The shared
    # secret has to be stored as entered (both sides derive the same code from
    # it), unlike the tokens above which are only kept hashed. totp_enabled
    # flips on only once the user confirms a working authenticator (see
    # confirm_totp in views); a secret without the flag is a pending, inert
    # enrollment. totp_last_used_step records the last accepted 30-second time
    # step so a code captured in transit cannot be replayed while still fresh.
    totp_secret = models.TextField(null=True, blank=True, default=None)
    totp_enabled = models.BooleanField(default=False)
    totp_last_used_step = models.BigIntegerField(null=True, blank=True, default=None)

    # Profile photo (issue #7). profile_image_url is the approved, live photo
    # shown to everyone next to this user's name; it is only ever set once the
    # async image classifier approves it. pending_profile_image_url is a freshly
    # uploaded photo still under review — visible only to its owner as a
    # "reviewing" state — which the worker either promotes into
    # profile_image_url (approving) or drops (rejecting), never showing an
    # unclassified image to others. profile_image_status mirrors the post
    # classification lifecycle (none/pending/approved/rejected) and
    # profile_image_reason_code carries a rejected photo's public reason so the
    # owner is told why. attempts/alerted/classification_time back the
    # sweep_classifications reconciliation exactly like their Post counterparts
    # (classification_time is bumped on every worker attempt so "stuck" means
    # "no recent activity", not merely "old"). See constants
    # PROFILE_IMAGE_STATUS_*.
    profile_image_url = models.TextField(null=True, blank=True, default=None)
    pending_profile_image_url = models.TextField(null=True, blank=True, default=None)
    # BlurHash placeholder for the *approved* photo (issue #460), the avatar
    # counterpart of Post.image_blurhash: computed best-effort by the worker when
    # it approves a photo, cleared when the photo is removed, and never computed
    # for a pending or rejected upload (nobody else may see those). Null means the
    # clients fall back to their plain avatar placeholder.
    profile_image_blurhash = models.TextField(null=True, blank=True, default=None)
    profile_image_status = models.TextField(default=PROFILE_IMAGE_STATUS_NONE)
    profile_image_reason_code = models.TextField(null=True, blank=True, default=None)
    profile_image_classification_attempts = models.IntegerField(default=0)
    profile_image_classification_alerted = models.BooleanField(default=False)
    profile_image_classification_time = models.DateTimeField(null=True, blank=True, default=None)

    # Free-text profile bio (issue #380). A short blurb the user writes about
    # themselves, shown on their profile. Unlike the photo it is plain text, so
    # it is moderated synchronously by the text classifier on write (exactly like
    # a username or a comment) rather than through the async image pipeline —
    # there is no pending/approved lifecycle: a bio that fails the positivity
    # check is simply rejected and never stored. Empty string means "no bio".
    bio = models.TextField(default="", blank=True)

    # Profile mood (issue #628): a short line shown next to the username — one
    # of MOOD_PRESETS or the user's own text. Free text is moderated on write
    # exactly like the bio (rejected, never stored, when it is not positive).
    # Empty string means "no mood".
    mood = models.TextField(default="", blank=True)

    # How many uncompressed post images this account may hold at once (issue
    # #651). Per account so it can be raised for one member without a deploy.
    uncompressed_image_limit = models.PositiveIntegerField(default=DEFAULT_UNCOMPRESSED_IMAGE_LIMIT)

    # Private account (issue #96). A private account's posts are visible only to
    # its approved followers (and itself), and following it takes a request the
    # owner approves. Comments are unaffected — each carries its own audience.
    is_private = models.BooleanField(default=False)

    # Google sign-in (issue #10). The `sub` claim from a Google ID token: the
    # stable, per-account identifier Google guarantees is never reused and never
    # changes, which an email address is not (people rename mailboxes, and a
    # freed address can be reassigned). It is therefore the join key, and the
    # email is only ever used to *find* an existing account to link on the first
    # Google sign-in. Null for every password-only account; unique so one Google
    # account can never end up attached to two members.
    google_sub = models.TextField(null=True, blank=True, unique=True, default=None)

    # When, and to which version, the member agreed to the privacy policy and
    # terms of service. The version is the one the client says it displayed
    # (each client bundles its own copy of the texts, so an older app build
    # shows an older version than constants.POLICY_VERSION), or null if the
    # client didn't say. Stamped at account creation:
    # always for a Google sign-up, since login/google/ refuses to create an
    # account without `accepted_policies`, and for a password registration when
    # the client sent the flag. Null for accounts created before this existed,
    # or by a client too old to send it.
    policies_accepted_time = models.DateTimeField(null=True, blank=True, default=None)
    policies_accepted_version = models.TextField(null=True, blank=True, default=None)

    creation_time = models.DateTimeField(auto_now_add=True, null=True, blank=True)
    updated_time = models.DateTimeField(auto_now=True, null=True, blank=True)

    # Sequential "I'm #n on the app!" join number (issue #198). Assigned once,
    # in registration order, and never reused. Nullable because: the primary key
    # is a UUID (so the number can't be derived from it), existing rows are
    # backfilled by a data migration ordered on creation_time, and a rare
    # assignment failure must not block registration. A null number is harmless
    # but not self-healing — the `backfill_membership_numbers` management command
    # assigns one to any account left null. unique so two members can never claim
    # the same number.
    membership_number = models.PositiveIntegerField(null=True, blank=True, unique=True, default=None)
    id = models.UUIDField(default=uuid.uuid4, primary_key=True, unique=True, editable=False)
    following = models.ManyToManyField('self', through=UserFollow, through_fields=('user_from', 'user_to'),
                                       symmetrical=False, related_name='followers')
    blocked = models.ManyToManyField('self', through=UserBlock, through_fields=('user_blocker', 'user_blocked'),
                                       symmetrical=False, related_name='blocked_by')

    # Positive interest buckets this user wants to see more of (issues #446/#35).
    # The union of the preset buckets they explicitly picked and the buckets
    # their freeform interest terms mapped to (see UserFreeformInterest). The
    # feed weighting intersects this set against each post's interest_categories,
    # so it is stored denormalized here to keep ranking a single DB join with no
    # per-request classifier work. Rebuilt wholesale on every /interests/ write.
    interest_categories = models.ManyToManyField('InterestCategory', related_name='interested_users', blank=True)

    def __str__(self):
        return self.username


# An API session token. login_identifier ties together everything one sign-in on
# one device owns, which is what the signed-in devices list shows and signs out
# (issue #699, see user_system.sessions). It and the fields after it are null or
# blank on sessions from before they existed, until the session is next used.
class Session(models.Model):
    management_token = models.TextField(null=True)
    management_user = models.ForeignKey(PositiveOnlySocialUser, on_delete=models.CASCADE)
    ip = models.TextField(null=True)
    login_identifier = models.UUIDField(null=True, blank=True, default=None)
    user_agent = models.CharField(max_length=512, default='', db_default='', blank=True)
    # When the device signed in. A remember-me refresh carries it over.
    login_time = models.DateTimeField(null=True, blank=True, default=None)
    last_active_time = models.DateTimeField(null=True, blank=True, default=None)


# The remember-me credentials of a login.
class LoginCookie(models.Model):
    series_identifier = models.UUIDField(default=uuid.uuid4, primary_key=True, unique=True, editable=False)
    token = models.TextField(null=True)
    cookie_user = models.ForeignKey(PositiveOnlySocialUser, on_delete=models.CASCADE)
    # The same value as on the login's sessions (see Session).
    login_identifier = models.UUIDField(null=True, blank=True, default=None)


# A username an account recently gave up by renaming (issue #594). For
# USERNAME_HOLD_DAYS the old name stays reserved for its former owner — nobody
# else can register, rename to, or be generated it — and every
# `users/<username>/…` route still resolves it to that account, so share links,
# push notifications already delivered and other clients' cached names keep
# working, and nobody can pick up a just-freed name to pass themselves off as its
# previous owner. A hold past `expires` is ignored everywhere and is deleted the
# next time anyone renames; one name has at most one row, replaced when the name
# is given up again later.
class UsernameHold(models.Model):
    username = models.CharField(max_length=150, unique=True)
    user = models.ForeignKey(PositiveOnlySocialUser, related_name='username_holds', on_delete=models.CASCADE)
    expires = models.DateTimeField(db_index=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'user_system'


# A pending two-factor login. Issued by login_user once the password (and ban
# and email-verification) checks pass but the account has TOTP enabled: no
# session exists until the user proves possession of their authenticator at
# login/2fa/. Only the SHA-256 hash of the challenge token is stored, the same
# scheme as the email-verification and password-reset tokens. Rows are deleted
# on success, when the attempt limit is hit, and whenever the same user starts a
# new login (only one challenge is ever live per user). A login that is started
# and abandoned would otherwise leave its row behind indefinitely, so the
# cleanup_expired_two_factor_challenges management command sweeps expired rows.
class TwoFactorChallenge(models.Model):
    user = models.ForeignKey(PositiveOnlySocialUser, related_name='two_factor_challenges', on_delete=models.CASCADE)
    # Looked up by hash on every second login step, so it is indexed; unique
    # because a challenge token is a fresh 256-bit random value. expires is
    # indexed for the cleanup_expired_two_factor_challenges management command,
    # which sweeps abandoned challenges the login flow never got back to.
    token_hash = models.TextField(unique=True, db_index=True)
    expires = models.DateTimeField(db_index=True)
    remember_me = models.BooleanField(default=False)
    failed_attempts = models.IntegerField(default=0)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'user_system'


# A single-use recovery code for two-factor authentication, issued in a batch
# when TOTP is confirmed. Stored hashed. A consumed code keeps its row with
# used_at set (rather than being deleted) so clients can report how many
# codes remain.
class RecoveryCode(models.Model):
    user = models.ForeignKey(PositiveOnlySocialUser, related_name='recovery_codes', on_delete=models.CASCADE)
    code_hash = models.TextField()
    used_at = models.DateTimeField(null=True, blank=True, default=None)

    class Meta:
        app_label = 'user_system'


# A passkey (WebAuthn credential) a member can sign in with instead of a password
# (issue #694). Only the public half is here; the private key never leaves the
# member's device or password manager, so this table is no use to a thief.
class Passkey(models.Model):
    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    user = models.ForeignKey(PositiveOnlySocialUser, related_name='passkeys', on_delete=models.CASCADE)
    # The authenticator's own identifier for the key, base64url without padding,
    # which is the form every client sends it in.
    credential_id = models.TextField(unique=True)
    public_key = models.BinaryField()
    # Goes up with each use on hardware keys, so a lower one means a clone.
    # Synced passkeys always report 0, which is not checked.
    sign_count = models.BigIntegerField(default=0)
    # How the device can be reached ("internal", "hybrid", "usb", ...), passed
    # back when adding another so a device that already has one is recognised.
    transports = models.JSONField(default=list, blank=True)
    name = models.CharField(max_length=MAX_PASSKEY_NAME_LENGTH, default=DEFAULT_PASSKEY_NAME)
    creation_time = models.DateTimeField(auto_now_add=True)
    last_used_time = models.DateTimeField(null=True, blank=True, default=None)

    class Meta:
        app_label = 'user_system'


# An outstanding passkey challenge. `user` is the member adding a passkey, or
# null for a sign-in, where nobody has said who they are yet; one is never
# accepted as the other. Deleted the moment it is presented, whether or not the
# response then verifies, so each works once. Expired rows are swept whenever a
# new challenge is issued.
#
# A row with `is_google_nonce` is not a go-ahead for anything. It is the value an
# account with no password must get Google to sign before it may add a passkey,
# and anyone with a session can ask for one.
class PasskeyChallenge(models.Model):
    user = models.ForeignKey(PositiveOnlySocialUser, related_name='passkey_challenges', on_delete=models.CASCADE,
                             null=True, blank=True, default=None)
    challenge_hash = models.TextField(unique=True)
    is_google_nonce = models.BooleanField(default=False)
    expires = models.DateTimeField(db_index=True)

    class Meta:
        app_label = 'user_system'


# A device a user has logged in from, identified by its IP and, for the apps, the
# random ID each install makes up for itself. Browsers and older app versions send
# no ID (it is blank) and are identified by their User-Agent instead, which is
# stored as sent but compared without version numbers (see device_identity.py).
# The first time a user logs in from a device we have not recorded before we
# email them so they are alerted to the new login. Kept as its own
# record rather than relying on Session rows because those are deleted on
# logout/ban, which would make the same device look "new" again.
class KnownDevice(models.Model):
    user = models.ForeignKey(PositiveOnlySocialUser, related_name='known_devices', on_delete=models.CASCADE)
    ip = models.TextField()
    user_agent = models.CharField(max_length=512,default="", blank=True)
    device_id = models.CharField(max_length=36, default="", db_default="", blank=True)
    first_seen = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'user_system'
        constraints = [
            models.UniqueConstraint(fields=['user', 'ip', 'user_agent', 'device_id'], name='unique_user_ip_user_agent_device_id')
        ]

    def __str__(self):
        return f"{self.user} @ {self.ip}/{self.user_agent[:80]}"


# A device a user has registered to receive native push notifications on
# (issues #342/#343). A user has many devices; a device can move between
# accounts, so the natural key is (platform, token) and re-registering an
# existing token repoints user/updated_at rather than duplicating. Push is
# best-effort (see user_system.push): a stale row here is cheap because the send
# path deletes any token a provider reports as unregistered.
class DeviceToken(models.Model):
    user = models.ForeignKey(PositiveOnlySocialUser, related_name='device_tokens', on_delete=models.CASCADE)
    platform = models.CharField(max_length=16, choices=DEVICE_PLATFORM_CHOICES)
    # Bounded at the DB layer (not just the view) so no insertion path — admin,
    # a fixture, future code — can store a value too long for the (platform,
    # token) UNIQUE btree index.
    token = models.CharField(max_length=MAX_DEVICE_TOKEN_LENGTH)
    updated_at = models.DateTimeField(auto_now=True)
    # The login the token was registered under (see Session), so signing that
    # device out also stops its notifications (issue #699).
    login_identifier = models.UUIDField(null=True, blank=True, default=None)

    class Meta:
        app_label = 'user_system'
        constraints = [
            models.UniqueConstraint(fields=['platform', 'token'], name='unique_platform_token')
        ]

    def __str__(self):
        # A device token is effectively a credential; keep it out of admin UIs,
        # logs, and error reports — identify the row by user + platform + pk only.
        return f"{self.user} [{self.platform}] #{self.pk}"


# A user's opt-out of one push notification type (issues #342/#343). Preferences
# default to enabled, so a row exists only once the user has toggled a type in
# Settings; its absence means "on". notification_type is validated against
# PUSH_TYPES at the view layer (kept a plain CharField here so adding a new type
# needs no migration). send_push consults is_push_type_enabled before sending.
class NotificationPreference(models.Model):
    user = models.ForeignKey(PositiveOnlySocialUser, related_name='notification_preferences', on_delete=models.CASCADE)
    notification_type = models.CharField(max_length=32)
    enabled = models.BooleanField(default=True)

    class Meta:
        app_label = 'user_system'
        constraints = [
            models.UniqueConstraint(fields=['user', 'notification_type'], name='unique_user_notification_type')
        ]

    def __str__(self):
        return f"{self.user} {self.notification_type}={self.enabled}"


class UserBanManager(models.Manager):
    def active(self):
        """Bans that are currently in effect (no expiry, or expiry in the future)."""
        return self.filter(models.Q(expires__isnull=True) | models.Q(expires__gt=timezone.now()))


# A ban applied to a user. Kept as a separate record rather than a flag on the
# user so there is an audit trail and a future appeals system can reference
# the specific ban.
class UserBan(models.Model):
    BAN_TYPE_CHOICES = [
        (BAN_TYPE_OUTRIGHT, 'Outright'),
        (BAN_TYPE_SHADOW, 'Shadow'),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, related_name='bans', on_delete=models.CASCADE)
    ban_type = models.TextField(choices=BAN_TYPE_CHOICES, default=BAN_TYPE_OUTRIGHT)
    reason = models.TextField(null=True, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    expires = models.DateTimeField(null=True, blank=True, default=None)
    banned_by = models.ForeignKey(settings.AUTH_USER_MODEL, related_name='bans_issued', null=True, blank=True,
                                  on_delete=models.SET_NULL)

    objects = UserBanManager()

    class Meta:
        app_label = 'user_system'

    def is_in_effect(self):
        return self.expires is None or self.expires > timezone.now()

    def save(self, *args, **kwargs):
        # Whether this record was already an in-effect outright ban before the
        # save, so we can email only when it *transitions into* that state
        # (newly issued, shadow→outright, or expiry extended past now) and not
        # on ordinary edits like a reason change.
        was_active_outright = False
        if not self._state.adding:
            previous = type(self).objects.filter(pk=self.pk).only('ban_type', 'expires').first()
            if previous is not None:
                was_active_outright = (previous.ban_type == BAN_TYPE_OUTRIGHT
                                       and previous.is_in_effect())

        super().save(*args, **kwargs)

        # An outright ban must terminate the user's live sessions immediately.
        # Shadow bans leave sessions alone so the user stays unaware, and
        # already-expired bans (e.g. recording a historical ban) must not log
        # the user out.
        if self.ban_type == BAN_TYPE_OUTRIGHT and self.is_in_effect():
            Session.objects.filter(management_user=self.user).delete()
            LoginCookie.objects.filter(cookie_user=self.user).delete()
            if not was_active_outright:
                notify_user_of_outright_ban(self)

    def __str__(self):
        return f"{self.ban_type} ban on {self.user}"


# Why a post or comment is hidden, shared by Post and Comment. An empty reason
# means no cause is recorded — usually paired with hidden=False, but also with
# already-hidden rows that predate this field. A non-empty reason records what
# hid it so the appeal system can tell the author and decide what is appealable.
HIDDEN_REASON_CHOICES = [
    (HIDDEN_REASON_NONE, 'Unspecified'),
    (HIDDEN_REASON_REPORTS, 'Reports'),
    (HIDDEN_REASON_CLASSIFIER, 'Classifier'),
    (HIDDEN_REASON_PENDING_CLASSIFICATION, 'Pending classification'),
    (HIDDEN_REASON_CLASSIFIER_FINAL, 'Classifier (final)'),
]


# A post on the website
class Post(models.Model):
    post_identifier = models.UUIDField(default=uuid.uuid4, primary_key=True, unique=True, editable=False)
    image_url = models.TextField(null=True)
    # A tiny BlurHash string (issue #387) the clients decode into a blurred
    # preview of the image, shown while the full image is still loading so a
    # feed tile is a soft blur of the real photo instead of a grey square.
    # Computed best-effort by the classification worker once it has fetched and
    # decoded the image; stays null for text-only posts, or when encoding fails
    # (the clients then fall back to their existing plain placeholder).
    image_blurhash = models.TextField(null=True, blank=True, default=None)
    # Whether the source image is the author's original rather than a re-encoded
    # copy (issue #651). Holds one of the author's uncompressed_image_limit slots.
    is_uncompressed = models.BooleanField(default=False)
    # SHA-256 (hex) of the author's original photo with its metadata stripped,
    # so the original can be recognized if it is uploaded later. Verified by us
    # only when is_uncompressed; otherwise it is whatever the client claimed.
    # Null for text posts, posts older than this, and older clients.
    image_sha256 = models.CharField(max_length=64, null=True, blank=True, default=None)
    caption = models.TextField(null=True)
    # Whole-caption font choice and whole-tile background color (issue #318),
    # stored as curated allow-list keys (see ALLOWED_CAPTION_FONTS /
    # ALLOWED_BACKGROUND_COLORS). "default" reproduces the pre-#318 rendering.
    caption_font = models.TextField(default=DEFAULT_STYLE_KEY)
    background_color = models.TextField(default=DEFAULT_STYLE_KEY)
    creation_time = models.DateTimeField(auto_now_add=True, null=True,
                                         blank=True)
    updated_time = models.DateTimeField(auto_now=True, null=True, blank=True)
    # When the author last edited the caption (issue #462); null if never.
    # Distinct from updated_time, which auto_now bumps on every save — a
    # classification transition or a comments lock is not an edit. Clients show
    # "edited" whenever it is set, so a caption changed after people liked or
    # commented on it never passes for the original.
    edited_time = models.DateTimeField(null=True, blank=True, default=None)
    author = models.ForeignKey(PositiveOnlySocialUser, on_delete=models.CASCADE)
    # Who may see this post (issue #392). Defaults to public so posts created
    # before the feature — and by clients that never send an audience — behave
    # exactly as they did: visible to everyone. See visibility.visible_posts.
    audience = models.CharField(max_length=16, choices=POST_AUDIENCE_CHOICES,
                                default=POST_AUDIENCE_PUBLIC)
    # Whether the author has turned off commenting on this post (issue #492),
    # either at creation time or afterward via lock_comments/unlock_comments.
    # Defaults to False so every pre-existing post keeps accepting comments.
    # Only gates *new* top-level comments and replies (comment_on_post /
    # reply_to_comment_thread) — existing comments stay visible either way.
    comments_disabled = models.BooleanField(default=False)
    hidden = models.BooleanField(default=False)
    hidden_reason = models.TextField(choices=HIDDEN_REASON_CHOICES, default=HIDDEN_REASON_NONE, blank=True)
    # Hashtags parsed from the caption at creation time (issue #379). Stored
    # normalized (lowercased) in a shared Tag table so #Sunset and #sunset are
    # the same tag and browsing by tag is a simple join. Visibility of a tagged
    # post is still governed entirely by visible_posts / the block filters, so
    # a pending or hidden post's tags never leak into another user's tag feed.
    tags = models.ManyToManyField('Tag', related_name='posts', blank=True)

    # Positive interest buckets assigned to this post by the offline categorizer
    # (issues #446/#35), drawn from the curated INTEREST_CATEGORY vocabulary.
    # Distinct from `tags` (open-vocabulary caption hashtags): these are the
    # controlled labels the feed weighting joins the viewer's interests against.
    # Assigned asynchronously once a post is approved (tasks.categorize_post),
    # so a fresh post simply has none until the worker runs.
    interest_categories = models.ManyToManyField('InterestCategory', related_name='posts', blank=True)

    # Async classification bookkeeping (issue #282). classification_attempts
    # counts worker runs so retries stay bounded and the sweep can alert on a
    # stuck post; classification_reason_code stores the public reason code of a
    # classifier rejection so the status endpoint can report it long after the
    # worker ran (inline responses used to carry it, but the worker has no
    # request to respond to).
    classification_attempts = models.IntegerField(default=0)
    classification_reason_code = models.TextField(null=True, blank=True, default=None)
    # Set by sweep_classifications after it error-logs a post whose retry
    # budget is spent, so the operator alert fires exactly once per post
    # instead of on every cron run.
    classification_alerted = models.BooleanField(default=False)
    # Which cascade tiers have judged this post (issue #511), so each later
    # round of review — a retry, a report-triggered re-review — starts with a
    # model that has not. `classification_models_tried` is every tier consulted;
    # `classification_model_chain` is the tiers whose score settled a verdict,
    # in order, its last entry being the final determiner of the latest
    # decision. Both cover the current cycle only and are cleared together once
    # every tier has decided once. Maintained by classifiers/model_chain.py;
    # never exposed to users.
    classification_models_tried = models.JSONField(default=list, blank=True)
    classification_model_chain = models.JSONField(default=list, blank=True)

    @property
    def classification_status(self):
        """The author-facing classification lifecycle state, derived from
        hidden_reason. Report-hiding is orthogonal: a reported post already
        passed classification, so it reads as approved here."""
        if self.hidden_reason == HIDDEN_REASON_PENDING_CLASSIFICATION:
            return POST_STATUS_PENDING
        if self.hidden_reason == HIDDEN_REASON_CLASSIFIER:
            return POST_STATUS_REJECTED
        if self.hidden_reason == HIDDEN_REASON_CLASSIFIER_FINAL:
            return POST_STATUS_REJECTED_FINAL
        return POST_STATUS_APPROVED

    @property
    def appealable(self):
        """Whether the author may appeal this post's hidden state. A pure
        function of hidden_reason: pending posts have nothing to appeal and a
        final rejection is terminal."""
        return self.hidden and self.hidden_reason not in NON_APPEALABLE_HIDDEN_REASONS


class PostImageReplacement(models.Model):
    """An original waiting to take the place of a live post's compressed photo
    (issue #651), or the reason the last one didn't.

    Kept apart from the post so nothing about the post changes until the new
    photo has been checked. While pending it holds one of the author's
    uncompressed_image_limit slots. A failed one keeps no image.
    """
    STATUS_CHOICES = [
        (IMAGE_REPLACEMENT_PENDING, 'Being checked'),
        (IMAGE_REPLACEMENT_DIFFERENT, 'A different photo'),
        (IMAGE_REPLACEMENT_REJECTED, 'Rejected by the classifier'),
        (IMAGE_REPLACEMENT_FAILED, 'Could not be checked'),
    ]

    post = models.OneToOneField(Post, related_name='image_replacement', on_delete=models.CASCADE)
    image_url = models.TextField(null=True)
    image_sha256 = models.CharField(max_length=64)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=IMAGE_REPLACEMENT_PENDING)
    reason_code = models.TextField(null=True, blank=True, default=None)
    attempts = models.IntegerField(default=0)
    # Held by the worker checking it, so a duplicate job leaves it alone. Not
    # the attempt count: that can't tell a running attempt from a finished one.
    claimed_until = models.DateTimeField(null=True, blank=True, default=None)
    # Bumped by every attempt, so the sweep can tell stuck from busy.
    updated_time = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = 'user_system'


class ReportQuerySet(models.QuerySet):
    def active(self):
        """Reports still standing against the content.

        Retracting a report does not delete its row — it stamps retracted_time
        (issue #467). The row lives on as a record that the account *filed* a
        report, which is what the daily budget counts, so report-then-retract
        cycling cannot refund budget and turn the cap into a formality. Every
        question about the content itself ("is this reported?", "how many
        reports?", "what did the reporters say?") asks this manager instead, so
        a withdrawn report counts for nothing where it should not.
        """
        return self.filter(retracted_time__isnull=True)


# A report on a post
class PostReport(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL,
                             on_delete=models.CASCADE)
    post = models.ForeignKey(Post, on_delete=models.CASCADE)
    creation_time = models.DateTimeField(auto_now_add=True, null=True,
                                         blank=True)
    reason = models.TextField(null=True)
    # Null while the report stands; set when its author withdraws it. See
    # ReportQuerySet.active for why the row is kept rather than deleted.
    retracted_time = models.DateTimeField(null=True, blank=True, default=None)

    objects = ReportQuerySet.as_manager()


# A like on a post
class PostLike(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL,
                             on_delete=models.CASCADE)
    post = models.ForeignKey(Post, on_delete=models.CASCADE)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['user', 'post'], name='unique_post_like')
        ]


# A hashtag harvested from post captions (issue #379). `name` is the tag text
# without the leading '#', stored lowercased so lookups are case-insensitive by
# construction. Tags are shared across posts via Post.tags (M2M), so a tag row
# outlives the posts that reference it; that is harmless — an unused tag is just
# a label nobody is currently pointing at.
class Tag(models.Model):
    name = models.CharField(max_length=MAX_TAG_LENGTH, unique=True)

    def __str__(self):
        return self.name


# A curated "positive interest" bucket (issues #446/#35). Unlike the open-vocab
# Tag above (harvested from whatever a user typed), the InterestCategory set is
# a fixed vocabulary seeded from constants.INTEREST_CATEGORY_CHOICES by a data
# migration. `slug` is the stable machine key sent over the wire; `name` is the
# human label clients display. Users point at these (interest_categories on the
# user), the offline categorizer tags posts with them, and the feed weighting
# joins the two — so the vocabulary staying finite and stable is load-bearing.
class InterestCategory(models.Model):
    slug = models.CharField(max_length=MAX_TAG_LENGTH, unique=True)
    name = models.CharField(max_length=MAX_TAG_LENGTH)

    class Meta:
        # Deterministic ordering for the options endpoint / admin listings.
        ordering = ['name']

    def __str__(self):
        return self.slug


# A single freeform interest term a user typed (issues #446/#35). Kept so the
# Settings/registration picker can show and let them remove what they entered
# ("hiking", "jazz"), distinct from the preset buckets. Each term passed the
# positive classifier on write; `categories` are ALL the preset buckets the
# freeform mapper matched it to (empty when the mapper found no match — the term
# is still stored and shown, it just contributes nothing to feed weighting).
# Storing every mapped bucket (not just one) means the user's interest_categories
# union can be rebuilt deterministically from these rows without re-classifying,
# so a term that maps to several buckets ("hiking" -> nature, outdoors) keeps
# them all across saves.
class UserFreeformInterest(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, related_name='freeform_interests',
                             on_delete=models.CASCADE)
    text = models.CharField(max_length=MAX_FREEFORM_INTEREST_LENGTH)
    # related_name='+': we never need to walk from a category back to the
    # freeform terms that mapped to it, so skip the reverse accessor.
    categories = models.ManyToManyField(InterestCategory, related_name='+', blank=True)
    creation_time = models.DateTimeField(auto_now_add=True, null=True, blank=True)

    class Meta:
        constraints = [
            # One row per (user, term). `text` is stored already normalized
            # (lowercased/stripped) by the write path, so this is a genuine
            # case-insensitive dedupe.
            models.UniqueConstraint(fields=['user', 'text'], name='unique_user_freeform_interest')
        ]

    def __str__(self):
        return f"{self.user_id}:{self.text}"


# A post the user has saved to look back on later (issue #193)
class SavedPost(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL,
                             on_delete=models.CASCADE)
    post = models.ForeignKey(Post, on_delete=models.CASCADE)
    creation_time = models.DateTimeField(auto_now_add=True, null=True,
                                         blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['user', 'post'], name='unique_saved_post')
        ]


# A thread of comments on a post
class CommentThread(models.Model):
    comment_thread_identifier = models.UUIDField(default=uuid.uuid4, primary_key=True, unique=True, editable=False)
    post = models.ForeignKey(Post, on_delete=models.CASCADE)
    creation_time = models.DateTimeField(auto_now_add=True, null=True,
                                         blank=True)
    updated_time = models.DateTimeField(auto_now=True, null=True, blank=True)


# A comment on a post
class Comment(models.Model):
    comment_identifier = models.UUIDField(default=uuid.uuid4, primary_key=True, unique=True, editable=False)
    comment_thread = models.ForeignKey(CommentThread, on_delete=models.CASCADE)
    body = models.TextField(null=True)
    # Inline rich-text formatting (issue #318): a list of range spans over the
    # plain `body`, e.g. [{"start": 0, "end": 4, "bold": true, "size": "large"}].
    # The `body` text itself is left untouched so moderation/classification and
    # all existing validation keep operating on plain text. Null means no
    # formatting (the common case).
    body_formatting = models.JSONField(null=True, blank=True, default=None)
    author = models.ForeignKey(settings.AUTH_USER_MODEL,
                               on_delete=models.CASCADE)
    creation_time = models.DateTimeField(auto_now_add=True, null=True,
                                         blank=True)
    updated_time = models.DateTimeField(auto_now=True, null=True, blank=True)
    # When the author last edited the body (issue #462); null if never. See
    # Post.edited_time.
    edited_time = models.DateTimeField(null=True, blank=True, default=None)
    # Who may see this comment (issue #445). Mirrors Post.audience: the same
    # nested-circle tiers, defaulting to public so comments created before the
    # feature — and by clients that never send an audience — stay visible to
    # everyone. Enforced centrally in visibility.visible_comments (listings) and
    # visibility.audience_admits (single-comment interaction gate), like posts.
    audience = models.CharField(max_length=16, choices=POST_AUDIENCE_CHOICES,
                                default=POST_AUDIENCE_PUBLIC)
    hidden = models.BooleanField(default=False)
    hidden_reason = models.TextField(choices=HIDDEN_REASON_CHOICES, default=HIDDEN_REASON_NONE, blank=True)
    # The same per-content model chain as on Post (issue #511): a comment is
    # classified once inline at creation and again by the report re-review, and
    # the second look must not fall to the tier that made the first call.
    classification_models_tried = models.JSONField(default=list, blank=True)
    classification_model_chain = models.JSONField(default=list, blank=True)


# A report on a comment
class CommentReport(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL,
                             on_delete=models.CASCADE)
    comment = models.ForeignKey(Comment, on_delete=models.CASCADE)
    creation_time = models.DateTimeField(auto_now_add=True, null=True,
                                         blank=True)
    reason = models.TextField(null=True)
    # As on PostReport: retraction stamps this rather than deleting the row.
    retracted_time = models.DateTimeField(null=True, blank=True, default=None)

    objects = ReportQuerySet.as_manager()


# A report on an account (issue #602): a complaint about who someone presents
# themselves as — their username, bio and profile photo — rather than about any
# one thing they posted. Reviewed through the same ModerationReview pipeline as
# post and comment reports.
class AccountReport(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, related_name='account_reports_filed',
                             on_delete=models.CASCADE)
    reported_user = models.ForeignKey(settings.AUTH_USER_MODEL, related_name='account_reports',
                                      on_delete=models.CASCADE)
    creation_time = models.DateTimeField(auto_now_add=True, null=True,
                                         blank=True)
    reason = models.TextField(null=True)
    # As on PostReport: retraction stamps this rather than deleting the row.
    retracted_time = models.DateTimeField(null=True, blank=True, default=None)

    objects = ReportQuerySet.as_manager()

    class Meta:
        app_label = 'user_system'


# A like on a comment
class CommentLike(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL,
                             on_delete=models.CASCADE)
    comment = models.ForeignKey(Comment, on_delete=models.CASCADE)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['user', 'comment'], name='unique_comment_like')
        ]


class AppealManager(models.Manager):
    def pending(self):
        """Appeals awaiting an admin decision."""
        return self.filter(status=APPEAL_STATUS_PENDING)


# An appeal a user files against a moderation action: a hidden post, a hidden
# comment, or a ban. Exactly one of post/comment/ban is set. Kept as its own
# record (rather than a flag on the target) so admins have a queue and an audit
# trail of who appealed what, when, and how it was resolved. A post or comment
# may be deleted as part of denying its appeal, so content_snapshot preserves
# what was appealed for the trail.
class Appeal(models.Model):
    APPEAL_STATUS_CHOICES = [
        (APPEAL_STATUS_PENDING, 'Pending'),
        (APPEAL_STATUS_APPROVED, 'Approved'),
        (APPEAL_STATUS_DENIED, 'Denied'),
    ]

    appeal_identifier = models.UUIDField(default=uuid.uuid4, primary_key=True, unique=True, editable=False)
    appellant = models.ForeignKey(settings.AUTH_USER_MODEL, related_name='appeals', on_delete=models.CASCADE)

    # Exactly one target is set. on_delete=SET_NULL so resolving (and deleting)
    # the target does not erase the appeal record.
    post = models.ForeignKey(Post, related_name='appeals', null=True, blank=True, on_delete=models.SET_NULL)
    comment = models.ForeignKey(Comment, related_name='appeals', null=True, blank=True, on_delete=models.SET_NULL)
    ban = models.ForeignKey(UserBan, related_name='appeals', null=True, blank=True, on_delete=models.SET_NULL)

    reason = models.TextField(null=True, blank=True)
    content_snapshot = models.TextField(null=True, blank=True)
    status = models.TextField(choices=APPEAL_STATUS_CHOICES, default=APPEAL_STATUS_PENDING)
    created = models.DateTimeField(auto_now_add=True)
    resolved_time = models.DateTimeField(null=True, blank=True, default=None)
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, related_name='appeals_resolved', null=True, blank=True,
                                    on_delete=models.SET_NULL)
    resolution_note = models.TextField(null=True, blank=True)

    objects = AppealManager()

    class Meta:
        app_label = 'user_system'
        constraints = [
            # At most one target may be set. We cannot require *exactly* one at
            # the DB level because on_delete=SET_NULL clears the target when the
            # post/comment/ban is deleted (e.g. when denying an appeal removes
            # the offending post); the "exactly one at creation" rule is
            # enforced by clean() and the appeal endpoints instead.
            models.CheckConstraint(
                name='appeal_has_at_most_one_target',
                condition=~(
                    (Q(post__isnull=False) & Q(comment__isnull=False))
                    | (Q(post__isnull=False) & Q(ban__isnull=False))
                    | (Q(comment__isnull=False) & Q(ban__isnull=False))
                ),
            ),
            # One appeal per post/comment, enforced at the DB level so two
            # concurrent submissions cannot both pass the application-side
            # exists() check and create duplicates.
            models.UniqueConstraint(
                fields=['post'], condition=Q(post__isnull=False),
                name='unique_appeal_per_post',
            ),
            models.UniqueConstraint(
                fields=['comment'], condition=Q(comment__isnull=False),
                name='unique_appeal_per_comment',
            ),
        ]

    @property
    def target(self):
        """The post, comment, or ban this appeal is about (whichever is set)."""
        return self.post or self.comment or self.ban

    def clean(self):
        targets = [self.post, self.comment, self.ban]
        if sum(t is not None for t in targets) != 1:
            raise ValidationError("An appeal must reference exactly one of a post, comment, or ban.")

    def save(self, *args, **kwargs):
        # Django does not run clean() on save()/create(), and the DB constraint
        # only forbids *two* targets (it must allow zero so SET_NULL can clear a
        # target when its post/comment/ban is deleted). Enforce the exactly-one
        # rule on insert here so a zero-target appeal can never be created; once
        # persisted, a later target-clearing delete is allowed.
        if self._state.adding:
            self.clean()
        super().save(*args, **kwargs)

    @property
    def target_kind(self):
        """'post', 'comment', or 'ban' — or None if the target was removed when
        the appeal was resolved (e.g. a denied post)."""
        if self.post_id:
            return APPEAL_TARGET_POST
        if self.comment_id:
            return APPEAL_TARGET_COMMENT
        if self.ban_id:
            return APPEAL_TARGET_BAN
        return None

    def _mark_resolved(self, status, resolved_by, note):
        self.status = status
        self.resolved_time = timezone.now()
        self.resolved_by = resolved_by
        if note:
            self.resolution_note = note
        self.save(update_fields=['status', 'resolved_time', 'resolved_by', 'resolution_note'])

    def _claim_pending(self):
        """Lock this appeal's row and confirm it is still pending, so two admins
        resolving the same appeal concurrently cannot both apply side effects.
        Must be called inside transaction.atomic(); returns True if this caller
        won the claim (the loser blocks on the lock, then sees it resolved)."""
        return type(self).objects.select_for_update().filter(
            pk=self.pk, status=APPEAL_STATUS_PENDING).exists()

    def approve(self, resolved_by=None, note=''):
        """Reverse the moderation action and mark the appeal approved: un-hide
        the post/comment, or lift the ban. A no-op if the appeal is no longer
        pending (resolution is irreversible)."""
        with transaction.atomic():
            if not self._claim_pending():
                return
            if self.post is not None and self.post.hidden:
                self.post.hidden = False
                self.post.hidden_reason = HIDDEN_REASON_NONE
                self.post.save(update_fields=['hidden', 'hidden_reason'])
            if self.comment is not None and self.comment.hidden:
                self.comment.hidden = False
                self.comment.hidden_reason = HIDDEN_REASON_NONE
                self.comment.save(update_fields=['hidden', 'hidden_reason'])
            if self.ban is not None and self.ban.is_in_effect():
                # Expire rather than delete so the ban audit trail is kept.
                self.ban.expires = timezone.now()
                self.ban.save(update_fields=['expires'])
            if self.post_id or self.comment_id:
                # A human has now ruled that this content belongs on the site, so
                # settle any report review of it (issue #467). Without this the
                # review would keep its stale pre-appeal status, and — worse —
                # content restored on appeal would be immune to nothing but
                # re-reporting: dismissed is the status that makes it immune.
                ModerationReview.objects.filter(
                    post=self.post, comment=self.comment,
                ).exclude(status=REVIEW_STATUS_DISMISSED).update(
                    status=REVIEW_STATUS_DISMISSED, resolved_time=timezone.now(),
                    resolved_by=resolved_by, updated=timezone.now(),
                    resolution_note='Reports dismissed: the appeal against this content was approved')
            self._mark_resolved(APPEAL_STATUS_APPROVED, resolved_by, note)
        # Outside the transaction: never hold the row lock during SMTP, and do
        # not email if the transaction rolled back.
        notify_user_of_appeal_resolution(self, "approved")

    def deny(self, resolved_by=None, note=''):
        """Mark the appeal denied. A denied post is removed (its image cleaned
        up from S3) since it stays hidden forever; the appeal keeps
        content_snapshot for the audit trail. Denied comments stay hidden and
        denied bans stay in effect. A no-op if the appeal is no longer pending."""
        image_url = None
        with transaction.atomic():
            if not self._claim_pending():
                return
            self._mark_resolved(APPEAL_STATUS_DENIED, resolved_by, note)
            if self.post is not None:
                image_url = self.post.image_url
                self.post.delete()  # SET_NULL clears self.post; content_snapshot remains
        # Outside the transaction: email and the S3 cleanup (network I/O) run
        # only after the denial has committed.
        notify_user_of_appeal_resolution(self, "denied")
        if image_url is not None:
            # Local import avoids importing the S3/boto3 module at model load.
            from .s3 import delete_image
            delete_image(image_url)

    def __str__(self):
        # target is None once a resolved target has been deleted (e.g. a denied
        # post), so fall back to a clear placeholder and always show the id.
        target = self.target if self.target is not None else "removed target"
        return f"{self.status} appeal {self.appeal_identifier} by {self.appellant} on {target}"


class ModerationReviewManager(models.Manager):
    def open(self):
        """Reviews still moving through the pipeline (nothing decided yet)."""
        return self.exclude(status__in=TERMINAL_REVIEW_STATUSES)

    def escalated(self):
        """Reviews waiting on a human moderator — the admin work queue."""
        return self.filter(status=REVIEW_STATUS_ESCALATED)


# What user reports on one post or comment add up to (issue #467).
#
# Reports do not hide content. Crossing a report count used to hide a post or
# comment outright, which let any coordinated group take down anything and let a
# single user be spammed into invisibility. Instead the first report opens one
# of these rows and the *content* is re-examined: an automated re-review runs
# the classifier cascade over the content alone (never over the report count or
# the reporters' words, so reporters cannot influence the verdict), and content
# it clears escalates to a human moderator once more reports arrive. Only those
# two decisions — a classifier rejection or a moderator — ever hide anything.
#
# There is exactly one row per post/comment, reused for that content's whole
# review lifetime, so the row *is* the current state: see the REVIEW_STATUS_*
# constants. A terminal status (hidden/dismissed) is never reopened by further
# reports, which is what makes piling on pointless.
#
# An account (issue #602) is reviewed the same way, as its username, bio and
# approved profile photo together. Unlike a post, a profile keeps changing, so a
# decision about it only holds until its owner changes the bio or photo — see
# moderation.profile_content_changed.
class ModerationReview(models.Model):
    REVIEW_STATUS_CHOICES = [
        (REVIEW_STATUS_PENDING, 'Pending automated review'),
        (REVIEW_STATUS_CLEARED, 'Cleared by automated review'),
        (REVIEW_STATUS_ESCALATED, 'Escalated to a moderator'),
        (REVIEW_STATUS_HIDDEN, 'Content hidden'),
        (REVIEW_STATUS_DISMISSED, 'Reports dismissed'),
    ]

    review_identifier = models.UUIDField(default=uuid.uuid4, primary_key=True, unique=True, editable=False)

    # Exactly one target is set. CASCADE (not SET_NULL as on Appeal): a review is
    # only ever about live content, so when the post or comment goes away there
    # is nothing left to review and the row goes with it.
    post = models.ForeignKey(Post, related_name='reviews', null=True, blank=True, on_delete=models.CASCADE)
    comment = models.ForeignKey(Comment, related_name='reviews', null=True, blank=True, on_delete=models.CASCADE)
    account = models.ForeignKey(settings.AUTH_USER_MODEL, related_name='account_reviews', null=True, blank=True,
                                on_delete=models.CASCADE)

    status = models.TextField(choices=REVIEW_STATUS_CHOICES, default=REVIEW_STATUS_PENDING)

    # Live report count as of the last automated re-review, so "reports since we
    # last looked at this" — the escalation trigger — is a subtraction rather
    # than a second timestamped query. Reports that arrived before a verdict
    # cannot push the same content over the escalation bar twice.
    reports_at_last_review = models.IntegerField(default=0)
    # When that count was taken. Escalation counts the standing reports filed
    # AFTER this moment rather than subtracting the old count: subtraction let
    # reports that were later withdrawn keep suppressing new ones (ten counted
    # reports retracted, then three fresh ones, still read as zero). Null on
    # rows from before the field, which fall back to the subtraction. Set under
    # the content row lock that report inserts also take, so a report lands
    # either before the count (and is in it) or after this timestamp.
    escalation_counted_since = models.DateTimeField(null=True, blank=True, default=None)
    # Worker runs, so a re-review that keeps failing on an unreachable provider
    # escalates to a human instead of retrying forever (and never hides).
    review_attempts = models.IntegerField(default=0)

    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)
    reviewed_time = models.DateTimeField(null=True, blank=True, default=None)

    resolved_time = models.DateTimeField(null=True, blank=True, default=None)
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, related_name='moderation_reviews_resolved',
                                    null=True, blank=True, on_delete=models.SET_NULL)
    resolution_note = models.TextField(null=True, blank=True)

    objects = ModerationReviewManager()

    class Meta:
        app_label = 'user_system'
        ordering = ['-created']
        constraints = [
            # Exactly one target. Unlike Appeal this can be required outright:
            # the FKs cascade rather than nulling out, so a row never survives
            # losing its target.
            models.CheckConstraint(
                name='moderation_review_has_exactly_one_target',
                condition=(
                    (Q(post__isnull=False) & Q(comment__isnull=True) & Q(account__isnull=True))
                    | (Q(post__isnull=True) & Q(comment__isnull=False) & Q(account__isnull=True))
                    | (Q(post__isnull=True) & Q(comment__isnull=True) & Q(account__isnull=False))
                ),
            ),
            # One review per post/comment, enforced at the DB level so two
            # concurrent first reports cannot both create one.
            models.UniqueConstraint(
                fields=['post'], condition=Q(post__isnull=False),
                name='unique_review_per_post',
            ),
            models.UniqueConstraint(
                fields=['comment'], condition=Q(comment__isnull=False),
                name='unique_review_per_comment',
            ),
            models.UniqueConstraint(
                fields=['account'], condition=Q(account__isnull=False),
                name='unique_review_per_account',
            ),
        ]

    @property
    def target(self):
        """The post, comment or account this review is about."""
        return self.post or self.comment or self.account

    @property
    def target_kind(self):
        if self.post_id:
            return APPEAL_TARGET_POST
        if self.comment_id:
            return APPEAL_TARGET_COMMENT
        return REVIEW_TARGET_ACCOUNT

    @property
    def target_author(self):
        """Whose content this is: the post or comment author, or the account itself."""
        if self.account_id:
            return self.account
        return self.target.author

    @property
    def is_terminal(self):
        """Whether a decision has been made, so further reports change nothing."""
        return self.status in TERMINAL_REVIEW_STATUSES

    def reports(self):
        """The reports standing against this content, newest first. Withdrawn
        ones are excluded: they still count against their author's daily budget,
        but they are not something a moderator should be shown or a review
        should escalate on."""
        if self.post_id:
            return self.post.postreport_set.active().order_by('-creation_time')
        if self.comment_id:
            return self.comment.commentreport_set.active().order_by('-creation_time')
        return self.account.account_reports.active().order_by('-creation_time')

    def report_count(self):
        return self.reports().count()

    def reports_since_last_review(self):
        """Standing reports filed since the escalation count last restarted (an
        automated clear, a de-escalation, or a profile change) — what the
        escalation bar is measured against."""
        if self.escalation_counted_since is not None:
            return self.reports().filter(creation_time__gt=self.escalation_counted_since).count()
        return max(self.report_count() - self.reports_at_last_review, 0)

    def restart_escalation_count(self):
        """Start counting reports toward escalation afresh from now: reports
        already standing have been accounted for. Call with the content row
        locked, so the count and the timestamp see the same set of reports.
        Returns the fields to save."""
        self.reports_at_last_review = self.report_count()
        self.escalation_counted_since = timezone.now()
        return ['reports_at_last_review', 'escalation_counted_since']

    def resolve(self, status, resolved_by=None, note=''):
        """Record a human decision on this review (see moderation.hide_reviewed_content
        / dismiss_reports, which also act on the content itself)."""
        self.status = status
        self.resolved_time = timezone.now()
        self.resolved_by = resolved_by
        if note:
            self.resolution_note = note
        self.save(update_fields=['status', 'resolved_time', 'resolved_by', 'resolution_note', 'updated'])

    def __str__(self):
        return f"{self.status} review of {self.target_kind} {self.target}"