import hashlib
import ipaddress
import json
import logging
import re
import secrets
import string
import unicodedata
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, date, timedelta
from urllib.parse import quote

from functools import wraps

import pyotp
from django.conf import settings
from django.contrib.auth import SESSION_KEY, login, logout, get_user_model, user_logged_in
from django.contrib.auth.hashers import check_password, make_password
from django.core.mail import send_mail
from django.db import connection, transaction, IntegrityError
from django.db.models import Count, Max, OuterRef, Q, Subquery
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST, require_GET, require_http_methods
from django_ratelimit.decorators import ratelimit
from django_ratelimit.exceptions import Ratelimited

from . import link_preview, moderation, notifications, passkeys, sessions, tasks
from .classifiers import image_classifier, text_classifier, interest_classifier, model_chain
from .classifiers.classifier_constants import REASON_PHRASES, GENERIC_REASON_CODE
from .classifiers.classifier_utils import get_available_apis
from .classifiers.prefilter import prefilter_text
from .constants import Patterns, Params, POST_BATCH_SIZE, \
    MAX_CAPTION_LENGTH, MAX_COMMENT_LENGTH, MAX_BIO_LENGTH, MAX_MOOD_LENGTH, MOOD_PRESETS, \
    MAX_UNCOMPRESSED_IMAGE_BYTES, \
    IMAGE_REPLACEMENT_PENDING, IMAGE_REPLACEMENT_DIFFERENT, IMAGE_REPLACEMENT_REJECTED, \
    COMMENT_BATCH_SIZE, Fields, COMMENT_THREAD_BATCH_SIZE, LIKE_BATCH_SIZE, FOLLOW_REQUEST_BATCH_SIZE, \
    VERIFY_RESET_MAX_ATTEMPTS, VERIFY_RESET_LOCKOUT_MINUTES, \
    ACCOUNT_BANNED, EMAIL_NOT_VERIFIED, EMAIL_VERIFICATION_TOKEN_HOURS, BAN_TYPE_OUTRIGHT, \
    HIDDEN_REASON_NONE, HIDDEN_REASON_CLASSIFIER, HIDDEN_REASON_CLASSIFIER_FINAL, \
    HIDDEN_REASON_PENDING_CLASSIFICATION, NON_APPEALABLE_HIDDEN_REASONS, \
    REVIEW_STATUS_PENDING, REVIEW_STATUS_ESCALATED, TERMINAL_REVIEW_STATUSES, \
    POST_STATUS_PENDING, POST_STATUS_REJECTED, POST_STATUS_REJECTED_FINAL, \
    TOP_POST_PERIOD_DAYS, TOP_POST_DEFAULT_PERIOD, TOP_POSTS_LIMIT, \
    TOP_PROFILES_BATCH_SIZE, TOP_PROFILES_LIMIT, \
    APPEAL_TARGET_POST, APPEAL_TARGET_COMMENT, APPEAL_TARGET_BAN, \
    MAX_APPEAL_REASON_LENGTH, \
    TWO_FACTOR_CHALLENGE_MINUTES, TWO_FACTOR_MAX_ATTEMPTS, NUM_RECOVERY_CODES, \
    LEN_RECOVERY_CODE_HEX, TOTP_ISSUER, INVALID_TWO_FACTOR_CHALLENGE, \
    FOLLOW_CATEGORIES, FOLLOW_CATEGORY_FOLLOWING, POST_AUDIENCES, POST_AUDIENCE_PUBLIC, \
    PROFILE_IMAGE_STATUS_NONE, PROFILE_IMAGE_STATUS_PENDING, \
    DEFAULT_STYLE_KEY, ALLOWED_CAPTION_FONTS, ALLOWED_BACKGROUND_COLORS, \
    ALLOWED_TEXT_SIZES, MAX_COMMENT_FORMAT_SPANS, \
    MINIMUM_AGE, ADULT_AGE, AGE_RESTRICTED, \
    INTEREST_CATEGORY_CHOICES, INTEREST_CATEGORY_SLUGS, \
    MAX_FREEFORM_INTERESTS, MAX_FREEFORM_INTEREST_LENGTH, REJECTED_TEXT_ECHO_LIMIT, \
    DEVICE_PLATFORMS, MAX_DEVICE_TOKEN_LENGTH, \
    PUSH_TYPE_TREE, PUSH_TYPES, \
    GOOGLE_SIGN_IN_UNAVAILABLE, INVALID_GOOGLE_TOKEN, GOOGLE_EMAIL_UNVERIFIED, \
    GOOGLE_EMAIL_AMBIGUOUS, POLICY_ACCEPTANCE_REQUIRED, \
    GENERATED_USERNAME_FALLBACK_PREFIX, MIN_GENERATED_USERNAME_LENGTH, \
    MAX_GENERATED_USERNAME_ATTEMPTS, \
    USERNAME_CHANGE_COOLDOWN_DAYS, USERNAME_HOLD_DAYS, USERNAME_TAKEN, USERNAME_CHANGE_TOO_SOON, \
    EMAIL_IN_USE, EMAIL_CHANGE_TOKEN_HOURS, REAUTHENTICATION_REQUIRED, \
    REMEMBER_ME_COOKIE_NAME, REMEMBER_ME_COOKIE_MAX_AGE_SECONDS, \
    MAX_PASSKEYS_PER_USER, MAX_PASSKEY_NAME_LENGTH, DEFAULT_PASSKEY_NAME, \
    INVALID_PASSKEY, PASSKEY_LIMIT_REACHED, INVALID_TWO_FACTOR_CODE, INVALID_SESSION_TOKEN
from .device_identity import get_device_key, get_device_type, is_superseded_by, parse_device_id
from .feed_algorithm import feed_algorithm
from .google_auth import GoogleTokenError, is_google_sign_in_configured, verify_google_id_token
from .input_validator import is_valid_pattern
from .models import LoginCookie, Session, Post, CommentThread, PositiveOnlySocialUser, Comment, CommentLike, \
    PostLike, SavedPost, UserBlock, UserBan, UserFollow, KnownDevice, Appeal, TwoFactorChallenge, RecoveryCode, \
    InterestCategory, UserFreeformInterest, DeviceToken, NotificationPreference, FollowRequest, AccountReport, \
    UsernameHold, PostImageReplacement, Passkey
from .utils import convert_to_bool, generate_login_cookie_token, \
    get_queryset_batch
from .cloudfront import sign_compressed_url, sign_original_url
from .s3 import delete_image, generate_presigned_upload, image_url_to_key, is_source_bucket_url, \
    strip_query_and_fragment
from .tags import set_post_tags
from .uncompressed_images import UncompressedImageError, has_free_slot, \
    is_valid_sha256, photo_can_be_replaced, store_compressed_upload, store_verified_upload, \
    uncompressed_images_used
from .visibility import audience_admits, can_view_post, in_same_age_band, privacy_admits, \
    searchable_users, searchable_users_q, \
    visible_comment_threads, visible_comments, visible_posts, PUBLIC_VIEWER


def _age_from_dob(dob):
    """Whole years old today for a date of birth."""
    today = date.today()
    return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))

image_classifier_class = image_classifier
text_classifier_class = text_classifier
interest_classifier_class = interest_classifier
feed_algorithm_class = feed_algorithm

logger = logging.getLogger(__name__)

# Bounded pool for the freeform-interest classifier calls (issues #446/#35), so
# a save carrying several new terms overlaps their provider round trips instead
# of paying their sum. Mirrors tasks._CLASSIFICATION_EXECUTOR; kept separate so
# request-path work and worker work never contend for the same slots.
_INTEREST_EXECUTOR = ThreadPoolExecutor(max_workers=8, thread_name_prefix="interests")


def log_and_return_json(view_name, data, **kwargs):
    status = kwargs.get('status', 200)
    if status >= 400:
        logger.warning(f"Endpoint {view_name} returned {status}: {data}")
    else:
        logger.info(f"Endpoint {view_name} succeeded.")
    return JsonResponse(data, **kwargs)


def _get_client_ip(group, request):
    """Rate limit key: real client IP from AWS ALB.

    AWS ALB appends the actual client IP to the *end* of any existing
    X-Forwarded-For header, so reading the last entry is tamper-resistant
    (a client can forge earlier entries but not the one the ALB adds).
    """
    x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR', '')
    if x_forwarded_for:
        candidate = x_forwarded_for.split(',')[-1].strip()
        try:
            ipaddress.ip_address(candidate)
            return candidate
        except ValueError:
            pass
    return request.META.get('REMOTE_ADDR', '')


def get_user_with_username_and_email(username, email):
    try:
        existing = get_user_model().objects.get(username=username, email=email)
        return existing
    except get_user_model().DoesNotExist:
        return None


def get_user_with_username_or_email(username_or_email):
    existing = get_user_with_username(username_or_email)
    if existing is None:
        existing = get_user_with_email(username_or_email)
        return existing
    else:
        return existing


def get_user_with_username(username):
    try:
        existing = get_user_model().objects.get(username=username)
        return existing
    except get_user_model().DoesNotExist:
        return None


def get_user_by_handle(username):
    """The account a `users/<username>/…` route names: the one holding that
    username now, or else the one that gave it up within the hold window
    (issue #594), so links and cached names from before a rename still work.

    Only for addressing someone else's profile. Sign-in, registration and
    password reset match the current username exactly (get_user_with_username):
    an old name is a pointer to the account, not a credential for it.
    """
    existing = get_user_with_username(username)
    if existing is not None:
        return existing
    hold = UsernameHold.objects.filter(username=username, expires__gt=timezone.now()) \
        .select_related('user').first()
    return hold.user if hold is not None else None


def is_username_held_for_someone_else(username, user=None):
    """Whether `username` is reserved for an account other than `user` because
    it gave the name up recently (issue #594). Pass no user to ask about anyone."""
    holds = UsernameHold.objects.filter(username=username, expires__gt=timezone.now())
    if user is not None:
        holds = holds.exclude(user=user)
    return holds.exists()


class _AccountClaimConflict(Exception):
    """A username or email turned out to be taken once the write was made."""


def _lock_email_address(email):
    """Serialize everything that hands out an email address — registration,
    a first Google sign-in, confirming an email change (issue #594) — on that
    address, case-insensitively. Nothing in the database makes emails unique,
    so without this two of those can each check that an address is free and
    both commit it. Postgres takes a transaction-scoped advisory lock; SQLite
    already serializes writers. Call inside transaction.atomic()."""
    if connection.vendor == 'postgresql':
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [email.lower()])


def _taken_name_is_held(username, user):
    """Whether a username `user` has just been written with is reserved for
    someone else (issue #594). Checked *after* the write, in the same
    transaction: a write that had to wait on the username's unique index for a
    rename to release the name only proceeds once that rename — and the hold it
    creates in the same transaction — has committed, so this read sees the hold.
    A check made only before the write would miss it."""
    return is_username_held_for_someone_else(username, user)


def get_user_with_email(email):
    try:
        existing = get_user_model().objects.get(email=email)
        return existing
    except get_user_model().DoesNotExist:
        return None


def get_user_with_id(user_id):
    try:
        existing = get_user_model().objects.get(id=user_id)
        return existing
    except get_user_model().DoesNotExist:
        return None


def get_user_with_series_identifier(series_identifier):
    try:
        existing_login_cookie = LoginCookie.objects.get(series_identifier=series_identifier)
        return existing_login_cookie.cookie_user
    except LoginCookie.DoesNotExist:
        return None


def get_user_with_session_management_token(token):
    try:
        existing_session = Session.objects.get(management_token=token)
        return existing_session.management_user
    except Session.DoesNotExist:
        return None


def has_active_outright_ban(user):
    return UserBan.objects.active().filter(user=user, ban_type=BAN_TYPE_OUTRIGHT).exists()


def get_post_with_identifier(identifier):
    try:
        existing_post = Post.objects.get(post_identifier=identifier)
        return existing_post
    except Post.DoesNotExist:
        return None


def get_comment_thread_with_identifier(identifier):
    try:
        existing_comment_thread = CommentThread.objects.get(comment_thread_identifier=identifier)
        return existing_comment_thread
    except CommentThread.DoesNotExist:
        return None


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

def _get_json_body(request):
    """Parses the request body as JSON, handles errors."""
    try:
        return json.loads(request.body)
    except json.JSONDecodeError:
        return None


# =============================================================================
# TEXT-FORMATTING VALIDATION (issue #318)
# =============================================================================

def _normalize_caption_style(data):
    """Read and validate the optional caption font + background color from a
    make_post payload. Returns (font, color, invalid_fields): the values are
    always usable (they fall back to DEFAULT_STYLE_KEY), and invalid_fields
    names any field whose provided value was not an allowed key so the caller
    can reject the request. Absent/None fields are treated as the default and
    are not errors, keeping the fields optional and back-compatible."""
    invalid_fields = []

    raw_font = data.get(Fields.caption_font)
    if raw_font in (None, ""):
        font = DEFAULT_STYLE_KEY
    elif isinstance(raw_font, str) and raw_font in ALLOWED_CAPTION_FONTS:
        font = raw_font
    else:
        font = DEFAULT_STYLE_KEY
        invalid_fields.append(Params.caption_font)

    raw_color = data.get(Fields.background_color)
    if raw_color in (None, ""):
        color = DEFAULT_STYLE_KEY
    elif isinstance(raw_color, str) and raw_color in ALLOWED_BACKGROUND_COLORS:
        color = raw_color
    else:
        color = DEFAULT_STYLE_KEY
        invalid_fields.append(Params.background_color)

    return font, color, invalid_fields


def _normalize_audience(data):
    """Read the optional audience from a make_post / comment payload (issue
    #392/#445). Returns (audience, is_valid): absent/null/"" keeps the historical
    public default (so older clients that never send it are unaffected), a known
    tier is used as-is, and anything else falls back to public but flags the
    field so the caller can reject the request."""
    raw_audience = data.get(Fields.audience)
    if raw_audience in (None, ""):
        return POST_AUDIENCE_PUBLIC, True
    if raw_audience in POST_AUDIENCES:
        return raw_audience, True
    return POST_AUDIENCE_PUBLIC, False


def _required_audience(request):
    """The audience a set_*_audience call asks for (issue #650), or None when it
    is missing or unknown. Unlike _normalize_audience there is no default: a
    malformed call must never widen existing content to public."""
    data = _get_json_body(request)
    audience = data.get(Fields.audience) if isinstance(data, dict) else None
    return audience if isinstance(audience, str) and audience in POST_AUDIENCES else None


def _utf16_length(text):
    """Length of `text` in UTF-16 code units. Comment formatting offsets are
    expressed in UTF-16 units so JS/Kotlin/Swift clients (all UTF-16 or with a
    native .utf16 view) can index the string identically; Python strings are
    code-point based, so we measure the UTF-16 length explicitly for bounds
    checks. `surrogatepass` is used so a payload containing a lone surrogate
    (which the JSON decoder can produce, e.g. "\\ud800") is measured rather than
    raising UnicodeEncodeError and turning a malformed request into a 500."""
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def validate_comment_formatting(raw, body):
    """Validate an inline comment-formatting payload against `body`.

    Returns (formatting, error): on success `formatting` is the normalized list
    of spans to store (or None when absent/empty) and `error` is None; on
    failure `formatting` is None and `error` is a short message.

    Rules (see issue #318): the payload is optional (None/absent/[] -> no
    formatting). Otherwise it must be a list of at most MAX_COMMENT_FORMAT_SPANS
    spans, each a dict with integer start/end satisfying
    0 <= start < end <= utf16_len(body), an optional size in ALLOWED_TEXT_SIZES,
    optional boolean bold/italic, and at least one active style (so empty spans
    can't accumulate). Spans must be sorted by start and non-overlapping, which
    makes client rendering a deterministic slice of the plain text."""
    if raw in (None, []):
        return None, None
    if not isinstance(raw, list):
        return None, "formatting must be a list"
    if len(raw) > MAX_COMMENT_FORMAT_SPANS:
        return None, "too many formatting spans"

    max_offset = _utf16_length(body)
    normalized = []
    prev_end = 0
    for span in raw:
        if not isinstance(span, dict):
            return None, "each formatting span must be an object"
        start = span.get("start")
        end = span.get("end")
        # bool is a subclass of int; reject it explicitly so True/False can't be
        # smuggled in as offsets.
        if (not isinstance(start, int) or isinstance(start, bool)
                or not isinstance(end, int) or isinstance(end, bool)):
            return None, "span start/end must be integers"
        if not (0 <= start < end <= max_offset):
            return None, "span out of bounds"
        if start < prev_end:
            return None, "spans must be sorted and non-overlapping"

        bold = span.get("bold", False)
        italic = span.get("italic", False)
        if not isinstance(bold, bool) or not isinstance(italic, bool):
            return None, "span bold/italic must be booleans"

        size = span.get("size", "normal")
        if size is None:
            size = "normal"
        if size not in ALLOWED_TEXT_SIZES:
            return None, "invalid span size"

        if not bold and not italic and size == "normal":
            return None, "span has no formatting"

        normalized.append({
            "start": start, "end": end,
            "bold": bold, "italic": italic, "size": size,
        })
        prev_end = end

    return normalized, None


def _caption_style_fields(post):
    """The caption font + background color fields for a serialized post (#318).
    Falls back to the default key so legacy rows with NULL values still render
    consistently."""
    return {
        Fields.caption_font: post.caption_font or DEFAULT_STYLE_KEY,
        Fields.background_color: post.background_color or DEFAULT_STYLE_KEY,
    }


def api_login_required(view_func):
    """
    Custom decorator to handle API token authentication.
    Reads 'Authorization: Bearer <token>' header, validates token,
    and attaches the user and token to the request object.
    """

    @wraps(view_func)
    def _wrapped_view(request, *args, **kwargs):
        auth_header = request.headers.get('Authorization')

        if not auth_header or not auth_header.startswith('Bearer '):
            return JsonResponse({'error': 'Authorization header missing or malformed'}, status=401)

        token = auth_header.split(' ')[1]

        if not is_valid_pattern(token, Patterns.alphanumeric):
            return JsonResponse({'error': 'Invalid token format'}, status=401)

        session = Session.objects.filter(management_token=token).select_related('management_user').first()

        if session is None:
            return JsonResponse({'error': INVALID_SESSION_TOKEN}, status=401)
        user = session.management_user

        if has_active_outright_ban(user):
            logger.warning(f"Request rejected: Account banned for user_id: {user.id}")
            return JsonResponse({'error': ACCOUNT_BANNED}, status=403)

        # Registration issues a session before the email is verified, so the
        # verification gate must sit here too, not just on the login views.
        if not user.email_verified:
            logger.warning(f"Request rejected: Email not verified for user_id: {user.id}")
            return JsonResponse({'error': EMAIL_NOT_VERIFIED}, status=403)

        # Attach user and token to the request for the view to use
        request.user = user
        request.token = token
        try:
            if not sessions.record_activity(session, _get_client_ip(None, request), request):
                return JsonResponse({'error': INVALID_SESSION_TOKEN}, status=401)
            return view_func(request, *args, **kwargs)
        except Ratelimited:
            raise
        except Exception as e:
            logger.exception("Unhandled exception in view %s", view_func.__name__)
            return JsonResponse({'error': 'Internal server error'}, status=500)

    return _wrapped_view


def _remember_device(user, ip, user_agent, device_id):
    """Record this device for `user` unless it is known. Returns whether it was new.

    An app's install ID settles whether it is known. A login without one (a
    browser, or an older app version) is compared by User-Agent, and only with
    devices that had none either: otherwise leaving the ID out would be enough
    to pass for a phone we know.

    Call inside a transaction holding the user's row lock: devices that differ
    only in version numbers are the same one, which no database constraint can
    say, so nothing else stops two logins at once from both finding it new.
    """
    known_devices = KnownDevice.objects.filter(user=user, ip=ip)
    unidentified = known_devices.filter(device_id='')
    device_key = get_device_key(user_agent)
    same_key, superseded = [], []
    for pk, known in unidentified.order_by('pk').values_list('pk', 'user_agent'):
        if get_device_key(known) == device_key:
            same_key.append(pk)
        elif is_superseded_by(known, user_agent):
            superseded.append(pk)

    if device_id:
        is_known = known_devices.filter(device_id=device_id).exists()
    else:
        is_known = bool(same_key)
    if is_known:
        if user_agent:
            # Left behind, a blank row would let some other device take it over.
            unidentified.filter(user_agent='').delete()
        return False

    # Let this login take over what was recorded before we could tell devices
    # apart, rather than treating it as new. All of it: each row left behind
    # would let one more device in without an alert.
    takeover = same_key + superseded
    if takeover:
        known_devices.filter(pk__in=takeover[1:]).delete()
        known_devices.filter(pk=takeover[0]).update(user_agent=user_agent, device_id=device_id)
        return False
    KnownDevice.objects.create(user=user, ip=ip, user_agent=user_agent, device_id=device_id)
    return True


def _record_device_and_maybe_notify(user, ip, request=None, notify=True):
    """Record that a user has logged in from this IP and device.

    Registration passes notify=False so the first device is saved without
    sending a new-login alert. Later logins from a device `_remember_device`
    finds new trigger the email.
    """
    if not ip:
        return

    user_agent = ''
    device_id = ''
    if request is not None:
        user_agent = sessions.get_user_agent(request)
        data = _get_json_body(request)
        if isinstance(data, dict):
            device_id = parse_device_id(data.get(Fields.device_id))

    with transaction.atomic():
        if get_user_model().objects.select_for_update(no_key=True).filter(pk=user.pk).first() is None:
            return  # The account was deleted while this login was finishing.
        is_new = _remember_device(user, ip, user_agent, device_id)

    # Outside the transaction, so a slow mail server doesn't hold the lock.
    if not (is_new and notify):
        return

    device_type = get_device_type(user_agent)

    try:
        send_mail(
            "New login to your account",
            "We noticed a login to your account from a new device.\n\n"
            f"Device type: {device_type}\n"
            f"IP address: {ip}\n\n"
            "If this was you, you can ignore this email. "
            "If you don't recognize this activity, please reset your "
            "password right away.",
            settings.EMAIL_HOST_USER,
            [user.email],
        )
    except Exception:
        logger.exception(
            "Failed to send new-device login email for user_id %s",
            user.id,
        )


def _assign_membership_number(user):
    """Give ``user`` the next sequential "I'm #n on the app!" number (issue #198).

    The number is one past the current maximum. membership_number is unique, so
    two registrations racing for the same value make one of the saves raise
    IntegrityError; that save's transaction is rolled back and retried against
    the now-higher maximum. Assignment must never block registration, so after a
    few failed attempts we give up and leave the number null — registration still
    succeeds (the account is created just as it would be otherwise). A null number
    is not self-healing (the 0022 data migration runs only once): the
    ``backfill_membership_numbers`` management command assigns one afterward.

    Idempotent and safe against a concurrent assignment (the 0022 backfill or the
    repair command): the write is a conditional UPDATE guarded on the row still
    being NULL in the database, so a number set by someone else after this
    function started is returned unchanged rather than overwritten. The number is
    assigned once and never overwritten.
    """
    if user.membership_number is not None:
        return user.membership_number
    UserModel = get_user_model()
    for _ in range(10):
        current_max = UserModel.objects.aggregate(m=Max('membership_number'))['m'] or 0
        candidate = current_max + 1
        try:
            with transaction.atomic():
                # WHERE id = ? AND membership_number IS NULL: if a concurrent
                # backfill numbered this row first, 0 rows match and we never
                # clobber the assigned value.
                updated = UserModel.objects.filter(
                    pk=user.pk, membership_number__isnull=True
                ).update(membership_number=candidate)
        except IntegrityError:
            # ``candidate`` collided with another registration's number — retry
            # against the now-higher maximum.
            continue
        if updated:
            user.membership_number = candidate
            return candidate
        # Someone else assigned a number to this row; adopt theirs, don't fight.
        user.refresh_from_db(fields=['membership_number'])
        return user.membership_number
    logger.warning("Could not assign a membership number for user_id %s", user.id)
    return None


def _issue_email_verification_token(user):
    """Generate and store a fresh email-verification token for ``user``.

    Only the SHA-256 hash is persisted; the raw token is returned so it can be
    embedded in the link emailed to the user (same scheme as password reset).

    Issuing a token means the address is not yet verified, so this is also the
    single place that flips ``email_verified`` to False. The model default is
    True (grandfathered-safe), so being explicit here is what actually gates the
    account created during registration.
    """
    token = secrets.token_urlsafe(32)
    user.email_verified = False
    user.email_verification_token = hashlib.sha256(token.encode()).hexdigest()
    user.email_verification_token_expires = timezone.now() + timedelta(
        hours=EMAIL_VERIFICATION_TOKEN_HOURS
    )
    user.save(update_fields=['email_verified', 'email_verification_token', 'email_verification_token_expires'])
    return token
def _email_verification_link(token):
    return f"{settings.FRONTEND_BASE_URL}/verify-email?token={token}"


_TOTP_PERIOD_SECONDS = 30


def _verify_totp_code(user, code):
    """Check a submitted TOTP code, allowing one 30-second step of clock drift
    either way.

    On success the matched time step is recorded, and any step at or before
    the last accepted one is refused, so a code observed in transit cannot be
    replayed inside its validity window.
    """
    # An enrolled account should always have a secret, but a row left
    # inconsistent (totp_enabled with no secret) would otherwise blow up inside
    # pyotp and surface as a 500. Fail the check cleanly instead so callers
    # return their normal "invalid code" response.
    if not user.totp_secret:
        logger.warning(f"TOTP verification attempted with no stored secret for user_id: {user.id}")
        return False

    totp = pyotp.TOTP(user.totp_secret, interval=_TOTP_PERIOD_SECONDS)
    now = timezone.now()
    for offset in (-1, 0, 1):
        step_time = now + timedelta(seconds=_TOTP_PERIOD_SECONDS * offset)
        candidate_step = int(step_time.timestamp()) // _TOTP_PERIOD_SECONDS
        if user.totp_last_used_step is not None and candidate_step <= user.totp_last_used_step:
            continue
        if secrets.compare_digest(totp.at(step_time), code):
            user.totp_last_used_step = candidate_step
            user.save(update_fields=['totp_last_used_step'])
            return True
    return False


def _normalize_recovery_code(value):
    """Fold a submitted recovery code to the form the server issued.

    Codes are generated as lowercase hex, but they are read off a screen or a
    printout and typed by hand, so an uppercase A-F or a stray space picked up
    from a copy-paste is the user's mistake to absorb rather than a failed
    login. Only strings are touched; anything else falls through unchanged so
    the field validation still rejects it.
    """
    return value.strip().lower() if isinstance(value, str) else value


def _consume_recovery_code(user, code):
    """Mark the matching unused recovery code as spent. Returns whether one matched.

    Codes are stored with Django's password hasher (per-code salt, deliberately
    slow), so a database leak cannot be brute-forced offline the way a fast
    unsalted digest could. That salt means there is no single hash to look up
    by, so each unused code is checked in turn — there are only a handful. The
    rows are locked FOR UPDATE so two concurrent attempts cannot both spend the
    same code; callers therefore run this inside a transaction.
    """
    for recovery in user.recovery_codes.select_for_update().filter(used_at__isnull=True):
        if check_password(code, recovery.code_hash):
            recovery.used_at = timezone.now()
            recovery.save(update_fields=['used_at'])
            return True
    return False


def _issue_recovery_codes(user):
    """Replace the user's recovery codes with a fresh batch, returning the raw codes.

    Stored with Django's password hasher (salted + slow) rather than a bare
    SHA-256, so the persisted rows resist offline brute-force if the DB leaks.
    """
    user.recovery_codes.all().delete()
    raw_codes = [secrets.token_hex(LEN_RECOVERY_CODE_HEX // 2) for _ in range(NUM_RECOVERY_CODES)]
    RecoveryCode.objects.bulk_create([
        RecoveryCode(user=user, code_hash=make_password(code))
        for code in raw_codes
    ])
    return raw_codes


def _issue_two_factor_challenge_if_enrolled(user, remember_me):
    """Return a raw challenge token if `user` needs a second factor, else None.

    Decides between "issue a challenge" and "mint a session" from a locked row
    rather than from an unlocked read, which either 2FA endpoint can invalidate
    underneath us: disable_totp would strand this login on a second step the
    account can no longer satisfy, and confirm_totp would let it skip a second
    factor the account now requires. Taking the lock unconditionally costs one
    extra query on the login path and only ever serializes concurrent logins for
    the same user.

    Shared by every path that authenticates a user without a code in hand
    (password login and Google sign-in), so enrolling in 2FA covers both.
    """
    raw_challenge = None
    with transaction.atomic():
        locked = get_user_model().objects.select_for_update().get(pk=user.pk)
        if locked.totp_enabled:
            # The account requires a second factor: hand back a short-lived
            # challenge instead of a session, which login_user_2fa exchanges
            # for the real one. Delete every existing challenge for the user
            # first, so only one is ever valid at a time — otherwise the
            # per-challenge attempt limit could be multiplied by requesting
            # several challenges at once. The delete-then-create runs under
            # this same lock so two concurrent logins can't interleave and
            # leave more than one live challenge.
            raw_challenge = secrets.token_hex(32)
            locked.two_factor_challenges.all().delete()
            locked.two_factor_challenges.create(
                token_hash=hashlib.sha256(raw_challenge.encode()).hexdigest(),
                expires=timezone.now() + timedelta(minutes=TWO_FACTOR_CHALLENGE_MINUTES),
                remember_me=remember_me,
            )
    return raw_challenge


def _two_factor_challenge_response(view_name, raw_challenge):
    """The 200 a login answers with when the account still owes a second factor."""
    response = log_and_return_json(view_name, {
        Fields.two_factor_required: True,
        Fields.challenge_token: raw_challenge,
    })
    response['Cache-Control'] = 'no-store'
    return response


def _read_remember_me(data, invalid_fields):
    """Read the optional `remember_me` flag from a request body.

    **No value means "don't remember me".** Every client already treats the field
    as optional — the website's own LoginRequest/RegisterRequest types mark it
    so, and the API tests call login without it — and a caller that never wants a
    remembered device should not have to say so.

    "No value" covers both an absent key and an explicit JSON `null`, which
    `data.get` cannot tell apart and which this API deliberately does not
    distinguish anywhere: `date_of_birth`, `interest_categories` and
    `interest_freeform` are all read the same way. Rejecting a `null` here alone
    would be inconsistent, and would break any client that serializes an unset
    optional as null rather than dropping the key — which is exactly the class of
    failure this helper exists to stop.

    **A value that is present and not null but unparseable is a validation
    error**: that is a caller sending something it believes means yes or no, and
    quietly reading it as "no" would hide the mistake rather than report it.

    Shared by register, login_user and login_user_google so they cannot drift
    apart on what a missing or malformed flag means.
    """
    return _read_optional_bool(data, Fields.remember_me, Params.remember_me, invalid_fields)


def _read_accepted_policies(data, invalid_fields):
    """Read the optional `accepted_policies` flag: whether the user has agreed
    to the privacy policy and terms of service. Same rules as remember_me —
    absent or null means no, an unparseable value is a validation error — since
    a consent flag is the last place to guess what a malformed value meant."""
    return _read_optional_bool(data, Fields.accepted_policies, Params.accepted_policies, invalid_fields)


def _read_optional_bool(data, field, param, invalid_fields):
    """Shared reader behind _read_remember_me and _read_accepted_policies."""
    raw = data.get(field)
    if raw is None:
        return False
    try:
        return convert_to_bool(raw)
    except TypeError:
        invalid_fields.append(param)
        return False


def _read_policy_version(data, invalid_fields):
    """Read the optional `policy_version`: the version of the privacy policy and
    terms the client actually displayed. Absent or null means the client didn't
    say; anything else must be a YYYY-MM-DD date like POLICY_VERSION."""
    raw = data.get(Fields.policy_version)
    if raw is None:
        return None
    if not isinstance(raw, str) or not is_valid_pattern(raw, Patterns.policy_version):
        invalid_fields.append(Params.policy_version)
        return None
    # The pattern only checks the shape; 2026-02-30 or 0000-11-22 are not dates.
    try:
        datetime.strptime(raw, '%Y-%m-%d')
    except ValueError:
        invalid_fields.append(Params.policy_version)
        return None
    return raw


def _record_policy_acceptance(user, policy_version):
    """Stamp when, and to which version of, the privacy policy and terms the
    user agreed. Called at account creation, when the request carried
    `accepted_policies: true`, and by accept_policies when a signed-in member
    accepts the re-accept prompt (issue #620). Does not save.

    The version is the one the client says it showed, not POLICY_VERSION: each
    client bundles its own copy of the texts, so an app build from before a
    policy change shows — and gets agreement to — the older version. Recording
    the server's current version would claim consent to text the user never
    saw. Null when the client didn't say.
    """
    user.policies_accepted_time = timezone.now()
    user.policies_accepted_version = policy_version


# The website keeps its remember-me credentials in an HttpOnly cookie, so no
# script on the page can read them (issue #268). It asks for that per request
# with `remember_me_cookie: true`; the native apps don't, and keep getting the
# credentials in the JSON body to store in the keychain / encrypted preferences.

def _wants_remember_me_cookie(data):
    return isinstance(data, dict) and data.get(Fields.remember_me_cookie) is True


def _reject_untrusted_cookie_origin(view_name, request, data):
    """CSRF protection for requests that read or set the remember-me cookie:
    a 403 response unless they come from the website, else None.

    Browsers attach `Origin` to every cross-origin POST and page scripts cannot
    forge it. Django's own token check doesn't fit here: the website is on a
    different host from the API, so it cannot read the API's CSRF cookie. The
    cookie's SameSite=Strict is the second layer.
    """
    if not _wants_remember_me_cookie(data):
        return None
    if request.headers.get('Origin') in settings.CORS_ALLOWED_ORIGINS:
        return None
    logger.warning(f"{view_name} rejected: remember-me cookie requested from an untrusted origin")
    return log_and_return_json(view_name, {'error': "Origin not allowed"}, status=403)


def _read_remember_me_cookie(request):
    """The (series identifier, login cookie token) in the request's remember-me
    cookie, or (None, None) if it is missing or malformed."""
    series_identifier, _, token = request.COOKIES.get(REMEMBER_ME_COOKIE_NAME, '').partition('.')
    if not is_valid_pattern(series_identifier, Patterns.uuid4) or not is_valid_pattern(token, Patterns.alphanumeric):
        return None, None
    return series_identifier, token


def _set_remember_me_cookie(response, series_identifier, token):
    response.set_cookie(
        REMEMBER_ME_COOKIE_NAME, f"{series_identifier}.{token}",
        max_age=REMEMBER_ME_COOKIE_MAX_AGE_SECONDS,
        path='/', secure=True, httponly=True, samesite='Strict',
    )


def _clear_remember_me_cookie(response):
    # Not delete_cookie(): that leaves out HttpOnly, and browsers ignore a
    # __Host- cookie that isn't Secure with Path=/.
    response.set_cookie(
        REMEMBER_ME_COOKIE_NAME, '', max_age=0,
        path='/', secure=True, httponly=True, samesite='Strict',
    )


def _create_authenticated_session(view_name, request, user, ip, remember_me, extra_response_fields=None,
                                  use_cookie=False, notify_device=True):
    """Final step of a successful authentication: Django session login, the
    remember-me cookie (when requested), the API session token, and the
    new-device email. Shared by login_user, login_user_2fa and login_user_google
    so a login that went through the two-factor challenge — or through Google —
    ends in exactly the same state as a plain one.

    `extra_response_fields` is merged into the response body for callers that
    have something extra to report about the login itself (Google sign-in says
    whether it just created the account). It goes in first, so the session
    fields every client depends on are written over it and can never be
    displaced by a caller's key.

    `use_cookie` puts the remember-me credentials in the HttpOnly cookie and
    leaves them out of the body.

    `notify_device=False` is for a caller holding a row lock: sending an email
    must wait until it is released, so that caller does it afterwards.
    """
    if use_cookie:
        # The browser now keeps cookies from this response. The API never reads
        # Django's session, but /admin does, and it is on the same host: signing
        # in to the website must not replace (or open) an admin session.
        user_logged_in.send(sender=user.__class__, request=request, user=user)
        # This sign-in supersedes whatever this browser remembered before.
        # Matched on the series alone: a refresh still in flight may have
        # rotated the token.
        old_series_identifier, _ = _read_remember_me_cookie(request)
        if old_series_identifier is not None:
            LoginCookie.objects.filter(series_identifier=old_series_identifier).delete()
    else:
        login(request, user)  # Logs into Django's session auth

    new_session, new_login_cookie = sessions.start_login(user, ip, request, remember_me)

    # Alert the user by email if this login is from a device we have not seen
    # for them before. `request` is required: device identity includes the
    # User-Agent, so omitting it would record a blank one and skew the check.
    if notify_device:
        _record_device_and_maybe_notify(user, ip, request=request)

    response_data = {}
    if extra_response_fields:
        response_data.update(extra_response_fields)
    response_data.update({
        Fields.session_management_token: new_session.management_token,
        Fields.username: user.username,
        Fields.user_id: user.id,
    })
    if new_login_cookie and not use_cookie:
        response_data[Fields.series_identifier] = new_login_cookie.series_identifier
        response_data[Fields.login_cookie_token] = new_login_cookie.token

    logger.info(f"Login successful for user_id: {user.id}")
    # The body carries the session token (and remember-me credentials), so keep
    # it out of any intermediary/proxy cache.
    response = log_and_return_json(view_name, response_data)
    if use_cookie:
        if new_login_cookie:
            _set_remember_me_cookie(response, new_login_cookie.series_identifier, new_login_cookie.token)
        elif REMEMBER_ME_COOKIE_NAME in request.COOKIES:
            _clear_remember_me_cookie(response)
    response['Cache-Control'] = 'no-store'
    return response


# =============================================================================
# AUTHENTICATION VIEWS
# =============================================================================

@ratelimit(key=_get_client_ip, rate='5/h', block=True)
@csrf_exempt
@require_POST
def register(request):
    logger.info("Endpoint register invoked by IP or User")
    data = _get_json_body(request)
    if data is None:
        logger.warning("Registration failed: Invalid JSON data")
        return log_and_return_json("register", {'error': "Invalid JSON data"}, status=400)

    username = data.get(Fields.username)
    email = data.get(Fields.email)
    password = data.get(Fields.password)
    ip = _get_client_ip(None, request)
    date_of_birth_str = data.get('date_of_birth')

    invalid_fields = []
    if not username or not is_valid_pattern(username, Patterns.username):
        invalid_fields.append(Params.username)
    if not email or not is_valid_pattern(email, Patterns.email):
        invalid_fields.append(Params.email)
    if not password or not is_valid_pattern(password, Patterns.password):
        invalid_fields.append(Params.password)

    is_adult = False
    too_young = False
    if date_of_birth_str:
        try:
            dob = datetime.strptime(date_of_birth_str, '%Y-%m-%d').date()
            if dob > date.today():
                # A future date of birth is impossible input, not an age-policy
                # matter — reject it as a validation error rather than as "too
                # young" (a negative age would otherwise read as under-minimum).
                logger.warning("Registration failed: date_of_birth is in the future")
                invalid_fields.append('date_of_birth')
            else:
                age = _age_from_dob(dob)
                if age < MINIMUM_AGE:
                    too_young = True
                elif age >= ADULT_AGE:
                    is_adult = True
        except ValueError:
            logger.warning("Registration failed: Invalid date_of_birth format")
            invalid_fields.append('date_of_birth')
    else:
        # date_of_birth is optional. An account registered without it is left
        # identity-unverified (see identity_is_verified below) rather than
        # rejected — the age gate only bites once an age is actually given.
        pass

    remember_me = _read_remember_me(data, invalid_fields)
    # Every client shows the privacy policy and terms before calling register
    # and sends this flag once they are agreed to. Recorded rather than required
    # here, so a client build from before the flag existed can still register.
    accepted_policies = _read_accepted_policies(data, invalid_fields)
    policy_version = _read_policy_version(data, invalid_fields)

    if len(invalid_fields) > 0:
        logger.warning(f"Registration failed: Invalid fields {invalid_fields}")
        return log_and_return_json("register", {'error': f"Invalid fields {invalid_fields}"}, status=400)

    # No account is ever created for someone under the minimum age (issue #337).
    if too_young:
        logger.warning("Registration failed: applicant is under the minimum age")
        return log_and_return_json("register", {
            'error': f"You must be at least {MINIMUM_AGE} years old to use this service.",
            Fields.reason_code: AGE_RESTRICTED,
        }, status=403)

    # Check no user has this email or username.
    # A name another account gave up within the hold window is still theirs
    # (issue #594), and is refused exactly like one that is in use.
    if get_user_with_username(username) is not None or get_user_with_email(email) is not None \
            or is_username_held_for_someone_else(username):
        logger.warning("Registration failed: User already exists")
        return log_and_return_json("register", {'error': "User already exists"}, status=400)

    # Classify text fields for positivity
    username_result = text_classifier_class.is_text_positive(username)
    if not username_result:
        logger.warning(f"Registration failed: Username not positive")
        return log_and_return_json("register", {
            'error': f"Username is not positive because it {username_result.public_reason()}.",
            Fields.reason_code: username_result.public_reason_code(),
            # There is no account yet to appeal from; the user can simply retry
            # with a different username, so the rejection is never appealable.
            Fields.appealable: False,
        }, status=400)

    try:
        with transaction.atomic():
            # Re-checked under the address lock, so an email change confirmed
            # meanwhile can't leave two accounts on one address (issue #594).
            _lock_email_address(email)
            if get_user_with_email(email) is not None:
                raise _AccountClaimConflict()
            new_user = get_user_model().objects.create_user(username=username, email=email)
            new_user.set_password(password)
            new_user.identity_is_verified = True if date_of_birth_str else False
            new_user.is_adult = is_adult
            if accepted_policies:
                _record_policy_acceptance(new_user, policy_version)
            new_user.save()
            if _taken_name_is_held(username, new_user):
                raise _AccountClaimConflict()
            # Before anyone can verify the address, which discards this session.
            # Made any later, it could outlive that as a device nobody is using.
            new_session, new_login_cookie = sessions.start_login(new_user, ip, request, remember_me)
    except (_AccountClaimConflict, IntegrityError):
        # The username's unique index, a hold created by a concurrent rename, or
        # an address taken meanwhile: the same answer as the check above.
        logger.warning("Registration failed: User already exists (taken concurrently)")
        return log_and_return_json("register", {'error': "User already exists"}, status=400)

    # Stamp their join number now, in creation order, so the client can greet
    # them with "You're member #n!" (issue #198).
    _assign_membership_number(new_user)

    # Positive interests picked during sign-up (issues #446/#35), applied here
    # rather than via a follow-up call because the account has no usable session
    # until email verification. Best-effort: interests are optional, so any
    # failure (including a classifier hiccup on a freeform term) must never sink
    # an otherwise-good registration.
    interest_categories = data.get(Fields.interest_categories)
    interest_freeform = data.get(Fields.interest_freeform)
    if interest_categories or interest_freeform:
        try:
            apply_user_interests(new_user, interest_categories or [], interest_freeform or [])
        except Exception:
            logger.exception("Failed to apply registration interests for user_id: %s", new_user.id)

    verification_token = _issue_email_verification_token(new_user)
    try:
        send_mail(
        "Welcome to Vibes",
        f"Hi {new_user.username},\n\nThank you for registering. "
        "Please verify your email address by clicking the link below:\n\n"
        f"{_email_verification_link(verification_token)}\n\n"
        f"The link expires in {EMAIL_VERIFICATION_TOKEN_HOURS} hours. "
        "You won't be able to log in until your email is verified.\n\n"
        "If you didn't create this account, ignore this email — without "
        "verification the account stays unusable.",
        settings.EMAIL_HOST_USER,
        [new_user.email],
        fail_silently=False,
        )
    except Exception:
        logger.exception("Failed to send welcome email for user: %s",new_user.id)

    # Record the registering device as known so the user's first real login
    # from it is not flagged as new, but don't email them about it.
    _record_device_and_maybe_notify(new_user, ip, request=request, notify=False)

    response_data = {
        Fields.session_management_token: new_session.management_token,
        Fields.user_id: new_user.id,
        Fields.membership_number: new_user.membership_number,
    }
    if remember_me and new_login_cookie:
        response_data[Fields.series_identifier] = new_login_cookie.series_identifier
        response_data[Fields.login_cookie_token] = new_login_cookie.token

    logger.info(f"Registration successful for user_id: {new_user.id}")
    # The body carries the session token (and remember-me credentials), so keep
    # it out of any intermediary/proxy cache.
    response = log_and_return_json("register", response_data, status=201)
    response['Cache-Control'] = 'no-store'
    return response


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='5/h', block=True)
@require_POST
def verify_identity(request):
    logger.info("Endpoint verify_identity invoked by IP or User")
    data = _get_json_body(request)
    if data is None:
        logger.warning(f"Identity verification failed: Invalid JSON data for user_id: {request.user.id}")
        return log_and_return_json("verify_identity", {'error': "Invalid JSON data"}, status=400)

    date_of_birth_str = data.get('date_of_birth')

    if not date_of_birth_str:
         logger.warning(f"Identity verification failed: Missing date_of_birth for user_id: {request.user.id}")
         return log_and_return_json("verify_identity", {'error': "Missing date_of_birth"}, status=400)

    try:
        dob = datetime.strptime(date_of_birth_str, '%Y-%m-%d').date()

        # A future date of birth is impossible input, not an age-policy matter —
        # reject it as a validation error rather than as "too young".
        if dob > date.today():
            logger.warning(f"Identity verification failed: date_of_birth in the future for user_id: {request.user.id}")
            return log_and_return_json("verify_identity", {'error': "Invalid date of birth"}, status=400)

        age = _age_from_dob(dob)

        # Under-minimum applicants are refused outright and left unverified
        # (issue #337): the account must not gain a verified identity that would
        # let it interact, and we do not record it as an adult.
        if age < MINIMUM_AGE:
            logger.warning(f"Identity verification refused: user_id {request.user.id} is under the minimum age")
            return log_and_return_json("verify_identity", {
                'error': f"You must be at least {MINIMUM_AGE} years old to use this service.",
                Fields.reason_code: AGE_RESTRICTED,
            }, status=403)

        request.user.identity_is_verified = True
        request.user.is_adult = age >= ADULT_AGE
        request.user.save(update_fields=['identity_is_verified', 'is_adult'])

        logger.info(f"Identity verification successful for user_id: {request.user.id}")
        return log_and_return_json("verify_identity", {'message': 'Identity verified'})
    except ValueError:
        logger.warning(f"Identity verification failed: Invalid date format for user_id: {request.user.id}")
        return log_and_return_json("verify_identity", {'error': "Invalid date format, expected YYYY-MM-DD"}, status=400)


@ratelimit(key=_get_client_ip, rate='10/m', block=True)
@csrf_exempt
@require_POST
def login_user(request):
    logger.info("Endpoint login_user invoked by IP or User")
    data = _get_json_body(request)
    if data is None:
        logger.warning("Login failed: Invalid JSON data")
        return log_and_return_json("login_user", {'error': "Invalid JSON data"}, status=400)
    origin_error = _reject_untrusted_cookie_origin("login_user", request, data)
    if origin_error is not None:
        return origin_error

    username_or_email = data.get(Fields.username_or_email)
    password = data.get(Fields.password)
    ip = _get_client_ip(None, request)

    invalid_fields = []
    if not username_or_email or (
            not is_valid_pattern(username_or_email, Patterns.username) and not is_valid_pattern(username_or_email,
                                                                                                    Patterns.email)):
        invalid_fields.append(Params.username_or_email)
    if not password or not is_valid_pattern(password, Patterns.login_password):
        invalid_fields.append(Params.password)

    remember_me = _read_remember_me(data, invalid_fields)
    if len(invalid_fields) > 0:
        return log_and_return_json("login_user", {'error': f"Invalid fields {invalid_fields}"}, status=400)

    existing = get_user_with_username_or_email(username_or_email)
    if existing is not None:
        if not check_password(password, existing.password):
            logger.warning(f"Login failed: Password was not correct for user_id: {existing.id}")
            return log_and_return_json("login_user", {'error': "Invalid username or password"}, status=400)

        if has_active_outright_ban(existing):
            logger.warning(f"Login failed: Account banned for user_id: {existing.id}")
            return log_and_return_json("login_user", {'error': ACCOUNT_BANNED}, status=403)

        if not existing.email_verified:
            logger.warning(f"Login failed: Email not verified for user_id: {existing.id}")
            return log_and_return_json("login_user", {'error': EMAIL_NOT_VERIFIED}, status=403)

        # The password checked out; the account may still owe a second factor.
        raw_challenge = _issue_two_factor_challenge_if_enrolled(existing, remember_me)
        if raw_challenge is not None:
            logger.info(f"Login requires two-factor code for user_id: {existing.id}")
            return _two_factor_challenge_response("login_user", raw_challenge)

        # The lock is deliberately released before the session is minted:
        # _create_authenticated_session can send a new-device email, and holding
        # a row lock across an SMTP round-trip would serialize every login for
        # that user behind the mail server. The sliver of time this leaves is not
        # worth that cost — enabling two-factor authentication does not revoke
        # existing sessions, so a password holder who logged in a moment earlier
        # keeps their session either way.
        return _create_authenticated_session("login_user", request, existing, ip, remember_me,
                                             use_cookie=_wants_remember_me_cookie(data))
    else:
        logger.warning("Login failed: No user exists with that information")
        return log_and_return_json("login_user", {'error': "Invalid username or password"}, status=400)


def _google_username_base(email):
    """The stem of the username generated for a new Google account.

    A Google account brings no username, so one is derived from the email local
    part — familiar to its owner and usually free. Usernames must match
    Patterns.username, so everything that is not a word character is
    stripped; the length is trimmed well short of the 150-character ceiling
    (MAX_USERNAME_LENGTH, the column's max_length) to leave room for a numeric
    suffix.

    The stem must still clear the positivity bar the app applies to a chosen
    username, but the user never chose this one, so a rejection falls back to a
    neutral stem rather than refusing the sign-in over their email address. The
    classifier is best-effort for the same reason: an outage must not be the
    thing that stops people signing up.
    """
    local_part = str(email).split('@')[0]
    base = re.sub(r'\W', '', local_part)[:100]
    if base:
        try:
            if not text_classifier_class.is_text_positive(base):
                logger.info("Generated Google username stem was not positive; using the fallback")
                base = ""
        except Exception:
            logger.exception("Could not classify a generated Google username stem; using the fallback")
            base = ""
    return base or GENERATED_USERNAME_FALLBACK_PREFIX


def _google_username_candidate(base, attempt):
    """One candidate username for `base`: bare on the first try, then suffixed.

    A stem already long enough to be a valid username is offered as-is first, so
    someone whose address is alice.wonderland@ becomes `alicewonderland` rather
    than `alicewonderland4712`. Every later attempt (and every stem too short to
    stand alone) gets fresh random digits — enough to reach the minimum length,
    and never fewer than four, so a collision has somewhere to go.
    """
    if attempt == 0 and len(base) >= MIN_GENERATED_USERNAME_LENGTH:
        return base
    suffix_length = max(MIN_GENERATED_USERNAME_LENGTH - len(base), 4)
    return base + ''.join(secrets.choice(string.digits) for _ in range(suffix_length))


def _link_google_identity(user, claims):
    """Attach a Google identity to the account we matched by verified email.

    Returns the account that ends up holding it: normally `user`, but the row a
    concurrent request linked first if that one won the race — or None if
    `user` stopped holding the address before it could be linked (issue #594),
    in which case the caller carries on as if nothing matched.
    """
    try:
        # Named columns only, so a concurrent write to anything else on this row
        # — a bio edit, a profile photo — isn't clobbered by a whole-row save
        # from an instance that was read moments ago.
        with transaction.atomic():
            # The match was made by email, outside any lock; an email change
            # confirmed since (issue #594) means this account no longer holds
            # the address Google vouched for, so it is not the same person's.
            # Re-read under the row lock that confirmation also takes.
            locked = get_user_model().objects.select_for_update(no_key=True).filter(pk=user.pk).first()
            if locked is None or (locked.email or "").lower() != claims['email'].lower():
                logger.info("Google sign-in: matched account no longer holds that address; not linking")
                return None
            user = locked
            user.google_sub = claims['sub']
            if not user.email_verified:
                sessions.drop_unverified_logins(user)
            # Google vouching for the address settles our own verification too:
            # an account still sitting on an unclicked link is now proven.
            user.email_verified = True
            user.email_verification_token = None
            user.email_verification_token_expires = None
            user.save(update_fields=[
                'google_sub', 'email_verified',
                'email_verification_token', 'email_verification_token_expires',
            ])
    except IntegrityError:
        # google_sub is unique, so another request can have attached this same
        # Google identity to a *different* row between the lookup and this
        # write. Adopt whatever holds it now rather than 500 — the same
        # reasoning as _create_user_for_google.
        raced = get_user_model().objects.filter(google_sub=claims['sub']).first()
        if raced is None:
            raise
        logger.info(f"A concurrent Google sign-in linked user_id: {raced.id} first; using it")
        return raced

    logger.info(f"Linked a Google identity to existing user_id: {user.id}")
    return user


def _create_user_for_google(request, claims, ip, policy_version):
    """Create the account behind a first-ever Google sign-in.

    Returns `(user, created)`. `created` is False when a concurrent request beat
    us to it and we adopted its row, so the caller doesn't greet the same person
    as a new member twice; `(None, False)` means no account could be made.

    The result matches registering without a date of birth (identity unverified,
    not an adult), with two differences: the password is unusable, because there
    is none to check and `login_user` must never accept one for this account;
    and the address needs no verification email, because Google has already
    proven the user owns it — the caller checks the `email_verified` claim
    before ever getting here.
    """
    email = claims['email']
    base = _google_username_base(email)

    for attempt in range(MAX_GENERATED_USERNAME_ATTEMPTS):
        candidate = _google_username_candidate(base, attempt)
        if not is_valid_pattern(candidate, Patterns.username):
            continue
        # A name someone gave up recently is still reserved for them (issue
        # #594). No unique constraint backs that, so check it here.
        if is_username_held_for_someone_else(candidate):
            continue
        try:
            # The unique constraints, not the lookups, are what actually decide:
            # two Google sign-ins racing on the same generated name (or on a name
            # someone registered a moment ago) make one insert fail, and that one
            # simply draws different digits. The savepoint keeps the failure from
            # poisoning any surrounding transaction.
            with transaction.atomic():
                _lock_email_address(email)
                if get_user_model().objects.filter(email__iexact=email).exists():
                    # An email change confirmed this address onto another
                    # account since the caller looked (issue #594). Creating a
                    # second holder would make Google sign-in ambiguous; the
                    # next attempt links to that account instead.
                    raise _AccountClaimConflict()
                new_user = get_user_model().objects.create_user(username=candidate, email=email)
                new_user.set_unusable_password()
                new_user.google_sub = claims['sub']
                new_user.email_verified = True
                # The caller refuses to get here without accepted_policies.
                _record_policy_acceptance(new_user, policy_version)
                new_user.save()
                if _taken_name_is_held(candidate, new_user):
                    # A concurrent rename freed this name and reserved it in the
                    # same commit our insert waited on. Draw another.
                    raise IntegrityError("generated username is held")
        except _AccountClaimConflict:
            logger.warning("Google account creation lost a race for its email address")
            return None, False
        except IntegrityError:
            # Two columns here are unique, and only one of them is worth
            # retrying. If google_sub is the one that tripped, a concurrent
            # first-ever sign-in for this same Google account won the race and
            # has already made the account — no username would ever succeed, so
            # looping would burn every attempt and end in a 500. Adopt the row
            # the winner created instead; it is the same person's account.
            raced = get_user_model().objects.filter(google_sub=claims['sub']).first()
            if raced is not None:
                logger.info(f"A concurrent Google sign-in created user_id: {raced.id} first; using it")
                return raced, False
            logger.info("Generated Google username was taken; retrying with another")
            continue

        # Stamp their join number now, in creation order, exactly as
        # registration does, so the client can greet them with "You're member
        # #n!" (issue #198).
        _assign_membership_number(new_user)

        # Record the signing-up device as known but don't email about it: the
        # device they created the account on is not a device to warn them about.
        # The _create_authenticated_session call that follows will see it as
        # already known and stay quiet.
        _record_device_and_maybe_notify(new_user, ip, request=request, notify=False)
        return new_user, True

    logger.error("Could not generate a free username for a Google sign-in")
    return None, False


@ratelimit(key=_get_client_ip, rate='10/m', block=True)
@csrf_exempt
@require_POST
def login_user_google(request):
    """Exchange a Google ID token for an ordinary session (issue #10).

    Clients get the token from Google natively — Identity Services on the web,
    a browser-based PKCE flow on iOS, Credential Manager on Android — and post
    it here. Google's `sub` claim is the join key (see
    PositiveOnlySocialUser.google_sub); the email is only used to find an
    existing account to link the first time.

    Ends in exactly the same state as a password login, including the two-factor
    step: proving you hold the Google account is a first factor, not a bypass of
    a second one the user deliberately turned on.
    """
    logger.info("Endpoint login_user_google invoked by IP or User")

    if not is_google_sign_in_configured():
        logger.warning("Google sign-in failed: no OAuth client IDs are configured")
        return log_and_return_json("login_user_google", {'error': GOOGLE_SIGN_IN_UNAVAILABLE}, status=503)

    data = _get_json_body(request)
    if data is None:
        logger.warning("Google sign-in failed: Invalid JSON data")
        return log_and_return_json("login_user_google", {'error': "Invalid JSON data"}, status=400)
    origin_error = _reject_untrusted_cookie_origin("login_user_google", request, data)
    if origin_error is not None:
        return origin_error

    raw_token = data.get(Fields.id_token)
    ip = _get_client_ip(None, request)

    invalid_fields = []
    if not raw_token or not is_valid_pattern(raw_token, Patterns.google_id_token):
        invalid_fields.append(Params.id_token)
    remember_me = _read_remember_me(data, invalid_fields)
    accepted_policies = _read_accepted_policies(data, invalid_fields)
    policy_version = _read_policy_version(data, invalid_fields)
    if len(invalid_fields) > 0:
        return log_and_return_json("login_user_google", {'error': f"Invalid fields {invalid_fields}"}, status=400)

    try:
        claims = verify_google_id_token(raw_token)
    except GoogleTokenError:
        # One opaque code for every way a token can fail to convince us; the
        # specific reason is logged in google_auth, not returned.
        logger.warning("Google sign-in failed: the ID token could not be verified")
        return log_and_return_json("login_user_google", {'error': INVALID_GOOGLE_TOKEN}, status=401)

    if not claims['email_verified']:
        # Everything downstream — linking to an existing account, skipping our
        # own verification email — rests on Google having proven the user owns
        # this mailbox. An unverified claim proves nothing.
        logger.warning("Google sign-in failed: Google has not verified the account's email address")
        return log_and_return_json("login_user_google", {'error': GOOGLE_EMAIL_UNVERIFIED}, status=403)

    created_account = False
    existing = get_user_model().objects.filter(google_sub=claims['sub']).first()

    if existing is None:
        # No account is linked to this Google identity yet. Google has verified
        # the address, which is at least as strong as our own email link, so an
        # account already holding it is the same person: attach the Google
        # identity to it rather than stranding them with a second account.
        #
        # Matched case-insensitively because accounts were registered with
        # whatever case the user typed while Google normalizes what it asserts.
        # Nothing enforces email uniqueness in the database, so more than one
        # row can hold the address; linking would then have to pick one
        # arbitrarily, and handing a Google identity to whichever row sorted
        # first is not a guess worth making.
        candidates = list(get_user_model().objects.filter(email__iexact=claims['email'])[:2])
        if len(candidates) > 1:
            logger.warning("Google sign-in failed: more than one account holds that email address")
            return log_and_return_json("login_user_google", {
                'error': GOOGLE_EMAIL_AMBIGUOUS,
            }, status=409)
        if candidates:
            existing = _link_google_identity(candidates[0], claims)

    if existing is None and not accepted_policies:
        # Nobody holds this Google identity, so continuing would create an
        # account — and nobody becomes a member without agreeing to the privacy
        # policy and terms. The login screens' Google buttons reach this point
        # with no consent step of their own, so the gate lives here, where no
        # client can skip it. The client shows both documents and retries with
        # the same token plus the flag; nothing has been written yet.
        logger.info("Google sign-in would create an account; asking the client for policy acceptance first")
        return log_and_return_json("login_user_google", {'error': POLICY_ACCEPTANCE_REQUIRED}, status=403)

    if existing is None:
        existing, created_account = _create_user_for_google(request, claims, ip, policy_version)
        if existing is None:
            return log_and_return_json("login_user_google", {
                'error': "Could not create an account for that Google identity. Please try again.",
            }, status=500)
        if created_account:
            logger.info(f"Created an account from Google sign-in for user_id: {existing.id}")

    if has_active_outright_ban(existing):
        logger.warning(f"Google sign-in failed: Account banned for user_id: {existing.id}")
        return log_and_return_json("login_user_google", {'error': ACCOUNT_BANNED}, status=403)

    # Deliberately no email_verified gate here: a Google sign-in only gets this
    # far with a Google-verified address, and both branches above set the flag.

    raw_challenge = _issue_two_factor_challenge_if_enrolled(existing, remember_me)
    if raw_challenge is not None:
        logger.info(f"Google sign-in requires two-factor code for user_id: {existing.id}")
        return _two_factor_challenge_response("login_user_google", raw_challenge)

    extra_fields = {Fields.created_account: created_account}
    if created_account:
        extra_fields[Fields.membership_number] = existing.membership_number
    return _create_authenticated_session(
        "login_user_google", request, existing, ip, remember_me, extra_response_fields=extra_fields,
        use_cookie=_wants_remember_me_cookie(data),
    )


@ratelimit(key=_get_client_ip, rate='10/m', block=True)
@csrf_exempt
@require_POST
def login_user_with_remember_me(request):
    logger.info("Endpoint login_user_with_remember_me invoked by IP or User")
    data = _get_json_body(request)
    if data is None:
        logger.warning("Login with remember me failed: Invalid JSON data")
        return log_and_return_json("login_user_with_remember_me", {'error': "Invalid JSON data"}, status=400)
    origin_error = _reject_untrusted_cookie_origin("login_user_with_remember_me", request, data)
    if origin_error is not None:
        return origin_error

    session_management_token = data.get(Fields.session_management_token)
    series_identifier = data.get(Fields.series_identifier)
    login_cookie_token = data.get(Fields.login_cookie_token)
    use_cookie = _wants_remember_me_cookie(data)
    if use_cookie and not series_identifier and not login_cookie_token:
        # The website still sends them in the body once, to move credentials an
        # older version of the site left in localStorage into the cookie.
        series_identifier, login_cookie_token = _read_remember_me_cookie(request)
    ip = _get_client_ip(None, request)

    invalid_fields = []
    if not session_management_token or not is_valid_pattern(session_management_token, Patterns.alphanumeric):
        invalid_fields.append(Params.session_management_token)
    if not series_identifier or not is_valid_pattern(series_identifier, Patterns.uuid4):
        invalid_fields.append(Params.series_identifier)
    if not login_cookie_token or not is_valid_pattern(login_cookie_token, Patterns.alphanumeric):
        invalid_fields.append(Params.login_cookie_token)

    if len(invalid_fields) > 0:
        return log_and_return_json("login_user_with_remember_me", {'error': f"Invalid fields {invalid_fields}"}, status=400)

    try:
        matching_login_cookie = LoginCookie.objects.get(series_identifier=series_identifier)
    except LoginCookie.DoesNotExist:
        logger.warning(f"Login with remember me failed: Series identifier does not exist: {series_identifier}")
        return log_and_return_json("login_user_with_remember_me", {'error': "Series identifier does not exist"}, status=400)
    except LoginCookie.MultipleObjectsReturned:
        logger.error(f"Login with remember me failed: Series identifier exists too many times: {series_identifier}")
        return log_and_return_json("login_user_with_remember_me", {'error': "Series identifier exists too many times"}, status=400)

    if matching_login_cookie.token != login_cookie_token:
        logger.warning(f"Login with remember me failed: Login cookie token does not match for series: {series_identifier}")
        return log_and_return_json("login_user_with_remember_me", {'error': "Login cookie token does not match"}, status=400)

    # Get the user with the *old* session management token. This must be
    # validated (and match the cookie's user) before the ban check and token
    # rotation, so a cookie for one user cannot be combined with a session
    # token for another.
    existing = get_user_with_session_management_token(session_management_token)
    if existing is None:
        logger.warning("Login with remember me failed: Original session token is invalid")
        return log_and_return_json("login_user_with_remember_me", {'error': "Original session token is invalid"}, status=400)

    if existing != matching_login_cookie.cookie_user:
        logger.warning(f"Login with remember me failed: Session token does not belong to the cookie's user for series: {series_identifier}")
        return log_and_return_json("login_user_with_remember_me", {'error': "Original session token is invalid"}, status=400)

    if has_active_outright_ban(existing):
        logger.warning(f"Login with remember me failed: Account banned for user_id: {existing.id}")
        return log_and_return_json("login_user_with_remember_me", {'error': ACCOUNT_BANNED}, status=403)

    if not existing.email_verified:
        logger.warning(f"Login with remember me failed: Email not verified for user_id: {existing.id}")
        return log_and_return_json("login_user_with_remember_me", {'error': EMAIL_NOT_VERIFIED}, status=403)

    # Issue a new login cookie token (token rotation) and session, but only if
    # the ones just checked are still there. A logout, a sign-out from another
    # device or another refresh may have got in since, and save() would put back
    # a row that was deleted. The user lock keeps those out until both are done.
    new_login_cookie_token = generate_login_cookie_token()
    new_session = None
    with transaction.atomic():
        sessions.lock_user(existing)
        presented = Session.objects.filter(
            management_token=session_management_token, management_user=existing).first()
        if presented is None:
            logger.warning("Login with remember me failed: Session ended during the request")
            return log_and_return_json("login_user_with_remember_me", {'error': "Original session token is invalid"}, status=400)
        if matching_login_cookie.login_identifier and presented.login_identifier \
                and matching_login_cookie.login_identifier != presented.login_identifier:
            # Moving the cookie to the other login would leave it usable after
            # the one it came from was signed out (issue #699).
            logger.warning(f"Login with remember me failed: Session token belongs to another login than series: {series_identifier}")
            return log_and_return_json("login_user_with_remember_me", {'error': "Original session token is invalid"}, status=400)
        # The new session belongs to the login it refreshes.
        login_identifier = sessions.ensure_login_identifier(presented, matching_login_cookie.login_identifier)
        rotated = LoginCookie.objects.filter(
            series_identifier=series_identifier, token=login_cookie_token
        ).update(token=new_login_cookie_token, login_identifier=login_identifier)
        if rotated:
            new_session = sessions.create_session(
                existing, ip, request, login_identifier, login_time=presented.login_time)
    if new_session is None:
        logger.warning(f"Login with remember me failed: Login cookie changed during the request for series: {series_identifier}")
        return log_and_return_json("login_user_with_remember_me", {'error': "Login cookie token does not match"}, status=400)

    # Alert the user by email if this remember-me login is from a device (IP+user-agent)
    # we have not seen for them before.
    _record_device_and_maybe_notify(existing, ip, request=request)

    response_data = {Fields.session_management_token: new_session.management_token}
    if not use_cookie:
        response_data[Fields.login_cookie_token] = new_login_cookie_token
    logger.info(f"Login with remember me successful for user_id: {existing.id}")
    # The body carries the session token and the rotated remember-me cookie, so
    # keep it out of any intermediary/proxy cache.
    response = log_and_return_json("login_user_with_remember_me", response_data)
    if use_cookie:
        _set_remember_me_cookie(response, series_identifier, new_login_cookie_token)
    response['Cache-Control'] = 'no-store'
    return response


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='10/m', block=True)
@require_POST
def logout_user(request):
    logger.info("Endpoint logout_user invoked by IP or User")
    # request.user and request.token are added by the decorator
    user = request.user
    with transaction.atomic():
        sessions.lock_user(user)
        session = Session.objects.filter(management_user=user, management_token=request.token).first()
        if session is None:
            # This could happen if the token is valid but the session was already deleted
            logger.warning(f"Logout failed: Session not found or already logged out for user_id: {user.id}")
            return log_and_return_json("logout_user", {'error': 'Session not found or already logged out'}, status=400)
        # The whole login, not just this token: the sessions it was refreshed
        # from would otherwise keep the device listed as signed in (issue #699).
        login_identifier = sessions.ensure_login_identifier(session)
        sessions.end_login(user, login_identifier)

        # Page scripts can't clear the website's HttpOnly remember-me cookie, so
        # logging out has to (issue #268). Matched on the series alone: a refresh
        # still in flight may have rotated the token.
        # It stays if it belongs to another login: the browser has signed in again
        # since, in another tab (issue #699).
        series_identifier, _ = _read_remember_me_cookie(request)
        remembered = LoginCookie.objects.filter(series_identifier=series_identifier).first()
        keep_cookie = remembered is not None and (
            remembered.cookie_user_id != user.pk
            or remembered.login_identifier not in (None, login_identifier))
        if remembered is not None and not keep_cookie:
            remembered.delete()

    # Also log out of the standard Django session, unless it is someone else's:
    # a browser signed in to /admin sends that session here too.
    if request.session.get(SESSION_KEY) == str(user.pk):
        logout(request)
    logger.info(f"Logout successful for user_id: {user.id}")
    response = log_and_return_json("logout_user", {'message': 'Logout successful'})
    if REMEMBER_ME_COOKIE_NAME in request.COOKIES and not keep_cookie:
        _clear_remember_me_cookie(response)
    return response


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='30/h', block=True)
@require_POST
def accept_policies(request):
    """Record that the signed-in member accepted the re-accept prompt for the
    privacy policy and terms of service (issues #620/#632): when, and which
    version.

    `policy_version` is required and is the version the client bundles and just
    showed — validated exactly as register/ and login/google/ validate it — not
    the server's POLICY_VERSION, for the same reason those record the client's:
    an app build from before a policy change shows the older text. Accepting
    again overwrites the previous record, so the fields always describe the
    member's latest agreement.
    """
    logger.info("Endpoint accept_policies invoked by User")
    data = _get_json_body(request)
    if not isinstance(data, dict):
        logger.warning(f"Accept policies failed: Invalid JSON data for user_id: {request.user.id}")
        return log_and_return_json("accept_policies", {'error': "Invalid JSON data"}, status=400)

    invalid_fields = []
    policy_version = _read_policy_version(data, invalid_fields)
    if policy_version is None and Params.policy_version not in invalid_fields:
        invalid_fields.append(Params.policy_version)
    if invalid_fields:
        logger.warning(f"Accept policies failed: Invalid fields {invalid_fields}")
        return log_and_return_json("accept_policies", {'error': f"Invalid fields {invalid_fields}"}, status=400)

    user = request.user
    _record_policy_acceptance(user, policy_version)
    user.save(update_fields=['policies_accepted_time', 'policies_accepted_version'])
    logger.info(f"Accept policies successful for user_id: {user.id}, version: {policy_version}")
    return log_and_return_json("accept_policies", {Fields.policies_accepted_version: policy_version})


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='5/h', block=True)
@require_POST
def delete_user(request):
    logger.info("Endpoint delete_user invoked by IP or User")
    # request.user is attached by the decorator
    try:
        user_to_delete = request.user
        user_id = user_to_delete.id
        logout(request)  # Log out of Django session first
        with transaction.atomic():
            # The posts, then their author, before anything the delete cascades
            # to: the order a photo swap locks them in. The posts with no_key, as
            # a like or save holds the author's lock while it refers to the post.
            list(user_to_delete.post_set.select_for_update(no_key=True).order_by('pk').values_list('pk', flat=True))
            get_user_model().objects.select_for_update().filter(pk=user_id).first()
            user_to_delete.delete()  # This will cascade and delete sessions, posts, etc.
        logger.info(f"User deleted successfully: user_id: {user_id}")
        return log_and_return_json("delete_user", {'message': 'User deleted successfully'})
    except Exception as e:
        logger.error(f"Error deleting user {request.user.id}: {e}")
        return log_and_return_json("delete_user", {'error': f"Error deleting user {e}"}, status=400)


# =============================================================================
# TWO-FACTOR AUTHENTICATION VIEWS
# =============================================================================

@ratelimit(key=_get_client_ip, rate='10/m', block=True)
@csrf_exempt
@require_POST
def login_user_2fa(request):
    """Second step of a two-factor login: exchange the challenge token from
    login_user plus a TOTP code (or a recovery code) for a real session."""
    logger.info("Endpoint login_user_2fa invoked by IP or User")
    data = _get_json_body(request)
    if data is None:
        return log_and_return_json("login_user_2fa", {'error': "Invalid JSON data"}, status=400)
    origin_error = _reject_untrusted_cookie_origin("login_user_2fa", request, data)
    if origin_error is not None:
        return origin_error

    challenge_token = data.get(Fields.challenge_token)
    totp_code = data.get(Fields.totp_code)
    recovery_code = _normalize_recovery_code(data.get(Fields.recovery_code))
    ip = _get_client_ip(None, request)

    invalid_fields = []
    if (not challenge_token or not isinstance(challenge_token, str)
            or not is_valid_pattern(challenge_token, Patterns.hex_token)):
        invalid_fields.append(Params.challenge_token)
    # Exactly one of the two code kinds must be supplied.
    if bool(totp_code) == bool(recovery_code):
        invalid_fields.extend([Params.totp_code, Params.recovery_code])
    elif totp_code and not (isinstance(totp_code, str) and is_valid_pattern(totp_code, Patterns.totp_code)):
        invalid_fields.append(Params.totp_code)
    elif recovery_code and not (isinstance(recovery_code, str)
                                and is_valid_pattern(recovery_code, Patterns.recovery_code)):
        invalid_fields.append(Params.recovery_code)
    if len(invalid_fields) > 0:
        return log_and_return_json("login_user_2fa", {'error': f"Invalid fields {invalid_fields}"}, status=400)

    submitted_hash = hashlib.sha256(challenge_token.encode()).hexdigest()

    # Find the challenge unlocked first, only to learn which user it belongs to.
    # The locks are then taken in a consistent order — the user row first, then
    # the challenge row — matching login_user and disable_totp, so these flows
    # can never deadlock by grabbing the two locks in opposite orders.
    challenge_ref = TwoFactorChallenge.objects.filter(token_hash=submitted_hash).first()
    if challenge_ref is None:
        logger.warning("Two-factor login failed: Invalid or expired challenge")
        return log_and_return_json("login_user_2fa", {'error': INVALID_TWO_FACTOR_CHALLENGE}, status=400)

    with transaction.atomic():
        # Lock the user row first: the replay guard (totp_last_used_step) and the
        # single-use recovery codes must not race a concurrent attempt.
        user = get_user_model().objects.select_for_update().get(pk=challenge_ref.user_id)
        challenge = TwoFactorChallenge.objects.select_for_update().filter(pk=challenge_ref.pk).first()
        if challenge is None or timezone.now() > challenge.expires:
            if challenge is not None:
                challenge.delete()
            logger.warning("Two-factor login failed: Invalid or expired challenge")
            return log_and_return_json("login_user_2fa", {'error': INVALID_TWO_FACTOR_CHALLENGE}, status=400)

        # Re-run the account gates from login_user; the account's state may
        # have changed between the password step and this one. Burn the
        # challenge on the way out: it is a password-less credential, so a
        # failed gate should not leave it usable until expiry (and the user
        # will re-authenticate from the top anyway).
        if has_active_outright_ban(user):
            challenge.delete()
            logger.warning(f"Two-factor login failed: Account banned for user_id: {user.id}")
            return log_and_return_json("login_user_2fa", {'error': ACCOUNT_BANNED}, status=403)
        if not user.email_verified:
            challenge.delete()
            logger.warning(f"Two-factor login failed: Email not verified for user_id: {user.id}")
            return log_and_return_json("login_user_2fa", {'error': EMAIL_NOT_VERIFIED}, status=403)

        if totp_code:
            # _verify_totp_code guards a missing secret itself.
            code_ok = _verify_totp_code(user, totp_code)
        else:
            code_ok = _consume_recovery_code(user, recovery_code)

        if not code_ok:
            challenge.failed_attempts += 1
            if challenge.failed_attempts >= TWO_FACTOR_MAX_ATTEMPTS:
                challenge.delete()
                logger.warning(
                    f"Two-factor login invalidated after {TWO_FACTOR_MAX_ATTEMPTS} "
                    f"failed attempts for user_id: {user.id}"
                )
                # The challenge is gone, so report it with the same stable code
                # as the expired/used cases — otherwise a client keying off that
                # code would leave the user on the code step with a dead
                # challenge. The 429 status still distinguishes "you burned it"
                # from "it expired" for anything that wants to say so.
                return log_and_return_json("login_user_2fa", {
                    'error': INVALID_TWO_FACTOR_CHALLENGE
                }, status=429)
            challenge.save(update_fields=['failed_attempts'])
            logger.warning(f"Two-factor login failed: Invalid code for user_id: {user.id}")
            return log_and_return_json("login_user_2fa", {'error': "Invalid two-factor code"}, status=400)

        remember_me = challenge.remember_me
        challenge.delete()

    return _create_authenticated_session("login_user_2fa", request, user, ip, remember_me,
                                         use_cookie=_wants_remember_me_cookie(data))


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='10/h', block=True)
@require_POST
def setup_totp(request):
    """Start TOTP enrollment: generate a secret and return it with the
    otpauth:// provisioning URI. Nothing is enforced until confirm_totp
    proves the authenticator works."""
    logger.info("Endpoint setup_totp invoked by IP or User")
    user = request.user

    # Lock the user row and re-check inside the transaction: without it a
    # concurrent confirm_totp could enable 2FA between the check and the write,
    # and this would then overwrite the just-confirmed secret — locking the user
    # out of their own authenticator. Same user-first lock order as the other
    # 2FA views.
    with transaction.atomic():
        user = get_user_model().objects.select_for_update().get(pk=user.pk)

        if user.totp_enabled:
            return log_and_return_json("setup_totp",
                                       {'error': "Two-factor authentication is already enabled"}, status=400)

        # Re-running setup before confirming simply replaces the pending secret.
        user.totp_secret = pyotp.random_base32()
        user.totp_last_used_step = None
        user.save(update_fields=['totp_secret', 'totp_last_used_step'])

    # Set the interval explicitly so the otpauth:// period matches the
    # server-side verification window in _verify_totp_code.
    uri = pyotp.totp.TOTP(user.totp_secret, interval=_TOTP_PERIOD_SECONDS).provisioning_uri(
        name=user.email, issuer_name=TOTP_ISSUER)
    response = log_and_return_json("setup_totp", {
        Fields.totp_secret: user.totp_secret,
        Fields.otpauth_uri: uri,
    })
    response['Cache-Control'] = 'no-store'
    return response


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='10/h', block=True)
@require_POST
def confirm_totp(request):
    """Finish TOTP enrollment: verify the account password and one code from the
    authenticator, flip totp_enabled, and hand back the single batch of recovery
    codes.

    The password is required for the same reason disable_totp requires it, in the
    opposite direction. Enrollment is the more dangerous half: someone holding a
    stolen session could otherwise bind their own authenticator to the account,
    read the one-time recovery codes off the response, and lock the real owner
    out for good — turning temporary session theft into a permanent takeover that
    the owner cannot undo, because disable_totp then demands a code only the
    attacker has.
    """
    logger.info("Endpoint confirm_totp invoked by IP or User")
    user = request.user
    data = _get_json_body(request)
    if data is None:
        return log_and_return_json("confirm_totp", {'error': "Invalid JSON data"}, status=400)

    password = data.get(Fields.password)
    totp_code = data.get(Fields.totp_code)

    invalid_fields = []
    # isinstance matters here: is_valid_pattern coerces with str(), so a JSON
    # number would satisfy the regex and then blow up inside check_password —
    # a 500 where this should be a plain 400. Matches disable_totp.
    if not password or not isinstance(password, str) or not is_valid_pattern(password, Patterns.login_password):
        invalid_fields.append(Params.password)
    if not totp_code or not isinstance(totp_code, str) or not is_valid_pattern(totp_code, Patterns.totp_code):
        invalid_fields.append(Params.totp_code)
    if len(invalid_fields) > 0:
        return log_and_return_json("confirm_totp", {'error': f"Invalid fields {invalid_fields}"}, status=400)

    # Lock the user row so the replay guard in _verify_totp_code (which reads and
    # writes totp_last_used_step) cannot race a concurrent confirm/verify, and so
    # the password check below is evaluated against the same row that gets
    # enrolled.
    with transaction.atomic():
        user = get_user_model().objects.select_for_update().get(pk=user.pk)

        if user.totp_enabled:
            return log_and_return_json("confirm_totp",
                                       {'error': "Two-factor authentication is already enabled"}, status=400)
        if not user.totp_secret:
            return log_and_return_json("confirm_totp",
                                       {'error': "Two-factor setup has not been started"}, status=400)

        if not check_password(password, user.password):
            logger.warning(f"TOTP confirmation failed: Password was not correct for user_id: {user.id}")
            return log_and_return_json("confirm_totp", {'error': "Invalid password"}, status=400)

        if not _verify_totp_code(user, totp_code):
            logger.warning(f"TOTP confirmation failed: Invalid code for user_id: {user.id}")
            return log_and_return_json("confirm_totp", {'error': "Invalid two-factor code"}, status=400)

        user.totp_enabled = True
        user.save(update_fields=['totp_enabled'])
        # A passkey half way through being added was approved without a code.
        user.passkey_challenges.all().delete()
        raw_codes = _issue_recovery_codes(user)

    logger.info(f"Two-factor authentication enabled for user_id: {user.id}")
    response = log_and_return_json("confirm_totp", {
        Fields.totp_enabled: True,
        Fields.recovery_codes: raw_codes,
    })
    response['Cache-Control'] = 'no-store'
    return response


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='10/h', block=True)
@require_POST
def disable_totp(request):
    """Turn two-factor authentication off. Requires the account password plus
    a current TOTP code or an unused recovery code, so a stolen session alone
    cannot strip the protection."""
    logger.info("Endpoint disable_totp invoked by IP or User")
    user = request.user
    data = _get_json_body(request)
    if data is None:
        return log_and_return_json("disable_totp", {'error': "Invalid JSON data"}, status=400)

    password = data.get(Fields.password)
    totp_code = data.get(Fields.totp_code)
    recovery_code = _normalize_recovery_code(data.get(Fields.recovery_code))

    invalid_fields = []
    # isinstance matters here: is_valid_pattern coerces with str(), so a JSON
    # number would satisfy the regex and then blow up inside check_password —
    # a 500 where this should be a plain 400. Matches the code checks below.
    if not password or not isinstance(password, str) or not is_valid_pattern(password, Patterns.login_password):
        invalid_fields.append(Params.password)
    if bool(totp_code) == bool(recovery_code):
        invalid_fields.extend([Params.totp_code, Params.recovery_code])
    elif totp_code and not (isinstance(totp_code, str) and is_valid_pattern(totp_code, Patterns.totp_code)):
        invalid_fields.append(Params.totp_code)
    elif recovery_code and not (isinstance(recovery_code, str)
                                and is_valid_pattern(recovery_code, Patterns.recovery_code)):
        invalid_fields.append(Params.recovery_code)
    if len(invalid_fields) > 0:
        return log_and_return_json("disable_totp", {'error': f"Invalid fields {invalid_fields}"}, status=400)

    # Lock the user row for the whole check-and-disable so the TOTP replay guard
    # and single-use recovery-code consumption cannot race a concurrent request.
    with transaction.atomic():
        user = get_user_model().objects.select_for_update().get(pk=user.pk)

        if not user.totp_enabled:
            return log_and_return_json("disable_totp",
                                       {'error': "Two-factor authentication is not enabled"}, status=400)

        if not check_password(password, user.password):
            logger.warning(f"TOTP disable failed: Password was not correct for user_id: {user.id}")
            return log_and_return_json("disable_totp", {'error': "Invalid password"}, status=400)

        if totp_code:
            code_ok = _verify_totp_code(user, totp_code)
        else:
            code_ok = _consume_recovery_code(user, recovery_code)
        if not code_ok:
            logger.warning(f"TOTP disable failed: Invalid code for user_id: {user.id}")
            return log_and_return_json("disable_totp", {'error': "Invalid two-factor code"}, status=400)

        user.totp_secret = None
        user.totp_enabled = False
        user.totp_last_used_step = None
        user.save(update_fields=['totp_secret', 'totp_enabled', 'totp_last_used_step'])
        user.recovery_codes.all().delete()
        user.two_factor_challenges.all().delete()

    logger.info(f"Two-factor authentication disabled for user_id: {user.id}")
    return log_and_return_json("disable_totp", {Fields.totp_enabled: False})


# =============================================================================
# PASSKEY VIEWS (issue #694)
# =============================================================================

def _passkey_fields(passkey):
    return {
        Fields.passkey_id: passkey.id,
        Fields.name: passkey.name,
        Fields.creation_time: passkey.creation_time,
        Fields.last_used_time: passkey.last_used_time,
    }


def _passkey_options_response(view_name, options):
    response = log_and_return_json(view_name, {Fields.public_key: options})
    # Carries a one-time challenge.
    response['Cache-Control'] = 'no-store'
    return response


@api_login_required
@ratelimit(key='user', rate='30/m', block=True)
@require_GET
def get_passkeys(request):
    """The signed-in account's passkeys, and what adding another will ask for."""
    logger.info("Endpoint get_passkeys invoked by User")
    response = log_and_return_json("get_passkeys", {
        Fields.passkeys: [_passkey_fields(p) for p in request.user.passkeys.order_by('creation_time')],
        Fields.has_password: request.user.has_usable_password(),
        Fields.totp_enabled: request.user.totp_enabled,
    })
    response['Cache-Control'] = 'no-store'
    return response


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='60/h', block=True)
@require_POST
def passkey_google_nonce(request):
    """A one-time value an account with no password has Google sign into the ID
    token it then sends to passkey_registration_options. It proves nothing by
    itself, so a session is enough to ask for one."""
    logger.info("Endpoint passkey_google_nonce invoked by User")
    response = log_and_return_json("passkey_google_nonce", {Fields.nonce: passkeys.issue_google_nonce(request.user)})
    response['Cache-Control'] = 'no-store'
    return response


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='10/h', block=True)
@require_POST
def passkey_registration_options(request):
    """Start adding a passkey: check it is really the owner asking, then hand
    back the options their device creates it from.

    A passkey is a permanent way in that also skips the two-factor code, so a
    stolen session must not be enough to add one. The owner re-enters their
    password (or signs in with Google again, if that is all they have) and, with
    two-factor authentication on, a code. The challenge in the options then
    stands as proof of that when the finished passkey comes back.
    """
    view_name = "passkey_registration_options"
    logger.info("Endpoint passkey_registration_options invoked by User")
    data = _get_json_body(request)
    if not isinstance(data, dict):
        return log_and_return_json(view_name, {'error': "Invalid JSON data"}, status=400)

    totp_code = data.get(Fields.totp_code)
    recovery_code = _normalize_recovery_code(data.get(Fields.recovery_code))
    invalid_fields = []
    if totp_code and not (isinstance(totp_code, str) and is_valid_pattern(totp_code, Patterns.totp_code)):
        invalid_fields.append(Params.totp_code)
    if recovery_code and not (isinstance(recovery_code, str)
                              and is_valid_pattern(recovery_code, Patterns.recovery_code)):
        invalid_fields.append(Params.recovery_code)
    if totp_code and recovery_code:
        invalid_fields.extend([Params.totp_code, Params.recovery_code])
    if invalid_fields:
        return log_and_return_json(view_name, {'error': f"Invalid fields {invalid_fields}"}, status=400)

    google_claims = None
    if not request.user.has_usable_password():
        if not is_google_sign_in_configured():
            return log_and_return_json(view_name, {'error': GOOGLE_SIGN_IN_UNAVAILABLE}, status=503)
        google_claims = _google_reauthentication_claims(data)

    with transaction.atomic():
        user = get_user_model().objects.select_for_update().get(pk=request.user.pk)
        is_owner = _reauthentication_holds(user, data, google_claims)
        if is_owner and not user.has_usable_password():
            # The token must be from just now, not one left over from signing in.
            is_owner = passkeys.spend_google_nonce(user, google_claims.get('nonce'))
        if not is_owner:
            logger.warning(f"Adding a passkey refused: re-authentication failed for user_id: {user.id}")
            return log_and_return_json(view_name, {'error': REAUTHENTICATION_REQUIRED}, status=400)
        if user.passkeys.count() >= MAX_PASSKEYS_PER_USER:
            return log_and_return_json(view_name, {'error': PASSKEY_LIMIT_REACHED}, status=400)
        # Last, so a recovery code is not spent on a request refused anyway.
        if user.totp_enabled:
            if recovery_code:
                code_ok = _consume_recovery_code(user, recovery_code)
            else:
                code_ok = bool(totp_code) and _verify_totp_code(user, totp_code)
            if not code_ok:
                logger.warning(f"Adding a passkey refused: no valid two-factor code for user_id: {user.id}")
                return log_and_return_json(view_name, {'error': INVALID_TWO_FACTOR_CODE}, status=400)
        options = passkeys.registration_options(user)

    return _passkey_options_response(view_name, options)


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='10/h', block=True)
@require_POST
def register_passkey(request):
    """Finish adding a passkey: check what the device created and store it."""
    logger.info("Endpoint register_passkey invoked by User")
    data = _get_json_body(request)
    if not isinstance(data, dict):
        return log_and_return_json("register_passkey", {'error': "Invalid JSON data"}, status=400)

    credential = data.get(Fields.credential)
    name = data.get(Fields.name)
    invalid_fields = []
    if not isinstance(credential, dict):
        invalid_fields.append(Params.credential)
    if name is None:
        name = ""
    # NUL is valid JSON but PostgreSQL cannot store it.
    if not isinstance(name, str) or len(name.strip()) > MAX_PASSKEY_NAME_LENGTH or '\x00' in name:
        invalid_fields.append(Params.name)
    if invalid_fields:
        return log_and_return_json("register_passkey", {'error': f"Invalid fields {invalid_fields}"}, status=400)

    with transaction.atomic():
        # Held from spending the challenge to saving the passkey. The challenge is
        # what shows the owner approved this, and a password change or reset takes
        # it back by deleting it under this same lock; between the two, a passkey
        # approved with the old password would slip through.
        #
        # Refusals return rather than raise, so the spent challenge stays spent.
        user = get_user_model().objects.select_for_update(no_key=True).get(pk=request.user.pk)
        try:
            passkey = passkeys.verify_registration(user, credential)
        except passkeys.PasskeyError as e:
            logger.warning(f"Adding a passkey failed for user_id: {user.id}: {e}")
            return log_and_return_json("register_passkey", {'error': INVALID_PASSKEY}, status=400)
        passkey.name = name.strip() or DEFAULT_PASSKEY_NAME

        # The session may have been revoked since the request was authenticated.
        if not Session.objects.filter(management_user=user, management_token=request.token).exists():
            return log_and_return_json("register_passkey", {'error': "Invalid session"}, status=401)
        if user.passkeys.count() >= MAX_PASSKEYS_PER_USER:
            return log_and_return_json("register_passkey", {'error': PASSKEY_LIMIT_REACHED}, status=400)
        try:
            with transaction.atomic():
                passkey.save(force_insert=True)
        except IntegrityError:
            # credential_id is unique: this exact passkey is already on an account.
            logger.warning(f"Adding a passkey failed: already registered, user_id: {user.id}")
            return log_and_return_json("register_passkey", {'error': INVALID_PASSKEY}, status=400)

    try:
        send_mail(
            "A passkey was added to your account",
            f"Hi {user.username},\n\n"
            f"A passkey named \"{passkey.name}\" was just added to your account. It can be used to sign in "
            "without your password or a two-factor code.\n\n"
            "If this was you, you can ignore this email. If it wasn't, reset your password right away: that "
            "removes every passkey and signs out every device.",
            settings.EMAIL_HOST_USER,
            [user.email],
        )
    except Exception:
        logger.exception("Failed to send new-passkey email for user_id: %s", user.id)

    logger.info(f"Passkey added for user_id: {user.id}")
    return log_and_return_json("register_passkey", {Fields.passkey: _passkey_fields(passkey)}, status=201)


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='30/h', block=True)
@require_POST
def delete_passkey(request, passkey_id):
    """Remove one of the signed-in account's passkeys. The session is enough:
    this only ever takes a way in away, and the password or Google remains."""
    logger.info("Endpoint delete_passkey invoked by User")
    deleted, _ = request.user.passkeys.filter(pk=passkey_id).delete()
    if not deleted:
        return log_and_return_json("delete_passkey", {'error': "No passkey with that identifier"}, status=404)
    logger.info(f"Passkey removed for user_id: {request.user.id}")
    return log_and_return_json("delete_passkey", {'message': "Passkey removed"})


# Higher than the other login limits: the website asks on every visit to its
# login page, to offer passkeys in the username field's autofill.
@ratelimit(key=_get_client_ip, rate='30/m', block=True)
@csrf_exempt
@require_POST
def passkey_login_options(request):
    """Start a passkey sign-in. Says nothing about any account: the device finds
    the passkeys it holds for this site by itself."""
    logger.info("Endpoint passkey_login_options invoked by IP or User")
    return _passkey_options_response("passkey_login_options", passkeys.authentication_options())


@ratelimit(key=_get_client_ip, rate='10/m', block=True)
@csrf_exempt
@require_POST
def login_user_passkey(request):
    """Sign in with a passkey. Ends in the same session as any other login.

    An account with two-factor authentication on is not asked for its code: a
    passkey is already two factors, the device holding it and the face,
    fingerprint or PIN that unlocked it, which verification insists on.
    """
    logger.info("Endpoint login_user_passkey invoked by IP or User")
    data = _get_json_body(request)
    if not isinstance(data, dict):
        return log_and_return_json("login_user_passkey", {'error': "Invalid JSON data"}, status=400)
    origin_error = _reject_untrusted_cookie_origin("login_user_passkey", request, data)
    if origin_error is not None:
        return origin_error

    credential = data.get(Fields.credential)
    ip = _get_client_ip(None, request)
    invalid_fields = []
    if not isinstance(credential, dict) or not isinstance(credential.get('id'), str) or '\x00' in credential['id']:
        invalid_fields.append(Params.credential)
    remember_me = _read_remember_me(data, invalid_fields)
    if invalid_fields:
        return log_and_return_json("login_user_passkey", {'error': f"Invalid fields {invalid_fields}"}, status=400)

    try:
        # Outside the transaction, so a refusal below cannot bring it back.
        challenge = passkeys.spend_authentication_challenge(credential)
        found = Passkey.objects.filter(credential_id=credential['id']).first()
        if found is None:
            raise passkeys.PasskeyError("Unknown passkey")
        with transaction.atomic():
            # The user row first, as everywhere else: a password reset holds it
            # while it removes the passkeys. Held until the session exists, so a
            # reset either removes the passkey before this or the session after
            # it; in between, the session would outlive the reset.
            user = get_user_model().objects.select_for_update(no_key=True).filter(pk=found.user_id).first()
            passkey = Passkey.objects.select_for_update().filter(pk=found.pk).first()
            if user is None or passkey is None:
                raise passkeys.PasskeyError("Passkey was just removed")
            passkey.sign_count = passkeys.verify_authentication(passkey, credential, challenge)
            passkey.last_used_time = timezone.now()
            passkey.save(update_fields=['sign_count', 'last_used_time'])

            if has_active_outright_ban(user):
                logger.warning(f"Passkey login failed: Account banned for user_id: {user.id}")
                return log_and_return_json("login_user_passkey", {'error': ACCOUNT_BANNED}, status=403)
            if not user.email_verified:
                logger.warning(f"Passkey login failed: Email not verified for user_id: {user.id}")
                return log_and_return_json("login_user_passkey", {'error': EMAIL_NOT_VERIFIED}, status=403)

            response = _create_authenticated_session("login_user_passkey", request, user, ip, remember_me,
                                                     use_cookie=_wants_remember_me_cookie(data), notify_device=False)
    except passkeys.PasskeyError as e:
        logger.warning(f"Passkey login failed: {e}")
        return log_and_return_json("login_user_passkey", {'error': INVALID_PASSKEY}, status=400)

    _record_device_and_maybe_notify(user, ip, request=request)
    return response


# =============================================================================
# EMAIL VERIFICATION VIEWS
# =============================================================================

@ratelimit(key=_get_client_ip, rate='10/h', block=True)
@csrf_exempt
@require_POST
def verify_email(request):
    logger.info("Endpoint verify_email invoked by IP or User")
    data = _get_json_body(request)
    if data is None:
        return log_and_return_json("verify_email", {'error': "Invalid JSON data"}, status=400)

    verification_token = data.get(Fields.verification_token)

    _URLSAFE_TOKEN_LEN = 43
    _URLSAFE_TOKEN_CHARS = frozenset('ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-')
    if (not verification_token or not isinstance(verification_token, str)
            or len(verification_token) != _URLSAFE_TOKEN_LEN
            or not all(c in _URLSAFE_TOKEN_CHARS for c in verification_token)):
        return log_and_return_json("verify_email", {'error': f"Invalid fields ['{Params.verification_token}']"},
                                   status=400)

    submitted_hash = hashlib.sha256(verification_token.encode()).hexdigest()

    # The token is looked up by its hash rather than paired with a username, so
    # the emailed link works on its own. Guessing a 256-bit token is infeasible,
    # and the endpoint is IP rate-limited on top.
    with transaction.atomic():
        user = get_user_model().objects.select_for_update().filter(
            email_verification_token=submitted_hash).first()
        if (user is None or user.email_verification_token_expires is None
                or timezone.now() > user.email_verification_token_expires):
            logger.warning("Email verification failed: Invalid or expired token")
            return log_and_return_json("verify_email", {'error': "Invalid or expired verification token"}, status=400)

        user.email_verified = True
        user.email_verification_token = None
        user.email_verification_token_expires = None
        user.save(update_fields=['email_verified', 'email_verification_token', 'email_verification_token_expires'])
        sessions.drop_unverified_logins(user)

    logger.info(f"Email verification successful for user_id: {user.id}")
    return log_and_return_json("verify_email", {'message': 'Email verified'})


@ratelimit(key=_get_client_ip, rate='3/h', block=True)
@csrf_exempt
@require_POST
def resend_verification_email(request):
    logger.info("Endpoint resend_verification_email invoked by IP or User")
    data = _get_json_body(request)
    if data is None:
        return log_and_return_json("resend_verification_email", {'error': "Invalid JSON data"}, status=400)

    username_or_email = data.get(Fields.username_or_email)
    if not username_or_email or (
            not is_valid_pattern(username_or_email, Patterns.username) and
            not is_valid_pattern(username_or_email, Patterns.email)):
        return log_and_return_json("resend_verification_email",
                                   {'error': f"Invalid fields ['{Params.username_or_email}']"}, status=400)

    user = get_user_with_username_or_email(username_or_email)
    if user is None:
        logger.warning("Resend verification failed: No user with that username or email")
        return log_and_return_json("resend_verification_email",
                                   {'error': "No user with that username or email"}, status=400)

    if user.email_verified:
        logger.warning(f"Resend verification failed: Email already verified for user_id: {user.id}")
        return log_and_return_json("resend_verification_email", {'error': "Email already verified"}, status=400)

    token = _issue_email_verification_token(user)
    try:
        send_mail(
            "Verify your email for Vibes",
            f"Hi {user.username},\n\nPlease verify your email address by clicking the link below:\n\n"
            f"{_email_verification_link(token)}\n\n"
            f"The link expires in {EMAIL_VERIFICATION_TOKEN_HOURS} hours.\n\n"
            "If you didn't request this, ignore this email — without "
            "verification the account stays unusable.",
            settings.EMAIL_HOST_USER,
            [user.email],
        )
    except Exception:
        logger.exception("Failed to send verification email for user: %s", user.id)
    logger.info(f"Resent verification email for user_id: {user.id}")
    return log_and_return_json("resend_verification_email", {'message': 'Verification email sent'})


# =============================================================================
# PASSWORD RESET VIEWS
# =============================================================================

@ratelimit(key=_get_client_ip, rate='3/h', block=True)
@csrf_exempt
@require_POST
def request_reset(request):
    logger.info("Endpoint request_reset invoked by IP or User")
    data = _get_json_body(request)
    if data is None:
        return log_and_return_json("request_reset", {'error': "Invalid JSON data"}, status=400)

    username_or_email = data.get(Fields.username_or_email)

    if not username_or_email or (
            not is_valid_pattern(username_or_email, Patterns.username) and not is_valid_pattern(username_or_email,
                                                                                                    Patterns.email)):
        return log_and_return_json("request_reset", {'error': f"Invalid fields {Fields.username_or_email}"}, status=400)

    user = get_user_with_username_or_email(username_or_email)
    if user is not None:
        token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token.encode()).hexdigest()

        # The code is stored and addressed from a freshly locked row, the lock
        # confirming an email change also takes (issue #594): a reset in flight
        # can't write a code meant for the old mailbox after that change voided
        # reset codes, and the mail goes to whichever address the account holds
        # once the code is saved.
        with transaction.atomic():
            user = get_user_model().objects.select_for_update(no_key=True).get(pk=user.pk)
            user.verification_token = token_hash
            user.verification_token_expires = timezone.now() + timedelta(hours=1)
            user.reset_token = None
            user.reset_token_expires = None
            user.verification_failed_attempts = 0
            user.verification_lockout_until = None
            user.save(update_fields=['verification_token', 'verification_token_expires', 'reset_token', 'reset_token_expires', 'verification_failed_attempts', 'verification_lockout_until'])

        send_mail(
            "Password Reset",
            f"Your password reset verification token is:\n\n{token}\n\nEnter this in the app to proceed. It expires in 1 hour.",
            settings.EMAIL_HOST_USER,
            [user.email],
        )
        logger.info(f"Password reset request successful for user_id: {user.id}")
        return log_and_return_json("request_reset", {'message': 'Reset email sent'})
    else:
        logger.warning("Password reset request failed: No user with that username or email")
        return log_and_return_json("request_reset", {'error': "No user with that username or email"}, status=400)


@ratelimit(key=_get_client_ip, rate='10/h', block=True)
@csrf_exempt
@require_POST
def verify_reset(request):
    logger.info("Endpoint verify_reset invoked by IP or User")
    data = _get_json_body(request)
    if data is None:
        return log_and_return_json("verify_reset", {'error': "Invalid JSON data"}, status=400)

    username_or_email = data.get(Fields.username_or_email)
    verification_token = data.get(Fields.verification_token)

    invalid_fields = []
    if not username_or_email or (
            not is_valid_pattern(username_or_email, Patterns.username) and
            not is_valid_pattern(username_or_email, Patterns.email)):
        invalid_fields.append(Params.username_or_email)
    _URLSAFE_TOKEN_LEN = 43
    _URLSAFE_TOKEN_CHARS = frozenset('ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-')
    if (not verification_token or not isinstance(verification_token, str)
            or len(verification_token) != _URLSAFE_TOKEN_LEN
            or not all(c in _URLSAFE_TOKEN_CHARS for c in verification_token)):
        invalid_fields.append(Params.verification_token)

    if len(invalid_fields) > 0:
        return log_and_return_json("verify_reset", {'error': f"Invalid fields {invalid_fields}"}, status=400)

    submitted_hash = hashlib.sha256(verification_token.encode()).hexdigest()

    user = get_user_with_username_or_email(username_or_email)
    if user is None:
        logger.warning("Password reset verification failed: No user with that username or email")
        return log_and_return_json("verify_reset", {'error': "No user with that username or email"}, status=400)

    # Fast-path lockout check before acquiring the row lock
    if user.verification_lockout_until and timezone.now() < user.verification_lockout_until:
        logger.warning(f"Password reset verification locked out for user_id: {user.id}")
        return log_and_return_json("verify_reset", {
            'error': "Too many failed attempts. Try again later."
        }, status=429)

    try:
        with transaction.atomic():
            user = get_user_model().objects.select_for_update().get(pk=user.pk)

            # Re-check lockout inside the atomic block to guard against races
            if user.verification_lockout_until and timezone.now() < user.verification_lockout_until:
                logger.warning(f"Password reset verification locked out for user_id: {user.id}")
                return log_and_return_json("verify_reset", {
                    'error': "Too many failed attempts. Try again later."
                }, status=429)

            if (user.verification_token and
                    secrets.compare_digest(user.verification_token, submitted_hash) and
                    user.verification_token_expires is not None and
                    timezone.now() <= user.verification_token_expires):
                reset_token = secrets.token_hex(32)
                user.verification_token = None
                user.verification_token_expires = None
                user.reset_token = hashlib.sha256(reset_token.encode()).hexdigest()
                user.reset_token_expires = timezone.now() + timedelta(minutes=15)
                user.verification_failed_attempts = 0
                user.verification_lockout_until = None
                user.save(update_fields=['verification_token', 'verification_token_expires', 'reset_token', 'reset_token_expires', 'verification_failed_attempts', 'verification_lockout_until'])
                logger.info(f"Password reset verification successful for user_id: {user.id}")
                response = log_and_return_json("verify_reset", {'message': 'Verification successful', 'reset_token': reset_token})
                response['Cache-Control'] = 'no-store'
                return response
            else:
                user.verification_failed_attempts += 1
                if user.verification_failed_attempts >= VERIFY_RESET_MAX_ATTEMPTS:
                    user.verification_lockout_until = timezone.now() + timedelta(minutes=VERIFY_RESET_LOCKOUT_MINUTES)
                    user.verification_failed_attempts = 0
                    user.save(update_fields=['verification_failed_attempts', 'verification_lockout_until'])
                    logger.warning(
                        f"Password reset verification locked out after {VERIFY_RESET_MAX_ATTEMPTS} "
                        f"attempts for user_id: {user.id}"
                    )
                    return log_and_return_json("verify_reset", {
                        'error': "Too many failed attempts. Try again later."
                    }, status=429)
                user.save(update_fields=['verification_failed_attempts'])
                logger.warning(f"Password reset verification failed for user_id: {user.id}")
                return log_and_return_json("verify_reset", {'error': "Invalid or expired verification token"}, status=400)
    except get_user_model().DoesNotExist:
        logger.warning("Password reset verification failed: No user with that username or email")
        return log_and_return_json("verify_reset", {'error': "No user with that username or email"}, status=400)


@ratelimit(key=_get_client_ip, rate='10/h', block=True)
@csrf_exempt
@require_POST
def reset_password(request):
    logger.info("Endpoint reset_password invoked by IP or User")
    data = _get_json_body(request)
    if data is None:
        return log_and_return_json("reset_password", {'error': "Invalid JSON data"}, status=400)

    username = data.get(Fields.username)
    email = data.get(Fields.email)
    password = data.get(Fields.password)
    reset_token = data.get(Fields.reset_token)

    invalid_fields = []
    if not username or not is_valid_pattern(username, Patterns.username):
        invalid_fields.append(Params.username)
    if not email or not is_valid_pattern(email, Patterns.email):
        invalid_fields.append(Params.email)
    if not password or not is_valid_pattern(password, Patterns.password):
        invalid_fields.append(Params.password)
    _HEX_TOKEN_LEN = 64
    if (not reset_token or not isinstance(reset_token, str)
            or len(reset_token) != _HEX_TOKEN_LEN
            or not all(c in '0123456789abcdef' for c in reset_token)):
        invalid_fields.append(Params.reset_token)

    if len(invalid_fields) > 0:
        return log_and_return_json("reset_password", {'error': f"Invalid fields {invalid_fields}"}, status=400)

    submitted_digest = hashlib.sha256(reset_token.encode()).hexdigest()

    try:
        with transaction.atomic():
            user = get_user_model().objects.select_for_update().get(username=username, email=email)

            if not user.reset_token or not secrets.compare_digest(user.reset_token, submitted_digest):
                logger.warning(f"Password reset failed: Invalid reset token for user_id: {user.id}")
                return log_and_return_json("reset_password", {'error': "Invalid reset token"}, status=400)

            if user.reset_token_expires is None or timezone.now() > user.reset_token_expires:
                logger.warning(f"Password reset failed: Expired reset token for user_id: {user.id}")
                return log_and_return_json("reset_password", {'error': "Reset token has expired"}, status=400)

            user.set_password(password)
            user.reset_token = None
            user.reset_token_expires = None
            # A reset is account recovery: an email change someone requested
            # before it (issue #594) must not survive it.
            user.pending_email = None
            user.pending_email_token = None
            user.pending_email_token_expires = None
            user.save(update_fields=['password', 'reset_token', 'reset_token_expires',
                                     'pending_email', 'pending_email_token', 'pending_email_token_expires'])
            Session.objects.filter(management_user=user).delete()
            LoginCookie.objects.filter(cookie_user=user).delete()
            # Resetting the password is what the security emails tell someone to
            # do about an intruder, so a passkey the intruder added has to go
            # too. We can't tell which one that is, so all of them do.
            user.passkeys.all().delete()
            user.passkey_challenges.all().delete()
    except get_user_model().DoesNotExist:
        logger.warning("Password reset failed: No user with that username or email")
        return log_and_return_json("reset_password", {'error': "No user with that username or email"}, status=400)

    logger.info(f"Password reset successful for user_id: {user.id}, username: {user.username}")
    return log_and_return_json("reset_password", {'message': 'Password reset successfully'})


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='10/h', block=True)
@require_POST
def change_password(request):
    """Change the signed-in account's password from the Settings menu
    (issue #197). Requires the current password as well as the session, so a
    stolen session alone cannot lock the real owner out. On success every
    *other* session and all remember-me cookies are invalidated (a password
    change should evict other devices), while the caller's current session is
    preserved so they are not logged out of the device they just used."""
    logger.info("Endpoint change_password invoked by IP or User")
    data = _get_json_body(request)
    if data is None:
        return log_and_return_json("change_password", {'error': "Invalid JSON data"}, status=400)

    current_password = data.get(Fields.password)
    new_password = data.get(Fields.new_password)

    invalid_fields = []
    # isinstance matters here: is_valid_pattern coerces with str(), so a JSON
    # number would satisfy the regex and then blow up inside check_password —
    # a 500 where this should be a plain 400. Matches disable_totp. The current
    # password is validated with the lax login pattern (it only has to match an
    # already-stored hash), while the new one must satisfy the full strength
    # policy used at registration.
    if not current_password or not isinstance(current_password, str) \
            or not is_valid_pattern(current_password, Patterns.login_password):
        invalid_fields.append(Params.password)
    if not new_password or not isinstance(new_password, str) \
            or not is_valid_pattern(new_password, Patterns.password):
        invalid_fields.append(Params.new_password)
    if len(invalid_fields) > 0:
        return log_and_return_json("change_password", {'error': f"Invalid fields {invalid_fields}"}, status=400)

    # Lock the user row so the password check and update can't race a concurrent
    # change, and so the new hash is written against the row we validated.
    with transaction.atomic():
        user = get_user_model().objects.select_for_update().get(pk=request.user.pk)

        if not check_password(current_password, user.password):
            logger.warning(f"Password change failed: Current password was not correct for user_id: {user.id}")
            return log_and_return_json("change_password", {'error': "Invalid password"}, status=400)

        if check_password(new_password, user.password):
            return log_and_return_json(
                "change_password",
                {'error': "New password must be different from the current password"},
                status=400,
            )

        user.set_password(new_password)
        # A pending email change (issue #594) was authorized by the old
        # password; whoever asked for it must not be able to finish it now.
        user.pending_email = None
        user.pending_email_token = None
        user.pending_email_token_expires = None
        user.save(update_fields=['password', 'pending_email', 'pending_email_token', 'pending_email_token_expires'])
        # Evict other devices but keep the session that made this request, so the
        # caller isn't logged out of the device they just changed the password on.
        Session.objects.filter(management_user=user).exclude(management_token=request.token).delete()
        LoginCookie.objects.filter(cookie_user=user).delete()
        # Likewise a passkey that is half way through being added. Finished ones
        # stay: the owner can see and remove those in Settings.
        user.passkey_challenges.all().delete()

    logger.info(f"Password change successful for user_id: {user.id}, username: {user.username}")
    return log_and_return_json("change_password", {'message': 'Password changed successfully'})


# =============================================================================
# USERNAME AND EMAIL CHANGE VIEWS (issue #594)
# =============================================================================

def _next_username_change_time(user, now=None):
    """When `user` may rename again, or None if they may rename now."""
    if user.username_changed_time is None:
        return None
    allowed_at = user.username_changed_time + timedelta(days=USERNAME_CHANGE_COOLDOWN_DAYS)
    return allowed_at if allowed_at > (now or timezone.now()) else None


def _former_username_fields(user):
    """The name `user` gave up whose hold is still running, with its expiry
    (issue #594) — read from the hold itself, so a client that missed a rename
    elsewhere learns which name is actually reserved rather than pairing an
    expiry with whatever name it had cached. Both None when there is no live
    hold. The cooldown equals the hold, so at most one is ever running."""
    hold = UsernameHold.objects.filter(user=user, expires__gt=timezone.now()).order_by('-expires').first()
    return {
        Fields.former_username: hold.username if hold else None,
        Fields.former_username_held_until: hold.expires if hold else None,
    }


def _username_too_soon_response(endpoint, allowed_at):
    return log_and_return_json(endpoint, {
        'error': USERNAME_CHANGE_TOO_SOON,
        Fields.next_username_change_time: allowed_at,
    }, status=400)


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='10/h', block=True)
@require_POST
def change_username(request):
    """Rename the signed-in account (issue #594).

    The new name passes the same checks as one chosen at registration — the
    username pattern, nobody else holding it, and the positivity classifier
    (a rejection is not appealable: pick another). An account may rename once
    per USERNAME_CHANGE_COOLDOWN_DAYS. The name given up is held for its former
    owner for USERNAME_HOLD_DAYS (see UsernameHold), during which nobody else can
    take it and profile routes still resolve it to this account.

    Every relation points at the user's id, not its name, so nothing else needs
    rewriting. A rename does change the profile under report review, so it
    releases a decided review exactly like a new bio does.

    No password is asked for: a username is a public handle, not a credential,
    and the cooldown caps what a stolen session could do with it.
    """
    logger.info("Endpoint change_username invoked by IP or User")
    data = _get_json_body(request)
    if data is None:
        return log_and_return_json("change_username", {'error': "Invalid JSON data"}, status=400)

    new_username = data.get(Fields.username)
    if not new_username or not isinstance(new_username, str) \
            or not is_valid_pattern(new_username, Patterns.username):
        return log_and_return_json("change_username", {'error': f"Invalid fields ['{Params.username}']"},
                                   status=400)

    user = request.user
    if new_username == user.username:
        return log_and_return_json("change_username", {
            'error': "New username must be different from the current one"}, status=400)

    # Cheap checks first, so a refused rename never pays for a classification.
    # Both are repeated under the row lock below.
    allowed_at = _next_username_change_time(user)
    if allowed_at is not None:
        logger.warning(f"Username change refused: cooldown has not elapsed for user_id: {user.id}")
        return _username_too_soon_response("change_username", allowed_at)
    if get_user_with_username(new_username) is not None \
            or is_username_held_for_someone_else(new_username, user):
        return log_and_return_json("change_username", {'error': USERNAME_TAKEN}, status=400)

    username_result = text_classifier_class.is_text_positive(new_username)
    if not username_result:
        logger.warning(f"Username change refused: username not positive for user_id: {user.id}")
        return log_and_return_json("change_username", {
            'error': f"Username is not positive because it {username_result.public_reason()}.",
            Fields.reason_code: username_result.public_reason_code(),
            Fields.appealable: False,
        }, status=400)

    now = timezone.now()
    with transaction.atomic():
        # The user's row is the content row of any report review of this
        # account (issue #602), so it is locked through the moderation protocol
        # before the review it may release. The fresh read is also what makes
        # the cooldown hold against two renames racing each other.
        locked = moderation.lock_reviewed_content(account=user)
        allowed_at = _next_username_change_time(locked, now)
        if allowed_at is not None:
            return _username_too_soon_response("change_username", allowed_at)
        if is_username_held_for_someone_else(new_username, locked):
            return log_and_return_json("change_username", {'error': USERNAME_TAKEN}, status=400)

        old_username = locked.username
        locked.username = new_username
        locked.username_changed_time = now
        try:
            # The unique constraint is what really decides between two accounts
            # racing for the same name; the savepoint keeps the loser's failure
            # from poisoning this transaction.
            with transaction.atomic():
                locked.save(update_fields=['username', 'username_changed_time'])
                if _taken_name_is_held(new_username, locked):
                    raise IntegrityError("username is held")
        except IntegrityError:
            logger.warning(f"Username change refused: name was taken concurrently for user_id: {locked.id}")
            return log_and_return_json("change_username", {'error': USERNAME_TAKEN}, status=400)

        # Expired holds are dead weight everywhere; sweep them while we're here.
        UsernameHold.objects.filter(expires__lte=now).delete()
        # Taking back a name this account held is just ending its hold.
        UsernameHold.objects.filter(username=new_username, user=locked).delete()
        UsernameHold.objects.update_or_create(
            username=old_username,
            defaults={'user': locked, 'expires': now + timedelta(days=USERNAME_HOLD_DAYS)},
        )
        moderation.profile_content_changed(locked)

    logger.info(f"Username changed for user_id: {locked.id}")
    return log_and_return_json("change_username", {
        Fields.username: locked.username,
        Fields.next_username_change_time: _next_username_change_time(locked),
        **_former_username_fields(locked),
        'message': "Your username has been changed.",
    })


def _email_change_link(token):
    return f"{settings.FRONTEND_BASE_URL}/verify-email-change?token={token}"


def _google_reauthentication_claims(data):
    """The verified claims of the Google ID token a Google-only account offers
    as proof for an email change or a new passkey, or None if there is no valid
    one. Verified before the row lock (it is a network call); compared with the
    locked row in _reauthentication_holds."""
    raw_token = data.get(Fields.id_token)
    if not raw_token or not isinstance(raw_token, str) \
            or not is_valid_pattern(raw_token, Patterns.google_id_token):
        return None
    try:
        return verify_google_id_token(raw_token)
    except GoogleTokenError:
        logger.warning("Re-authentication: Google ID token did not verify")
        return None


def _reauthentication_holds(locked, data, google_claims):
    """Whether the caller proved they own `locked` (issue #594), judged against
    the freshly locked row rather than the snapshot loaded at authentication, so
    a password changed or reset in between invalidates the old one.

    The email is where password resets go, so a stolen session alone must not be
    able to redirect it — the same reasoning as change_password. Adding a passkey
    (issue #694) is a new way in for good, so it asks for the same. An account with
    a password re-enters it. A Google-only account has none, so it presents a
    fresh Google ID token, which must be for the Google account already linked
    to it: a token for any other Google account proves nothing about this one.
    """
    if locked.has_usable_password():
        password = data.get(Fields.password)
        return bool(password) and isinstance(password, str) \
            and is_valid_pattern(password, Patterns.login_password) \
            and check_password(password, locked.password)
    return google_claims is not None and bool(locked.google_sub) \
        and google_claims['sub'] == locked.google_sub


def _email_held_by_another_account(email, user):
    # Case-insensitive, unlike registration's exact match: addresses differing
    # only in case are one mailbox, and two accounts holding it is what makes
    # Google sign-in refuse with google_email_ambiguous. A change must never
    # create that situation.
    return get_user_model().objects.filter(email__iexact=email).exclude(pk=user.pk).exists()


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='5/h', block=True)
@require_POST
def request_email_change(request):
    """Ask to move the signed-in account to a new email address (issue #594).

    Nothing changes yet: the new address is stored as pending and sent a
    confirmation link, and only following it (confirm_email_change) swaps it in.
    Until then the current address keeps working for login, password reset and
    every notice. Requesting again replaces the pending address and its link.
    """
    logger.info("Endpoint request_email_change invoked by IP or User")
    data = _get_json_body(request)
    if data is None:
        return log_and_return_json("request_email_change", {'error': "Invalid JSON data"}, status=400)

    new_email = data.get(Fields.email)
    # 254 is the email column's max_length; Patterns.email does not bound it.
    if not new_email or not isinstance(new_email, str) or len(new_email) > 254 \
            or not is_valid_pattern(new_email, Patterns.email):
        return log_and_return_json("request_email_change", {'error': f"Invalid fields ['{Params.email}']"},
                                   status=400)

    google_claims = None
    if not request.user.has_usable_password():
        if not is_google_sign_in_configured():
            return log_and_return_json("request_email_change", {'error': GOOGLE_SIGN_IN_UNAVAILABLE}, status=503)
        google_claims = _google_reauthentication_claims(data)

    token = secrets.token_urlsafe(32)
    with transaction.atomic():
        locked = get_user_model().objects.select_for_update(no_key=True).get(pk=request.user.pk)
        # A password change or reset can land between authentication and this
        # lock and revoke the session making the request; it must not then go on
        # to redirect the account's email.
        if not Session.objects.filter(management_user=locked, management_token=request.token).exists():
            logger.warning(f"Email change refused: session revoked mid-request for user_id: {locked.id}")
            return log_and_return_json("request_email_change", {'error': "Invalid session"}, status=401)
        if not _reauthentication_holds(locked, data, google_claims):
            logger.warning(f"Email change refused: re-authentication failed for user_id: {locked.id}")
            return log_and_return_json("request_email_change", {'error': REAUTHENTICATION_REQUIRED}, status=400)

        if new_email.lower() == (locked.email or "").lower():
            return log_and_return_json("request_email_change", {
                'error': "New email must be different from the current one"}, status=400)
        if _email_held_by_another_account(new_email, locked):
            logger.warning(f"Email change refused: address already in use, user_id: {locked.id}")
            return log_and_return_json("request_email_change", {'error': EMAIL_IN_USE}, status=400)

        locked.pending_email = new_email
        locked.pending_email_token = hashlib.sha256(token.encode()).hexdigest()
        locked.pending_email_token_expires = timezone.now() + timedelta(hours=EMAIL_CHANGE_TOKEN_HOURS)
        locked.save(update_fields=['pending_email', 'pending_email_token', 'pending_email_token_expires'])

    try:
        send_mail(
            "Confirm your new email for Good Vibes Only",
            f"Hi {locked.username},\n\nYou asked to change the email address on your account to this one. "
            "Confirm it by clicking the link below:\n\n"
            f"{_email_change_link(token)}\n\n"
            f"The link expires in {EMAIL_CHANGE_TOKEN_HOURS} hours. Until you confirm, your account keeps "
            "using your current address.\n\n"
            "If you didn't ask for this, ignore this email — nothing changes unless the link is followed.",
            settings.EMAIL_HOST_USER,
            [new_email],
        )
    except Exception:
        logger.exception("Failed to send email-change confirmation for user_id: %s", locked.id)

    logger.info(f"Email change requested for user_id: {locked.id}")
    return log_and_return_json("request_email_change", {
        Fields.pending_email: new_email,
        'message': "Check your new inbox for a link to confirm the change.",
    })


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='20/h', block=True)
@require_POST
def cancel_email_change(request):
    """Withdraw a pending email change; its link stops working (issue #594)."""
    logger.info("Endpoint cancel_email_change invoked by IP or User")
    with transaction.atomic():
        locked = get_user_model().objects.select_for_update(no_key=True).get(pk=request.user.pk)
        locked.pending_email = None
        locked.pending_email_token = None
        locked.pending_email_token_expires = None
        locked.save(update_fields=['pending_email', 'pending_email_token', 'pending_email_token_expires'])
    logger.info(f"Email change cancelled for user_id: {locked.id}")
    return log_and_return_json("cancel_email_change", {'message': "Email change cancelled"})


@ratelimit(key=_get_client_ip, rate='10/h', block=True)
@csrf_exempt
@require_POST
def confirm_email_change(request):
    """Follow the link sent to a requested new address and make it the
    account's email (issue #594).

    Like verify_email it needs no session — the link may well be opened on
    another device — and the token alone identifies the account. On success
    the old address is told about the change, so an owner whose account was
    taken over hears about it at the address they still control. A
    password-reset link already mailed to the old address stops working.
    """
    logger.info("Endpoint confirm_email_change invoked by IP or User")
    data = _get_json_body(request)
    if data is None:
        return log_and_return_json("confirm_email_change", {'error': "Invalid JSON data"}, status=400)

    token = data.get(Fields.verification_token)
    _URLSAFE_TOKEN_LEN = 43
    _URLSAFE_TOKEN_CHARS = frozenset('ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-')
    if (not token or not isinstance(token, str) or len(token) != _URLSAFE_TOKEN_LEN
            or not all(c in _URLSAFE_TOKEN_CHARS for c in token)):
        return log_and_return_json("confirm_email_change",
                                   {'error': f"Invalid fields ['{Params.verification_token}']"}, status=400)

    submitted_hash = hashlib.sha256(token.encode()).hexdigest()
    with transaction.atomic():
        user = get_user_model().objects.select_for_update(no_key=True).filter(
            pending_email_token=submitted_hash).first()
        if (user is None or not user.pending_email or user.pending_email_token_expires is None
                or timezone.now() > user.pending_email_token_expires):
            logger.warning("Email change confirmation failed: Invalid or expired token")
            return log_and_return_json("confirm_email_change",
                                       {'error': "Invalid or expired verification token"}, status=400)

        new_email = user.pending_email
        # Checked again, under the address lock: another account may have taken
        # the address since the request — including another confirmation racing
        # this one. This one can then never succeed, so it is cleared.
        _lock_email_address(new_email)
        if _email_held_by_another_account(new_email, user):
            user.pending_email = None
            user.pending_email_token = None
            user.pending_email_token_expires = None
            user.save(update_fields=['pending_email', 'pending_email_token', 'pending_email_token_expires'])
            logger.warning(f"Email change confirmation failed: address taken since the request, user_id: {user.id}")
            return log_and_return_json("confirm_email_change", {'error': EMAIL_IN_USE}, status=400)

        old_email = user.email
        user.email = new_email
        user.pending_email = None
        user.pending_email_token = None
        user.pending_email_token_expires = None
        # Following the link proves the new mailbox, the same proof verify_email
        # takes.
        user.email_verified = True
        user.email_verification_token = None
        user.email_verification_token_expires = None
        # Both stages of a password reset went to the old address — the emailed
        # code (verification_token) and the reset token it is exchanged for —
        # and that mailbox no longer names the account, so neither may keep
        # working.
        user.verification_token = None
        user.verification_token_expires = None
        user.reset_token = None
        user.reset_token_expires = None
        user.save(update_fields=[
            'email', 'pending_email', 'pending_email_token', 'pending_email_token_expires',
            'email_verified', 'email_verification_token', 'email_verification_token_expires',
            'verification_token', 'verification_token_expires', 'reset_token', 'reset_token_expires',
        ])

    if old_email:
        try:
            send_mail(
                "Your Good Vibes Only email was changed",
                f"Hi {user.username},\n\nThe email address on your account was just changed, so we'll "
                "use the new address from now on and this one won't get account emails any more.\n\n"
                "If you didn't make this change, reply to this email right away so we can help.",
                settings.EMAIL_HOST_USER,
                [old_email],
            )
        except Exception:
            logger.exception("Failed to send email-changed notice for user_id: %s", user.id)

    logger.info(f"Email change confirmed for user_id: {user.id}")
    return log_and_return_json("confirm_email_change", {'message': 'Email changed'})


# =============================================================================
# POST VIEWS
# =============================================================================

@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='20/h', block=True)
@require_POST
def create_upload_url(request):
    """Issue a short-lived presigned S3 PUT URL for a new post image.

    The backend generates the object key under the authenticated user's
    `{user_id}/` prefix, so key ownership is enforced server-side and clients
    need no AWS credentials of their own (the Cognito guest-role upload path
    allowed anonymous writes to the whole bucket — issue #310). The rate is
    double make_post's 10/h so a failed upload can be retried without burning
    a post slot.
    """
    logger.info("Endpoint create_upload_url invoked by IP or User")
    key = f"{request.user.id}/{uuid.uuid4()}.jpeg"
    upload_url, image_url = generate_presigned_upload(key)
    if not upload_url:
        return log_and_return_json("create_upload_url", {'error': "Could not create an upload URL"}, status=503)
    return log_and_return_json("create_upload_url", {
        Fields.upload_url: upload_url,
        Fields.image_url: image_url,
    })


@api_login_required
@ratelimit(key='user', rate='60/m', block=True)
@require_GET
def get_uncompressed_quota(request):
    """How many uncompressed image slots the caller holds and may hold, and how
    large one may be (issue #651)."""
    logger.info("Endpoint get_uncompressed_quota invoked by IP or User")
    return log_and_return_json("get_uncompressed_quota", {
        Fields.uncompressed_images_used: uncompressed_images_used(request.user),
        Fields.uncompressed_image_limit: request.user.uncompressed_image_limit,
        Fields.max_uncompressed_image_bytes: MAX_UNCOMPRESSED_IMAGE_BYTES,
    })


def _is_valid_caption(caption):
    """Whether `caption` passes the character rules a post caption must meet,
    on create and on edit alike. Length is checked separately so it can carry
    its own error message."""
    return (bool(caption)
            and isinstance(caption, str)
            and ";" not in caption
            and is_valid_pattern(caption, Patterns.alphanumeric_with_special_chars))


def _is_valid_comment_text(comment_text):
    """The comment/reply counterpart of _is_valid_caption."""
    return (bool(comment_text)
            and isinstance(comment_text, str)
            and ";" not in comment_text
            and is_valid_pattern(comment_text, Patterns.alphanumeric_with_special_chars))


def _under_open_review(content):
    """Whether a report review of this post or comment is still being worked
    (issue #467): queued for the automated re-review, or waiting on a human
    moderator. Edits are refused meanwhile (issue #462) — the reviewer has to
    judge what was reported, not whatever the author swapped in afterward."""
    return content.reviews.filter(status__in=(REVIEW_STATUS_PENDING, REVIEW_STATUS_ESCALATED)).exists()


def _review_decided(content):
    """Whether a moderator has already decided this content's report review
    (hidden or dismissed — the terminal statuses). A decision is final for the
    text it was made about: further reports change nothing (see
    moderation.advance_review). Replacing the text would carry that immunity
    over to words nobody reviewed, so text edits are refused once a decision
    exists (issue #462); a comment's formatting-only change keeps the text the
    decision covered and stays allowed. The review row is left as it is, for
    the audit trail."""
    return content.reviews.filter(status__in=TERMINAL_REVIEW_STATUSES).exists()


def _rejected_edit_response(view_name, what, text_result):
    """The 400 for an edit the classifier turned down (issue #462). Unlike a
    rejected new comment, nothing is created hidden: the original stays exactly
    as it was, so there is nothing to appeal — the author can just try other
    wording."""
    return log_and_return_json(view_name, {
        'error': f"Your edit was not saved because your {what} {text_result.public_reason()}. "
                 f"Your original {what} is unchanged.",
        Fields.reason_code: text_result.public_reason_code(),
        Fields.appealable: False,
    }, status=400)


def _uncompressed_limit_response(user):
    return log_and_return_json("make_post", {
        'error': f"{_uncompressed_limit_message(user)} "
                 "Delete one to free it up, or share this photo compressed."}, status=400)


def _uncompressed_limit_message(user):
    return f"You are already using all {user.uncompressed_image_limit} of your uncompressed photos."


def _is_own_upload_url(image_url, user):
    """Whether `image_url` is an object in our own bucket under this user's
    prefix (clients upload to `{user_id}/...`). Anything else would let the
    classifier fetch and the URL signing run on objects we do not own."""
    return (is_valid_pattern(image_url, Patterns.image_url)
            and is_source_bucket_url(image_url)
            and image_url_to_key(image_url).startswith(f"{user.id}/"))


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='10/h', block=True)
@require_POST
def make_post(request):
    logger.info("Endpoint make_post invoked by IP or User")
    # user is on request.user
    data = _get_json_body(request)
    if data is None:
        return log_and_return_json("make_post", {'error': "Invalid JSON data"}, status=400)

    # The image is optional (#307): missing, null, and "" all mean a text-only
    # post. A provided image must still pass pattern and user-scoping checks.
    raw_image_url = data.get(Fields.image_url)
    
    invalid_fields = []
    
    if raw_image_url in (None, ""):
        image_url = None
    elif not isinstance(raw_image_url, str):
        image_url = None
        invalid_fields.append(Params.image)
    else:
        # Strip any query/fragment first (e.g. a client that sends the presigned
        # PUT URL by mistake) so the signing params (X-Amz-*) are never
        # validated, stored, or later echoed back to clients — only the
        # canonical object URL is. Mirrors set_profile_photo.
        image_url = strip_query_and_fragment(raw_image_url)
        if not image_url:
            # A non-empty value that is nothing but a query/fragment is a
            # provided-but-invalid image, not a text-only post — reject it.
            image_url = None
            invalid_fields.append(Params.image)
    
    caption = data.get(Fields.caption)

    # Optional whole-caption font + whole-tile background color (issue #318).
    caption_font, background_color, style_invalid = _normalize_caption_style(data)
    invalid_fields.extend(style_invalid)

    if image_url:
        if not _is_own_upload_url(image_url, request.user):
            invalid_fields.append(Params.image)
    if not _is_valid_caption(caption):
        invalid_fields.append(Params.caption)

    # Who may see the post (issue #392). Absent/null/"" keep the historical
    # public default, so older clients that never send it are unaffected.
    audience, audience_valid = _normalize_audience(data)
    if not audience_valid:
        invalid_fields.append(Fields.audience)

    # Whether the author is disabling comments up front (issue #492).
    # Absent/null keeps the historical default of comments allowed.
    raw_comments_disabled = data.get(Fields.comments_disabled)
    if raw_comments_disabled is None:
        comments_disabled = False
    elif isinstance(raw_comments_disabled, bool):
        comments_disabled = raw_comments_disabled
    else:
        comments_disabled = False
        invalid_fields.append(Params.comments_disabled)

    # Whether the uploaded photo is an uncompressed original (issue #651), and
    # the hash of that original. Both are absent from older clients, and neither
    # means anything without an image.
    uncompressed = data.get(Fields.uncompressed)
    if uncompressed is None:
        uncompressed = False
    elif not isinstance(uncompressed, bool) or (uncompressed and image_url is None):
        invalid_fields.append(Params.uncompressed)
    image_sha256 = data.get(Fields.image_sha256)
    if image_sha256 is not None and (image_url is None or not is_valid_sha256(image_sha256)):
        invalid_fields.append(Params.image_sha256)

    if len(invalid_fields) > 0:
        logger.warning(f"Make post failed: Invalid fields {invalid_fields} for user_id: {request.user.id}")
        return log_and_return_json("make_post", {'error': f"Invalid fields {invalid_fields}"}, status=400)

    if len(caption) > MAX_CAPTION_LENGTH:
        logger.warning(f"Make post failed: Caption too long ({len(caption)} chars) for user_id: {request.user.id}")
        return log_and_return_json("make_post", {'error': f"Caption exceeds maximum length of {MAX_CAPTION_LENGTH} characters"}, status=400)

    # The AI cascades no longer run on the request path (issue #282): only this
    # cheap local pre-filter does. A blatant hit keeps the old synchronous UX —
    # rejected immediately, final, post never created, uploaded image cleaned
    # up — and everything subtler goes through the async review below.
    prefilter_result = prefilter_text(caption)
    if not prefilter_result:
        logger.warning(f"Make post failed: Caption failed the pre-filter (final) for user_id: {request.user.id}")
        if image_url:
            delete_image(image_url)
        return log_and_return_json("make_post", {
            'error': f"Text is not positive because your caption {prefilter_result.public_reason()}. "
                     "This decision is final and cannot be appealed.",
            Fields.reason_code: prefilter_result.public_reason_code(),
            Fields.appealable: False,
            Fields.status: POST_STATUS_REJECTED_FINAL,
        }, status=400)

    # Checked again under a lock below; this just avoids fetching a large image
    # for someone who plainly has no slot for it.
    if uncompressed and not has_free_slot(request.user):
        return _uncompressed_limit_response(request.user)
    # From here on the post uses a copy only the backend can write, so what is
    # classified below is what gets shown.
    try:
        if uncompressed:
            image_url, image_sha256 = store_verified_upload(image_url, image_sha256)
        elif image_url:
            image_url = store_compressed_upload(image_url)
    except UncompressedImageError as e:
        return log_and_return_json("make_post", {'error': str(e)}, status=e.status)

    # Create the post hidden in the pending state and hand classification to
    # the worker. visible_posts() already shows authors their own hidden posts
    # while hiding them from everyone else, so a pending post is visible only
    # to its author with no extra wiring; the worker later flips it to visible,
    # or to hidden + appealable, or to a final-rejection tombstone.
    with transaction.atomic():
        if uncompressed:
            # Two posts sent at once must not both take the last slot.
            author = get_user_model().objects.select_for_update(no_key=True).get(pk=request.user.pk)
            if not has_free_slot(author):
                return _uncompressed_limit_response(author)
        new_post = request.user.post_set.create(
            image_url=image_url, caption=caption,
            is_uncompressed=uncompressed, image_sha256=image_sha256,
            caption_font=caption_font, background_color=background_color,
            audience=audience, comments_disabled=comments_disabled,
            hidden=True, hidden_reason=HIDDEN_REASON_PENDING_CLASSIFICATION)
    # Harvest #hashtags now (issue #379). Tagging a pending post is safe: the
    # post stays author-only until classification clears it, and visible_posts
    # keeps a hidden/rejected post out of everyone else's tag feed regardless.
    set_post_tags(new_post, caption)
    tasks.enqueue_classification(new_post.post_identifier)

    logger.info(f"Post created pending classification: post_id: {new_post.post_identifier} for user_id: {request.user.id}")
    # hidden/hidden_reason are included so clients predating the async flow
    # (which branch on `hidden`) degrade to showing this message rather than
    # treating the post as live.
    return log_and_return_json("make_post", {
        Fields.post_identifier: new_post.post_identifier,
        Fields.status: POST_STATUS_PENDING,
        Fields.hidden: True,
        Fields.hidden_reason: HIDDEN_REASON_PENDING_CLASSIFICATION,
        Fields.appealable: False,
        Fields.comments_disabled: comments_disabled,
        'message': "Your post is being reviewed and will be visible to others once it is approved.",
    }, status=201)


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='30/h', block=True)
@require_POST  # Or @require_DELETE if you prefer
def delete_post(request, post_identifier):
    logger.info("Endpoint delete_post invoked by IP or User")
    # user is on request.user
    if not is_valid_pattern(post_identifier, Patterns.uuid4):
        return log_and_return_json("delete_post", {'error': f"Invalid fields {Fields.post_identifier}"}, status=400)

    try:
        with transaction.atomic():
            # The post before anything the delete cascades to, the order a photo
            # swap and report reviews lock them in.
            post = request.user.post_set.select_for_update().get(post_identifier=post_identifier)
            image_url = post.image_url
            replacement = PostImageReplacement.objects.filter(post=post).first()
            post.delete()
        # Remove the backing image from both buckets so deleting a post does not
        # orphan its S3 objects, and any original waiting to replace it.
        delete_image(image_url)
        if replacement is not None and replacement.image_url:
            delete_image(replacement.image_url)
        logger.info(f"Post deleted successfully: post_id: {post_identifier} by user_id: {request.user.id}")
        return log_and_return_json("delete_post", {'message': 'Post deleted'})
    except Post.DoesNotExist:
        logger.warning(f"Delete post failed: Post {post_identifier} not found for user_id: {request.user.id}")
        return log_and_return_json("delete_post", {'error': "No post with that identifier by that user"}, status=400)


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='30/h', block=True)
@require_POST
def lock_comments(request, post_identifier):
    """Owner-only: stop new comments and replies on this post (issue #492).
    Existing comments stay visible — comment_on_post and
    reply_to_comment_thread each check comments_disabled before creating
    anything new."""
    logger.info("Endpoint lock_comments invoked by IP or User")
    if not is_valid_pattern(post_identifier, Patterns.uuid4):
        return log_and_return_json("lock_comments", {'error': "Invalid post identifier"}, status=400)

    try:
        post = request.user.post_set.get(post_identifier=post_identifier)
    except Post.DoesNotExist:
        logger.warning(f"Lock comments failed: Post {post_identifier} not found for user_id: {request.user.id}")
        return log_and_return_json("lock_comments", {'error': "No post with that identifier by that user"}, status=400)

    post.comments_disabled = True
    post.save(update_fields=['comments_disabled'])
    logger.info(f"Comments locked: post_id: {post_identifier} by user_id: {request.user.id}")
    return log_and_return_json("lock_comments", {Fields.comments_disabled: True})


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='30/h', block=True)
@require_POST
def unlock_comments(request, post_identifier):
    """Owner-only: re-allow new comments on a post previously locked with
    lock_comments (issue #492)."""
    logger.info("Endpoint unlock_comments invoked by IP or User")
    if not is_valid_pattern(post_identifier, Patterns.uuid4):
        return log_and_return_json("unlock_comments", {'error': "Invalid post identifier"}, status=400)

    try:
        post = request.user.post_set.get(post_identifier=post_identifier)
    except Post.DoesNotExist:
        logger.warning(f"Unlock comments failed: Post {post_identifier} not found for user_id: {request.user.id}")
        return log_and_return_json("unlock_comments", {'error': "No post with that identifier by that user"}, status=400)

    post.comments_disabled = False
    post.save(update_fields=['comments_disabled'])
    logger.info(f"Comments unlocked: post_id: {post_identifier} by user_id: {request.user.id}")
    return log_and_return_json("unlock_comments", {Fields.comments_disabled: False})


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='30/h', block=True)
@require_POST
def set_post_audience(request, post_identifier):
    """Owner-only: change who may see an existing post (issue #650).

    Only the audience is written: the content is unchanged, so nothing is
    re-classified and the post is not marked edited. It is allowed whatever
    state the post is in, since the audience only ever narrows what moderation
    already lets through (visibility.visible_posts requires both)."""
    logger.info("Endpoint set_post_audience invoked by IP or User")
    if not is_valid_pattern(post_identifier, Patterns.uuid4):
        return log_and_return_json("set_post_audience", {'error': "Invalid post identifier"}, status=400)
    audience = _required_audience(request)
    if audience is None:
        return log_and_return_json("set_post_audience", {'error': f"Invalid fields {[Fields.audience]}"}, status=400)

    if not request.user.post_set.filter(post_identifier=post_identifier).update(audience=audience):
        logger.warning(f"Set post audience failed: Post {post_identifier} not found for user_id: {request.user.id}")
        return log_and_return_json("set_post_audience", {'error': "No post with that identifier by that user"}, status=400)

    logger.info(f"Post audience changed: post_id: {post_identifier} by user_id: {request.user.id}")
    return log_and_return_json("set_post_audience", {Fields.audience: audience})


def _image_replacement_state(post):
    """What to tell the author about swapping this post's photo for the
    original (issue #651): `{status, message}`, or None when there is nothing
    to say, including once it has succeeded."""
    replacement = getattr(post, 'image_replacement', None)
    if replacement is None:
        return None
    if replacement.status == IMAGE_REPLACEMENT_PENDING:
        message = "Your uncompressed photo is being checked. The post shows its current photo until then."
    elif replacement.status == IMAGE_REPLACEMENT_DIFFERENT:
        message = "That doesn't look like the photo in this post, so nothing was changed. Choose the original photo."
    elif replacement.status == IMAGE_REPLACEMENT_REJECTED:
        reason = REASON_PHRASES.get(replacement.reason_code, REASON_PHRASES[GENERIC_REASON_CODE])
        message = f"Your uncompressed photo was not used because it {reason}. The post keeps its current photo."
    else:
        message = "Your uncompressed photo could not be used. The post keeps its current photo."
    return {Fields.status: replacement.status, Fields.message: message}


def _image_replacement_refusal(post, user):
    """Why this post's photo can't be swapped right now, as (message, status),
    or None if it can."""
    if post.image_url is None:
        return "This post has no photo", 400
    if post.is_uncompressed:
        return "This post's photo is already uncompressed", 400
    if not photo_can_be_replaced(post):
        return "This post's photo can't be changed right now", 409
    if PostImageReplacement.objects.filter(post=post, status=IMAGE_REPLACEMENT_PENDING).exists():
        return "An uncompressed photo for this post is already being checked", 409
    if not has_free_slot(user):
        return f"{_uncompressed_limit_message(user)} Delete one to free it up.", 400
    return None


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='10/h', block=True)
@require_POST
def replace_post_image(request, post_identifier):
    """Owner-only: swap a post's compressed photo for the uncompressed original
    (issue #651).

    Nothing about the post changes here. The original is stored and queued, and
    the worker swaps it in once it has found it to be the same photo and
    moderated it (tasks.classify_image_replacement)."""
    logger.info("Endpoint replace_post_image invoked by IP or User")

    def refuse(message, status=400):
        return log_and_return_json("replace_post_image", {'error': message}, status=status)

    data = _get_json_body(request)
    if not isinstance(data, dict):
        return refuse("Invalid JSON data")
    if not is_valid_pattern(post_identifier, Patterns.uuid4):
        return refuse("Invalid post identifier")
    image_url = data.get(Fields.image_url)
    if isinstance(image_url, str):
        image_url = strip_query_and_fragment(image_url)
    if not image_url or not isinstance(image_url, str) or not _is_own_upload_url(image_url, request.user):
        return refuse(f"Invalid fields {[Params.image]}")
    image_sha256 = data.get(Fields.image_sha256)
    if image_sha256 is not None and not is_valid_sha256(image_sha256):
        return refuse(f"Invalid fields {[Params.image_sha256]}")

    post = request.user.post_set.filter(post_identifier=post_identifier).first()
    if post is None:
        return refuse("No post with that identifier by that user")
    # Checked again under locks below; this avoids fetching a large file in vain.
    refusal = _image_replacement_refusal(post, request.user)
    if refusal:
        return refuse(*refusal)
    try:
        stored_url, stored_sha256 = store_verified_upload(image_url, image_sha256)
    except UncompressedImageError as e:
        return refuse(str(e), e.status)

    with transaction.atomic():
        # Post before author, the order comment_on_post takes them too.
        locked = Post.objects.select_for_update(no_key=True).filter(pk=post.pk).first()
        if locked is None:
            return refuse("No post with that identifier by that user")
        author = get_user_model().objects.select_for_update(no_key=True).get(pk=request.user.pk)
        refusal = _image_replacement_refusal(locked, author)
        if refusal:
            return refuse(*refusal)
        PostImageReplacement.objects.update_or_create(post=locked, defaults={
            'image_url': stored_url, 'image_sha256': stored_sha256,
            'status': IMAGE_REPLACEMENT_PENDING, 'reason_code': None, 'attempts': 0, 'claimed_until': None,
        })
    tasks.enqueue_image_replacement(post.pk)

    logger.info(f"Photo replacement queued: post_id: {post_identifier} by user_id: {request.user.id}")
    # Read back, since without a queue the check has already run.
    return log_and_return_json("replace_post_image",
                               {Fields.image_replacement: _image_replacement_state(post)}, status=202)


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='20/h', block=True)
@require_POST
def edit_post(request, post_identifier):
    """Owner-only: replace a post's caption (issue #462).

    The new caption is judged like new text before it replaces anything: the
    pre-filter, then the text cascade, inline — a caption is text-only and the
    image is unchanged, so this is the same worst case as posting a comment
    rather than the async image review make_post defers (#282). Any rejection
    refuses the edit and leaves the approved original in place; the post never
    drops out of view while an edit is judged. Only a live post can be edited:
    a pending, rejected or hidden one is not the author's to rewrite, and
    neither is one whose report review is still open."""
    logger.info("Endpoint edit_post invoked by IP or User")
    data = _get_json_body(request)
    # Any JSON value decodes; only an object has the fields an edit reads.
    if not isinstance(data, dict):
        return log_and_return_json("edit_post", {'error': "Invalid JSON data"}, status=400)
    if not is_valid_pattern(post_identifier, Patterns.uuid4):
        return log_and_return_json("edit_post", {'error': "Invalid post identifier"}, status=400)

    caption = data.get(Fields.caption)
    if not _is_valid_caption(caption):
        return log_and_return_json("edit_post", {'error': f"Invalid fields {[Params.caption]}"}, status=400)
    if len(caption) > MAX_CAPTION_LENGTH:
        return log_and_return_json("edit_post", {'error': f"Caption exceeds maximum length of {MAX_CAPTION_LENGTH} characters"}, status=400)

    try:
        post = request.user.post_set.get(post_identifier=post_identifier)
    except Post.DoesNotExist:
        logger.warning(f"Edit post failed: Post {post_identifier} not found for user_id: {request.user.id}")
        return log_and_return_json("edit_post", {'error': "No post with that identifier by that user"}, status=400)

    if post.hidden:
        return log_and_return_json("edit_post", {'error': "This post can't be edited right now"}, status=409)
    if _under_open_review(post):
        return log_and_return_json("edit_post", {'error': "This post can't be edited while it is being reviewed"}, status=409)
    if _review_decided(post) and caption != post.caption:
        return log_and_return_json("edit_post", {'error': "This post's caption can't be changed after a moderator has reviewed it"}, status=409)

    # Saving the same caption again is not an edit: no classifier call and no
    # "edited" label.
    if caption == post.caption:
        return log_and_return_json("edit_post", {
            Fields.caption: post.caption,
            Fields.edited_time: post.edited_time,
            **_post_tags(post),
        })

    prefilter_result = prefilter_text(caption)
    if not prefilter_result:
        logger.warning(f"Edit post failed: Caption failed the pre-filter for user_id: {request.user.id}")
        return _rejected_edit_response("edit_post", "caption", prefilter_result)

    text_result = text_classifier_class.is_text_positive(caption)
    if text_result.provider_failure:
        return log_and_return_json("edit_post", {'error': "Your edit couldn't be reviewed right now. Please try again."}, status=503)
    if not text_result:
        logger.warning(f"Edit post failed: Caption rejected by the classifier for user_id: {request.user.id}")
        return _rejected_edit_response("edit_post", "caption", text_result)

    with transaction.atomic():
        # The post may have been hidden (a report review, a moderator),
        # reported, or deleted while the classifier ran. Every review
        # transition takes this same content row lock before touching the
        # review (moderation.lock_reviewed_content), so the checks below and
        # the write cannot interleave with a review opening or escalating.
        locked = Post.objects.select_for_update(no_key=True).filter(pk=post.pk, hidden=False).first()
        if locked is None or _under_open_review(locked) or _review_decided(locked):
            return log_and_return_json("edit_post", {'error': "This post can't be edited right now"}, status=409)
        previous_caption = locked.caption
        locked.caption = caption
        locked.edited_time = timezone.now()
        # Fold the caption's judges into the post's model chain (issue #511)
        # rather than starting a new one: the chain also covers the image,
        # which this edit leaves as it was.
        model_chain.apply_round(locked, [text_result], get_available_apis())
        locked.save(update_fields=['caption', 'edited_time', 'updated_time', *model_chain.CHAIN_FIELDS])
        set_post_tags(locked, caption)
        # The interest buckets (issues #446/#35) were drawn from the old
        # caption. Drop them now rather than wait for the re-run: categorize_post
        # never clears buckets on an empty result, so a caption that no longer
        # matches anything would otherwise keep the old ones — and their feed
        # boost — for good. If the re-run fails, the post is simply
        # uncategorized, which the categorize_posts backfill picks up.
        locked.interest_categories.clear()
        # Snapshot the response while the lock is held: read afterwards, the
        # tags could already be another, later edit's, mismatched with this
        # caption and edited_time.
        saved = {
            Fields.caption: locked.caption,
            Fields.edited_time: locked.edited_time,
            **_post_tags(locked),
        }
    tasks.enqueue_post_categorization(locked.post_identifier)
    # Only people the edit newly tags hear about it (issue #635).
    notifications.notify_post_mentions(locked, previous_text=previous_caption)

    logger.info(f"Post caption edited: post_id: {post_identifier} by user_id: {request.user.id}")
    return log_and_return_json("edit_post", saved)


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='20/h', block=True)
@require_POST
def report_post(request, post_identifier):
    logger.info("Endpoint report_post invoked by IP or User")
    # user is on request.user
    data = _get_json_body(request)
    if data is None:
        return log_and_return_json("report_post", {'error': "Invalid JSON data"}, status=400)

    reason = data.get(Fields.reason)

    invalid_fields = []
    if not is_valid_pattern(post_identifier, Patterns.uuid4):
        invalid_fields.append(Params.post_identifier)
    if not reason or not is_valid_pattern(reason, Patterns.alphanumeric_with_special_chars):
        invalid_fields.append(Params.reason)

    if len(invalid_fields) > 0:
        return log_and_return_json("report_post", {'error': f"Invalid fields {invalid_fields}"}, status=400)

    post = get_post_with_identifier(post_identifier)
    if post is not None:
        # A post from a different age band is treated as absent, so an adult
        # cannot interact with an underage account's post (or vice versa) even
        # with a known post id (issue #329).
        # Likewise a private account's post for a non-follower (issue #96).
        # Check and write in one transaction under the post author's row
        # lock, which set_account_privacy also takes: an owner going private
        # is either seen here or waits until this commits (issue #96).
        with transaction.atomic():
            # The post's row first (issue #462): the report and the review it
            # opens or advances commit together under the lock an edit holds
            # through its final check and save, so an edit can't slip in
            # between the report and its review. Post before author, the order
            # comment_on_post takes them too.
            if moderation.lock_reviewed_content(post=post) is None:
                return log_and_return_json("report_post", {'error': "No post with that identifier"}, status=400)
            if not in_same_age_band(post.author, request.user) or not _post_author_still_admits(post, request.user):
                logger.warning(f"Report post failed: Post {post_identifier} not visible to user_id: {request.user.id}")
                return log_and_return_json("report_post", {'error': "No post with that identifier"}, status=400)

            if post.author == request.user:
                logger.warning(f"Report post failed: Cannot report own post for user_id: {request.user.id}")
                return log_and_return_json("report_post", {'error': "Cannot report own post"}, status=400)

            if post.postreport_set.active().filter(user=request.user).exists():
                logger.warning(f"Report post failed: Post already reported by user_id: {request.user.id}")
                return log_and_return_json("report_post", {'error': "Cannot report post twice"}, status=400)

            if moderation.daily_report_limit_reached(request.user):
                logger.warning(f"Report post failed: Daily report limit reached by user_id: {request.user.id}")
                return log_and_return_json("report_post", {'error': "Daily report limit reached"}, status=400)

            post.postreport_set.create(user=request.user, reason=reason)
            # A report never hides anything (issue #467): it opens a
            # moderation review, which re-examines the post itself and
            # escalates to a human moderator if enough people keep flagging
            # content the re-review cleared. See user_system/moderation.py.
            review, opened = moderation.advance_review(post=post)
        logger.info(f"Post reported successful: post_id: {post_identifier} by user_id: {request.user.id}")
        moderation.queue_opened_review(review, opened)

        return log_and_return_json("report_post", {'message': 'Post reported'})
    else:
        logger.warning(f"Report post failed: Post {post_identifier} not found")
        return log_and_return_json("report_post", {'error': "No post with that identifier"}, status=400)


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='20/h', block=True)
@require_POST
def retract_report_post(request, post_identifier):
    logger.info("Endpoint retract_report_post invoked by IP or User")
    # user is on request.user
    invalid_fields = []
    if not is_valid_pattern(post_identifier, Patterns.uuid4):
        invalid_fields.append(Params.post_identifier)
    if len(invalid_fields) > 0:
        return log_and_return_json("retract_report_post", {'error': f"Invalid fields {invalid_fields}"}, status=400)

    post = get_post_with_identifier(post_identifier)
    if post is None:
        logger.warning(f"Retract report post failed: Post {post_identifier} not found")
        return log_and_return_json("retract_report_post", {'error': "No post with that identifier"}, status=400)

    # Treat a cross-band post as absent (issue #329) so the "not reported yet"
    # vs "no such post" responses cannot be used as an existence oracle — and a
    # private account's post for a non-follower likewise (issue #96), including
    # someone who reported it before the account went private.
    # Check and write in one transaction under the post author's row
    # lock, which set_account_privacy also takes: an owner going private
    # is either seen here or waits until this commits (issue #96).
    with transaction.atomic():
        if not in_same_age_band(post.author, request.user) or not _post_author_still_admits(post, request.user):
            logger.warning(f"Retract report post failed: Post {post_identifier} not visible to user_id: {request.user.id}")
            return log_and_return_json("retract_report_post", {'error': "No post with that identifier"}, status=400)

        # Stamped, not deleted (issue #467): the row stays as a record that this
        # account filed a report, so the daily budget counts it and report-then-
        # retract cycling cannot refund budget. active() makes it stop counting as a
        # report of the post everywhere else.
        retracted_count = post.postreport_set.active().filter(user=request.user).update(
            retracted_time=timezone.now())
    if retracted_count == 0:
        logger.warning(f"Retract report post failed: Post not reported by user_id: {request.user.id}")
        return log_and_return_json("retract_report_post", {'error': "Post not reported yet"}, status=400)

    logger.info(f"Post report retracted: post_id: {post_identifier} by user_id: {request.user.id}")

    # A retraction never un-hides anything (issue #467). Hiding is a decision by
    # the classifier or a moderator, not a reversible group vote, so the only
    # thing withdrawing a report can do is take an escalation nobody is still
    # reporting back off the moderator's queue.
    moderation.withdraw_report(post=post)

    return log_and_return_json("retract_report_post", {'message': 'Post report retracted'})


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='60/m', block=True)
@require_POST
def like_post(request, post_identifier):
    logger.info("Endpoint like_post invoked by IP or User")
    # user is on request.user
    if not is_valid_pattern(post_identifier, Patterns.uuid4):
        return log_and_return_json("like_post", {'error': f"Invalid fields {Fields.post_identifier}"}, status=400)

    post = get_post_with_identifier(post_identifier)
    if post is not None:
        # A post from a different age band is treated as absent, so an adult
        # cannot interact with an underage account's post (or vice versa) even
        # with a known post id (issue #329).
        # Likewise a private account's post for a non-follower (issue #96).
        # Check and write in one transaction under the post author's row
        # lock, which set_account_privacy also takes: an owner going private
        # is either seen here or waits until this commits (issue #96).
        with transaction.atomic():
            if not in_same_age_band(post.author, request.user) or not _post_author_still_admits(post, request.user):
                logger.warning(f"Like post failed: Post {post_identifier} not visible to user_id: {request.user.id}")
                return log_and_return_json("like_post", {'error': "No post with that identifier"}, status=400)

            if post.author == request.user:
                logger.warning(f"Like post failed: Cannot like own post for user_id: {request.user.id}")
                return log_and_return_json("like_post", {'error': "Cannot like own post"}, status=400)

            # get_or_create handles the check and creation in one step
            like, created = post.postlike_set.get_or_create(user=request.user)

        if not created:
            logger.warning(f"Like post failed: Already liked for user_id: {request.user.id} on post: {post_identifier}")
            return log_and_return_json("like_post", {'error': "Already liked post"}, status=400)

        logger.info(f"Post liked successful: post_id: {post_identifier} by user_id: {request.user.id}")
        notifications.notify_post_like(post, request.user)
        return log_and_return_json("like_post", {'message': 'Post liked'})
    else:
        logger.warning(f"Like post failed: Post {post_identifier} not found")
        return log_and_return_json("like_post", {'error': "No post with that identifier"}, status=400)


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='60/m', block=True)
@require_POST  # Or @require_DELETE
def unlike_post(request, post_identifier):
    logger.info("Endpoint unlike_post invoked by IP or User")
    # user is on request.user
    if not is_valid_pattern(post_identifier, Patterns.uuid4):
        return log_and_return_json("unlike_post", {'error': f"Invalid fields {Fields.post_identifier}"}, status=400)

    post = get_post_with_identifier(post_identifier)
    if post is not None:
        # Treat a cross-band post as absent (issue #329) so the "not liked yet"
        # vs "no such post" responses cannot be used as an existence oracle — and
        # a private account's post for a non-follower likewise (issue #96),
        # including someone who liked it before the account went private.
        # Check and write in one transaction under the post author's row
        # lock, which set_account_privacy also takes: an owner going private
        # is either seen here or waits until this commits (issue #96).
        with transaction.atomic():
            if not in_same_age_band(post.author, request.user) or not _post_author_still_admits(post, request.user):
                logger.warning(f"Unlike post failed: Post {post_identifier} not visible to user_id: {request.user.id}")
                return log_and_return_json("unlike_post", {'error': "No post with that identifier"}, status=400)

            if post.author == request.user:
                logger.warning(f"Unlike post failed: Cannot unlike own post for user_id: {request.user.id}")
                return log_and_return_json("unlike_post", {'error': "Cannot unlike own post"}, status=400)

            deleted_count, _ = post.postlike_set.filter(user=request.user).delete()

        if deleted_count > 0:
            logger.info(f"Post unliked successful: post_id: {post_identifier} by user_id: {request.user.id}")
            return log_and_return_json("unlike_post", {'message': 'Post unliked'})
        else:
            logger.warning(f"Unlike post failed: Post not liked yet for user_id: {request.user.id} on post: {post_identifier}")
            return log_and_return_json("unlike_post", {'error': "Post not liked yet"}, status=400)
    else:
        logger.warning(f"Unlike post failed: Post {post_identifier} not found")
        return log_and_return_json("unlike_post", {'error': "No post with that identifier"}, status=400)


def _liker_batch(likes, viewer, batch):
    """One batch of the accounts behind a set of like rows, newest like first.

    `likes` is a PostLike/CommentLike QuerySet already narrowed to a single post
    or comment. The accounts are run through searchable_users and the block
    filters for the same reasons the follower/following lists are (issue #398):
    a cross-age-band account must not be revealed at all, a shadow-banned one is
    hidden from everyone but itself, and a blocked account (either direction)
    stays out of the blocker's listings. So this list can be shorter than the
    like count shown on the post — the count is the raw total, and a hidden
    liker's like still counts toward it, exactly as their content still exists
    while being invisible.

    Ordering is by the like row's auto-increment id descending, i.e. most recent
    like first. PostLike/CommentLike carry no timestamp, but the id is monotonic
    with insertion order and unique per (user, target), so it is both the right
    order and a fully deterministic one — batches can't drop or repeat a row the
    way a non-unique sort key would.
    """
    like_id = likes.filter(user=OuterRef('pk')).values('id')[:1]
    likers = PositiveOnlySocialUser.objects.filter(pk__in=likes.values('user_id'))
    likers = searchable_users(likers, viewer).exclude(
        pk__in=viewer.blocked.all()).exclude(pk__in=viewer.blocked_by.all())
    likers = likers.annotate(like_id=Subquery(like_id)).order_by('-like_id')

    return [
        {
            Fields.username: user.username,
            Fields.identity_is_verified: user.identity_is_verified,
            **_author_identity_fields(user),
        }
        for user in get_queryset_batch(likers, batch, LIKE_BATCH_SIZE)
    ]


@api_login_required
@ratelimit(key='user', rate='60/m', block=True)
@require_GET
def get_post_likers(request, post_identifier, batch):
    """The users who liked one of the requester's own posts (issue #478).

    Owner-only: the lookup is scoped to request.user's posts, so asking for
    somebody else's post is indistinguishable from asking for one that does not
    exist. Who liked a post is the author's information — a third party sees
    only the count.
    """
    logger.info("Endpoint get_post_likers invoked by IP or User")
    if not is_valid_pattern(post_identifier, Patterns.uuid4):
        return log_and_return_json("get_post_likers", {'error': f"Invalid fields {Fields.post_identifier}"}, status=400)
    if batch < 0:
        return log_and_return_json("get_post_likers", {'error': "Invalid batch parameter"}, status=400)

    try:
        post = request.user.post_set.get(post_identifier=post_identifier)
    except Post.DoesNotExist:
        logger.warning(f"Get post likers failed: Post {post_identifier} not found for user_id: {request.user.id}")
        return log_and_return_json("get_post_likers",
                                   {'error': "No post with that identifier by that user"}, status=400)

    users_data = _liker_batch(PostLike.objects.filter(post=post), request.user, batch)
    logger.info(f"Get post likers successful: post_id: {post_identifier} count: {len(users_data)} "
                f"for user_id: {request.user.id}")
    return log_and_return_json("get_post_likers", users_data, safe=False)


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='60/m', block=True)
@require_POST
def save_post(request, post_identifier):
    """Bookmark a post so the user can revisit it later (issue #193). Unlike a
    like, a user may save their own post — the saved list is a personal
    collection, not a public signal."""
    logger.info("Endpoint save_post invoked by IP or User")
    if not is_valid_pattern(post_identifier, Patterns.uuid4):
        return log_and_return_json("save_post", {'error': f"Invalid fields {Fields.post_identifier}"}, status=400)

    post = get_post_with_identifier(post_identifier)
    if post is not None:
        # Only posts the user can actually see are worth saving; a hidden or
        # shadow-banned post would just be an empty row on the saved screen.
        # A block on either side hides the author's posts too, matching the feed
        # and the saved-posts listing filter, so saving across a block is refused.
        blocked = (request.user.blocked.filter(pk=post.author_id).exists()
                   or request.user.blocked_by.filter(pk=post.author_id).exists())
        # Check and write in one transaction under the post author's row
        # lock, which set_account_privacy also takes: an owner going private
        # is either seen here or waits until this commits (issue #96).
        with transaction.atomic():
            if blocked or not _post_author_still_admits(post, request.user) \
                    or not can_view_post(post, request.user):
                logger.warning(f"Save post failed: Post {post_identifier} not visible to user_id: {request.user.id}")
                return log_and_return_json("save_post", {'error': "No post with that identifier"}, status=400)

            saved, created = post.savedpost_set.get_or_create(user=request.user)

        if not created:
            logger.warning(f"Save post failed: Already saved for user_id: {request.user.id} on post: {post_identifier}")
            return log_and_return_json("save_post", {'error': "Already saved post"}, status=400)

        logger.info(f"Post saved successful: post_id: {post_identifier} by user_id: {request.user.id}")
        return log_and_return_json("save_post", {'message': 'Post saved'})
    else:
        logger.warning(f"Save post failed: Post {post_identifier} not found")
        return log_and_return_json("save_post", {'error': "No post with that identifier"}, status=400)


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='60/m', block=True)
@require_POST
def unsave_post(request, post_identifier):
    """Remove a post from the user's saved collection (issue #193)."""
    logger.info("Endpoint unsave_post invoked by IP or User")
    if not is_valid_pattern(post_identifier, Patterns.uuid4):
        return log_and_return_json("unsave_post", {'error': f"Invalid fields {Fields.post_identifier}"}, status=400)

    post = get_post_with_identifier(post_identifier)
    if post is not None:
        deleted_count, _ = post.savedpost_set.filter(user=request.user).delete()

        if deleted_count > 0:
            logger.info(f"Post unsaved successful: post_id: {post_identifier} by user_id: {request.user.id}")
            return log_and_return_json("unsave_post", {'message': 'Post unsaved'})
        else:
            logger.warning(f"Unsave post failed: Post not saved yet for user_id: {request.user.id} on post: {post_identifier}")
            return log_and_return_json("unsave_post", {'error': "Post not saved yet"}, status=400)
    else:
        logger.warning(f"Unsave post failed: Post {post_identifier} not found")
        return log_and_return_json("unsave_post", {'error': "No post with that identifier"}, status=400)


@api_login_required
@ratelimit(key='user', rate='60/m', block=True)
@require_GET
def get_saved_posts(request, batch):
    """The requesting user's saved posts, newest save first (issue #193). Runs
    through the same visibility filter as every other listing, so a post that
    was hidden or whose author was shadow-banned after it was saved silently
    drops off rather than rendering as an empty tile."""
    logger.info("Endpoint get_saved_posts invoked by IP or User")
    if batch < 0:
        return log_and_return_json("get_saved_posts", {'error': "Invalid batch parameter"}, status=400)

    # Order by when the post was saved, not when it was created, so the most
    # recently bookmarked post is first. The save time is pulled onto each Post
    # row via a correlated subquery rather than ordering on the savedpost join
    # itself, which would let a future non-unique relation duplicate rows.
    saved_time = SavedPost.objects.filter(
        user=request.user, post=OuterRef('pk')
    ).values('creation_time')[:1]
    # Tie-breaker: creation_time isn't guaranteed unique (two posts saved close
    # together can share a value; the timestamp resolution varies by DB backend),
    # so ordering on it alone would leave those ties to resolve arbitrarily.
    # SavedPost's auto-increment id is monotonic with save order and unique per
    # (user, post), so it resolves those ties in favor of the more-recently-saved
    # post and makes the ordering fully deterministic.
    saved_id = SavedPost.objects.filter(
        user=request.user, post=OuterRef('pk')
    ).values('id')[:1]
    saved_posts = Post.objects.filter(savedpost__user=request.user).annotate(
        saved_time=Subquery(saved_time), saved_id=Subquery(saved_id))
    # Drop posts by users on either side of a block, mirroring the feed, so a
    # post saved before a block doesn't keep surfacing afterward.
    saved_posts = saved_posts.exclude(author__in=request.user.blocked.all()).exclude(
        author__in=request.user.blocked_by.all())
    saved_posts = visible_posts(saved_posts, request.user).order_by(
        '-saved_time', '-saved_id').select_related('author').prefetch_related('tags')

    if saved_posts.exists():
        batched_posts = get_queryset_batch(saved_posts, batch, POST_BATCH_SIZE)
        interaction_state = build_post_interaction_state(request.user, batched_posts)
        posts_data = [
            {
                Fields.post_identifier: post.post_identifier,
                Fields.image_url: sign_compressed_url(post.image_url),
                # Full-res original, used as a client fallback while the async
                # Lambda-generated compressed copy is still missing (#252/#254).
                Fields.original_image_url: sign_original_url(post.image_url),
                Fields.image_blurhash: post.image_blurhash,
                Fields.is_uncompressed: post.is_uncompressed,
                Fields.author_username: post.author.username,
                **_author_identity_fields(post.author),
                Fields.caption: post.caption,
                Fields.comments_disabled: post.comments_disabled,
                Fields.edited_time: post.edited_time,
                **_caption_style_fields(post),
                **_post_tags(post),
                **interaction_state(post),
                **_author_status_fields(post, request.user),
            }
            for post in batched_posts
        ]
        return log_and_return_json("get_saved_posts", posts_data, safe=False)
    else:
        return log_and_return_json("get_saved_posts", [], safe=False)


def _classification_message(post):
    """User-facing sentence describing a post's classification state, or None
    when there is nothing to explain (approved). Built exclusively from fixed
    phrases keyed by the stored reason code, so nothing model-generated ever
    reaches the client."""
    status = post.classification_status
    if status == POST_STATUS_PENDING:
        return "Your post is being reviewed and will be visible to others once it is approved."
    # .get with the generic fallback so an unrecognized stored code (e.g. an
    # admin edit) degrades to the generic phrase rather than a 500.
    phrase = REASON_PHRASES.get(post.classification_reason_code or GENERIC_REASON_CODE,
                                REASON_PHRASES[GENERIC_REASON_CODE])
    if status == POST_STATUS_REJECTED:
        return (f"Your post did not pass automated review because it {phrase}. "
                "It is hidden for now but you can appeal the decision.")
    if status == POST_STATUS_REJECTED_FINAL:
        return (f"Your post did not pass automated review because it {phrase}. "
                "This decision is final and cannot be appealed.")
    return None


def _author_identity_fields(user):
    """The author's approved profile photo (and mood), merged into every list/detail
    payload alongside author_username. Only the approved, live photo is ever
    exposed to others; a pending or rejected one is never surfaced here. The
    compressed variant is primary with the full-resolution original as a
    fallback, mirroring image_url/original_image_url for posts — the same
    CloudFront-signed URLs post images use (sign_* returns None for a missing
    photo and degrades to the unsigned bucket URL when CloudFront is not
    configured). Both are None when the user has no approved photo.

    The avatar's BlurHash (issue #460) rides along so the clients can render a
    blurred preview of the actual photo while it loads, exactly as they already do
    for post images. It is tied to the live URL — sent only when that photo is
    actually being served — so a stale hash can never blur in for an avatar the
    viewer isn't allowed to see.

    The author's mood (issue #628) rides along too, so every surface that shows
    an author's name — posts, comments, user lists — can show it beside the
    name. It is moderated on write, like the bio, so it is safe for anyone."""
    live_url = user.profile_image_url if user is not None else None
    return {
        Fields.author_profile_image_url: sign_compressed_url(live_url),
        Fields.author_profile_image_original_url: sign_original_url(live_url),
        Fields.author_profile_image_blurhash: user.profile_image_blurhash if live_url else None,
        Fields.author_mood: user.mood if user is not None else "",
    }


def _author_status_fields(post, viewer):
    """Classification-status fields merged into post payloads, but only for the
    post's own author: other viewers never see pending/rejected posts at all
    (visible_posts filters them), and the moderation state of someone else's
    post is not their business."""
    if post.author_id != viewer.id:
        return {}
    return {
        Fields.status: post.classification_status,
        Fields.hidden: post.hidden,
        Fields.hidden_reason: post.hidden_reason,
        Fields.reason_code: post.classification_reason_code,
        Fields.appealable: post.appealable,
    }


def _post_tags(post):
    """The post's hashtags (issue #379) as a sorted list of names, merged into
    every post payload so clients can render them as links to the tag feed.
    Reads post.tags.all(); callers should prefetch_related('tags') on batched
    listings so this stays one query for the whole batch."""
    return {Fields.tags: sorted(tag.name for tag in post.tags.all())}


@api_login_required
# Higher than the standard 60/m read limit: the post-submit reconcile poll
# checks up to 3 pending posts every 3s (60 requests/min worst case), and the
# ceiling must leave headroom for the user's other reads. The query is a cheap
# author-only primary-key lookup.
@ratelimit(key='user', rate='120/m', block=True)
@require_GET
def get_post_status(request, post_identifier):
    """Classification status of one of the caller's own posts.

    Clients poll this briefly after a pending create (and read the same fields
    from feed/profile payloads on refresh) to reconcile the async outcome.
    Author-only: a post belonging to someone else is reported exactly like a
    missing one so the endpoint cannot be used to probe moderation states.
    """
    logger.info("Endpoint get_post_status invoked by IP or User")
    if not is_valid_pattern(post_identifier, Patterns.uuid4):
        return log_and_return_json("get_post_status", {'error': f"Invalid fields {Fields.post_identifier}"}, status=400)

    post = request.user.post_set.filter(post_identifier=post_identifier).first()
    if post is None:
        return log_and_return_json("get_post_status", {'error': "No post with that identifier by that user"}, status=400)

    data = {
        Fields.post_identifier: post.post_identifier,
        Fields.status: post.classification_status,
        Fields.reason_code: post.classification_reason_code,
        Fields.appealable: post.appealable,
        Fields.hidden: post.hidden,
        Fields.hidden_reason: post.hidden_reason,
    }
    message = _classification_message(post)
    if message:
        data['message'] = message
    return log_and_return_json("get_post_status", data)


# =============================================================================
# FEED / POST RETRIEVAL VIEWS
# =============================================================================

def build_post_interaction_state(user, posts):
    """Bulk-load the per-post detail a client needs to render and act on a batch.

    The listing endpoints below return rows the user can like, report, retract a
    report on, or delete in place (issue #267), and which show the author, the
    post time and a comment count (issue #249). So each row carries the same
    interaction state the post-details endpoint returns, plus a comment count.
    Everything is fetched in a fixed set of grouped queries rather than per
    post, mirroring get_comments_for_thread.

    Returns a callable taking a Post and returning the dict of state fields to
    merge into that post's payload.
    """
    liked_post_ids = set()
    saved_post_ids = set()
    my_report_reasons = {}
    like_counts = {}
    comment_counts = {}

    # Paginating past the end is ordinary client behaviour, and the batch is
    # then empty. Every grouped query below would return nothing, so skip them
    # rather than spend those round trips confirming it.
    if posts:
        liked_post_ids = set(
            user.postlike_set
            .filter(post__in=posts)
            .values_list('post_id', flat=True)
        )
        # The posts the viewer has saved, so a row can show its bookmark filled
        # without opening the post first (issue #193).
        saved_post_ids = set(
            user.savedpost_set
            .filter(post__in=posts)
            .values_list('post_id', flat=True)
        )
        # The caller's own report reason per post, so clients can offer "retract
        # report" with the original reason pre-filled instead of "report".
        my_report_reasons = dict(
            user.postreport_set.active()
            .filter(post__in=posts)
            .values_list('post_id', 'reason')
        )
        like_counts = dict(
            PostLike.objects
            .filter(post__in=posts)
            .values('post_id')
            .annotate(count=Count('post_id'))
            .values_list('post_id', 'count')
        )
        # Comment counts respect the same visibility rule as the thread listing,
        # so a row never advertises comments the viewer would not be shown (#249).
        # count is distinct because visible_comments carries the audience-join
        # fan-out (issue #445): a viewer's own comment is emitted once per account
        # they follow, so a plain Count would over-report the total.
        comment_counts = dict(
            visible_comments(Comment.objects.filter(comment_thread__post__in=posts), user)
            .values('comment_thread__post_id')
            .annotate(count=Count('comment_identifier', distinct=True))
            .values_list('comment_thread__post_id', 'count')
        )

    def state_for(post):
        return {
            Fields.post_likes: like_counts.get(post.post_identifier, 0),
            Fields.is_liked: post.post_identifier in liked_post_ids,
            Fields.is_saved: post.post_identifier in saved_post_ids,
            Fields.is_reported: post.post_identifier in my_report_reasons,
            Fields.report_reason: my_report_reasons.get(post.post_identifier),
            Fields.comment_count: comment_counts.get(post.post_identifier, 0),
            # Drives the "3 hours ago" label under each post (#249).
            Fields.creation_time: post.creation_time,
        }

    return state_for


@api_login_required
@ratelimit(key='user', rate='60/m', block=True)
@require_GET
def get_posts_in_feed(request, batch):
    logger.info("Endpoint get_posts_in_feed invoked by IP or User")
    # user is on request.user
    if batch < 0:
        return log_and_return_json("get_posts_in_feed", {'error': "Invalid batch parameter"}, status=400)

    relevant_posts = feed_algorithm_class.get_posts_weighted(request.user, Post)

    # Filter out posts from users the current user has blocked or who have blocked the current user
    blocked_users = request.user.blocked.all()
    blocking_users = request.user.blocked_by.all()
    relevant_posts = relevant_posts.exclude(author__in=blocked_users).exclude(author__in=blocking_users)

    relevant_posts = visible_posts(relevant_posts, request.user).select_related('author').prefetch_related('tags')

    # .exists() rather than .count() > 0 to skip the extra COUNT(*) before the
    # batch query, consistent with get_saved_posts / get_posts_for_tag.
    if relevant_posts.exists():
        batched_posts = get_queryset_batch(relevant_posts, batch, POST_BATCH_SIZE)
        interaction_state = build_post_interaction_state(request.user, batched_posts)
        posts_data = [
            {
                Fields.post_identifier: post.post_identifier,
                Fields.image_url: sign_compressed_url(post.image_url),
                # Full-res original, used as a client fallback while the async
                # Lambda-generated compressed copy is still missing (#252/#254).
                Fields.original_image_url: sign_original_url(post.image_url),
                Fields.image_blurhash: post.image_blurhash,
                Fields.is_uncompressed: post.is_uncompressed,
                Fields.author_username: post.author.username,
                **_author_identity_fields(post.author),
                Fields.caption: post.caption,
                Fields.audience: post.audience,
                Fields.comments_disabled: post.comments_disabled,
                Fields.edited_time: post.edited_time,
                **_caption_style_fields(post),
                **_post_tags(post),
                **interaction_state(post),
                # Authors see their own pending/hidden posts in feeds, so their
                # payloads carry the classification state for the client to
                # render (review-in-progress placeholder, appeal CTA, ...).
                **_author_status_fields(post, request.user),
            }
            for post in batched_posts
        ]
        return log_and_return_json("get_posts_in_feed", posts_data, safe=False)
    else:
        return log_and_return_json("get_posts_in_feed", [], safe=False)


@api_login_required
@ratelimit(key='user', rate='60/m', block=True)
@require_GET
def get_posts_for_followed_users(request, batch):
    logger.info("Endpoint get_posts_for_followed_users invoked by IP or User")
    # user is on request.user
    if batch < 0:
        return log_and_return_json("get_posts_for_followed_users", {'error': "Invalid batch parameter"}, status=400)

    # Optional group filter (issue #392): ?category=friend|family|following
    # narrows the feed to people the viewer labeled with exactly that category.
    # Absent — or present but empty (?category=) — means the whole following
    # feed, matching how make_post treats an empty audience and how clients omit
    # the query when no filter is selected.
    category_filter = request.GET.get(Fields.category) or None
    if category_filter is not None and category_filter not in FOLLOW_CATEGORIES:
        return log_and_return_json("get_posts_for_followed_users", {'error': "Invalid category"}, status=400)

    followed_users = request.user.following.all()

    if category_filter:
        categorized_ids = UserFollow.objects.filter(
            user_from=request.user, category=category_filter
        ).values_list('user_to_id', flat=True)
        followed_users = followed_users.filter(pk__in=categorized_ids)

    # Filter out users who are blocked or blocking
    blocked_users = request.user.blocked.all()
    blocking_users = request.user.blocked_by.all()
    followed_users = followed_users.exclude(pk__in=blocked_users).exclude(pk__in=blocking_users)

    if not followed_users.exists():
        return log_and_return_json("get_posts_for_followed_users", [], safe=False)

    posts_queryset = visible_posts(
        Post.objects.filter(author__in=followed_users), request.user
    ).order_by('-creation_time').select_related('author').prefetch_related('tags')
    posts_batch = get_queryset_batch(posts_queryset, batch, POST_BATCH_SIZE)
    interaction_state = build_post_interaction_state(request.user, posts_batch)

    posts_data = [
        {
            Fields.post_identifier: post.post_identifier,
            Fields.image_url: sign_compressed_url(post.image_url),
            # Full-res original, used as a client fallback while the async
            # Lambda-generated compressed copy is still missing (#252/#254).
            Fields.original_image_url: sign_original_url(post.image_url),
            Fields.image_blurhash: post.image_blurhash,
            Fields.is_uncompressed: post.is_uncompressed,
            Fields.author_username: post.author.username,
            **_author_identity_fields(post.author),
            Fields.caption: post.caption,
            Fields.audience: post.audience,
            Fields.comments_disabled: post.comments_disabled,
            Fields.edited_time: post.edited_time,
            **_caption_style_fields(post),
            **_post_tags(post),
            **interaction_state(post),
            **_author_status_fields(post, request.user),
        }
        for post in posts_batch
    ]
    logger.info(f"Get followed posts successful for user_id: {request.user.id}, batch: {batch}, count: {len(posts_data)}")
    return log_and_return_json("get_posts_for_followed_users", posts_data, safe=False)


@api_login_required
@ratelimit(key='user', rate='60/m', block=True)
@require_GET
def get_top_posts(request, batch):
    """The Top posts scoreboard (issue #558): the most-liked public posts across
    the whole app created within a rolling window (?period=day|week|month|year,
    default week), most likes first.

    Only public-audience, approved posts by public accounts are eligible — a
    scoreboard is a public ranking, so restricted-audience posts, and every post
    by a private account (issue #96), never compete even for viewers they would
    admit, and an author never sees their own pending or rejected post ranked. Everything else is the standard listing rule: visible_posts
    (hidden, shadow-banned and cross-age-band content stays out, so each age
    band gets its own board) plus the block filters.

    Ranked on the fly for now: PostLike has no timestamp, so "top in the last
    week" means posts *created* in the last week ranked by their total likes.
    The ranking stops at TOP_POSTS_LIMIT; later batches are empty."""
    logger.info("Endpoint get_top_posts invoked by IP or User")
    if batch < 0:
        return log_and_return_json("get_top_posts", {'error': "Invalid batch parameter"}, status=400)

    # Absent or empty (?period=) means the default window, matching how the
    # followed feed treats an empty ?category=.
    period = request.GET.get(Fields.period) or TOP_POST_DEFAULT_PERIOD
    if period not in TOP_POST_PERIOD_DAYS:
        return log_and_return_json("get_top_posts", {'error': "Invalid period"}, status=400)

    starting_index = batch * POST_BATCH_SIZE
    if starting_index >= TOP_POSTS_LIMIT:
        return log_and_return_json("get_top_posts", [], safe=False)

    since = timezone.now() - timedelta(days=TOP_POST_PERIOD_DAYS[period])
    blocked_users = request.user.blocked.all()
    blocking_users = request.user.blocked_by.all()
    candidates = (
        Post.objects.filter(
            audience=POST_AUDIENCE_PUBLIC, author__is_private=False, creation_time__gte=since)
        # Not yet (or never) approved by the classifier — Post.classification_status
        # is derived from these hidden reasons. Report-hiding is left to
        # visible_posts, so it stays invisible to the author as everywhere else.
        .exclude(hidden_reason__in=(
            HIDDEN_REASON_PENDING_CLASSIFICATION,
            HIDDEN_REASON_CLASSIFIER,
            HIDDEN_REASON_CLASSIFIER_FINAL,
        ))
        .exclude(author__in=blocked_users)
        .exclude(author__in=blocking_users)
    )
    ranked_posts = (
        visible_posts(candidates, request.user)
        # distinct=True for the same reason as calculate_weights: visible_posts'
        # audience filter joins the author's follow edges, and a plain Count
        # would count each like once per edge.
        .annotate(like_count=Count('postlike', distinct=True))
        # Newest first among equal like counts, then the primary key, so the
        # order is deterministic for a given state of the data. That is all
        # OFFSET paging can promise: a post whose likes change between two
        # page requests can move across the boundary, so the next page may
        # repeat or skip it. A stable paged snapshot comes with the
        # pre-computed boards (#559).
        .order_by('-like_count', '-creation_time', 'post_identifier')
        .select_related('author')
        .prefetch_related('tags')
    )

    batch_size = min(POST_BATCH_SIZE, TOP_POSTS_LIMIT - starting_index)
    batched_posts = list(ranked_posts[starting_index:starting_index + batch_size])
    interaction_state = build_post_interaction_state(request.user, batched_posts)
    posts_data = [
        {
            Fields.post_identifier: post.post_identifier,
            Fields.image_url: sign_compressed_url(post.image_url),
            # Full-res original, used as a client fallback while the async
            # Lambda-generated compressed copy is still missing (#252/#254).
            Fields.original_image_url: sign_original_url(post.image_url),
            Fields.image_blurhash: post.image_blurhash,
            Fields.is_uncompressed: post.is_uncompressed,
            Fields.author_username: post.author.username,
            **_author_identity_fields(post.author),
            Fields.caption: post.caption,
            Fields.audience: post.audience,
            Fields.comments_disabled: post.comments_disabled,
            Fields.edited_time: post.edited_time,
            **_caption_style_fields(post),
            **_post_tags(post),
            **interaction_state(post),
            **_author_status_fields(post, request.user),
        }
        for post in batched_posts
    ]
    return log_and_return_json("get_top_posts", posts_data, safe=False)


@api_login_required
@ratelimit(key='user', rate='30/m', block=True)
@require_GET
def get_top_profiles(request, batch):
    """The Top profiles scoreboard (issue #588), beside Top posts: the public
    accounts with the most followers, most first.

    All-time — it ranks each account's current follower total. Eligibility
    mirrors Top posts: private accounts (issue #96) never compete, since they
    show non-followers no counts at all; shadow-banned and cross-age-band
    accounts stay off through searchable_users, so each age band gets its own
    board; accounts blocked in either direction are dropped, as in the other
    listings. The viewer's own account competes like any other. Accounts with
    no visible followers are left off — a board of zeros ranks nothing.

    Each follower_count is counted the way the profile page counts it
    (searchable_users over the account's followers, issue #398), so a row's
    number matches the profile it opens. Ranked on the fly by follower count,
    then username, so the order is deterministic; paging is live LIMIT/OFFSET
    like Top posts. Stops at TOP_PROFILES_LIMIT; later batches are empty."""
    logger.info("Endpoint get_top_profiles invoked by IP or User")
    if batch < 0:
        return log_and_return_json("get_top_profiles", {'error': "Invalid batch parameter"}, status=400)

    starting_index = batch * TOP_PROFILES_BATCH_SIZE
    if starting_index >= TOP_PROFILES_LIMIT:
        return log_and_return_json("get_top_profiles", [], safe=False)

    candidates = searchable_users(
        PositiveOnlySocialUser.objects.filter(is_private=False), request.user
    ).exclude(pk__in=request.user.blocked.all()).exclude(pk__in=request.user.blocked_by.all())
    ranked_users = (
        candidates
        .annotate(top_follower_count=Count(
            'followers', filter=searchable_users_q(request.user, 'followers'), distinct=True))
        .filter(top_follower_count__gt=0)
        .order_by('-top_follower_count', 'username', 'pk')
    )

    batch_size = min(TOP_PROFILES_BATCH_SIZE, TOP_PROFILES_LIMIT - starting_index)
    users_data = [
        {
            Fields.username: user.username,
            Fields.identity_is_verified: user.identity_is_verified,
            **_author_identity_fields(user),
            Fields.follower_count: user.top_follower_count,
        }
        for user in ranked_users[starting_index:starting_index + batch_size]
    ]
    return log_and_return_json("get_top_profiles", users_data, safe=False)


@api_login_required
@ratelimit(key='user', rate='60/m', block=True)
@require_GET
def get_posts_for_user(request, username, batch):
    logger.info("Endpoint get_posts_for_user invoked by IP or User")

    # user is on request.user (for auth), username is for target
    if not is_valid_pattern(username, Patterns.username):
        return log_and_return_json("get_posts_for_user", {'error': "Invalid username"}, status=400)
    if batch < 0:
        return log_and_return_json("get_posts_for_user", {'error': "Invalid batch parameter"}, status=400)

    target_user = get_user_by_handle(username)
    if not target_user:
        return log_and_return_json("get_posts_for_user", {'error': "User not found"}, status=400)

    # An account in a different age band is indistinguishable from a missing
    # user (issue #329), so it cannot be confirmed by name. Reported as not
    # found rather than as an empty grid.
    if target_user != request.user and not in_same_age_band(request.user, target_user):
        return log_and_return_json("get_posts_for_user", {'error': "User not found"}, status=400)

    # Check if blocking relationship exists
    if request.user.blocked.filter(pk=target_user.pk).exists() or target_user.blocked.filter(pk=request.user.pk).exists():
        logger.info(f"Get posts for user: Blocking relationship exists for user_id: {request.user.id} and target_user_id: {target_user.id}")
        return log_and_return_json("get_posts_for_user", [], safe=False)

    relevant_posts = visible_posts(
        feed_algorithm_class.get_posts_weighted_for_user(target_user, Post), request.user
    ).prefetch_related('tags')

    # .exists() rather than .count() > 0 to skip the extra COUNT(*) before the
    # batch query, consistent with get_saved_posts / get_posts_for_tag.
    if relevant_posts.exists():
        batched_posts = get_queryset_batch(relevant_posts, batch, POST_BATCH_SIZE)
        interaction_state = build_post_interaction_state(request.user, batched_posts)
        posts_data = [
            {
                Fields.post_identifier: post.post_identifier,
                Fields.image_url: sign_compressed_url(post.image_url),
                # The full-resolution original, used by clients as a fallback when
                # the compressed copy 404s. Compression runs in an async Lambda, so
                # a just-posted (or recently hidden-pending-appeal) image can be
                # missing from the compressed bucket for a short while — without a
                # fallback those tiles render as empty grey/black boxes until the
                # user re-logs in. See issues #252 and #254.
                Fields.original_image_url: sign_original_url(post.image_url),
                Fields.image_blurhash: post.image_blurhash,
                Fields.is_uncompressed: post.is_uncompressed,
                Fields.caption: post.caption,
                **_caption_style_fields(post),
                Fields.author_username: target_user.username,
                Fields.audience: post.audience,
                Fields.comments_disabled: post.comments_disabled,
                Fields.edited_time: post.edited_time,
                **_author_identity_fields(target_user),
                **_post_tags(post),
                **interaction_state(post),
                # The author's own profile grid includes pending/hidden posts;
                # these fields let the client render their state.
                **_author_status_fields(post, request.user),
            }
            for post in batched_posts
        ]
        return log_and_return_json("get_posts_for_user", posts_data, safe=False)
    else:
        return log_and_return_json("get_posts_for_user", [], safe=False)


@api_login_required
@ratelimit(key='user', rate='60/m', block=True)
@require_GET
def get_post_details(request, post_identifier):
    logger.info("Endpoint get_post_details invoked by IP or User")
    if not is_valid_pattern(post_identifier, Patterns.uuid4):
        return log_and_return_json("get_post_details", {'error': "Invalid post identifier"}, status=400)

    # One query for both: a photo swapped in between two would come out as the old
    # photo with nothing pending, and clients would stop waiting for the new one.
    post = Post.objects.select_related('image_replacement').filter(post_identifier=post_identifier).first()
    if post is not None and can_view_post(post, request.user):
        total_likes = post.postlike_set.count()
        # The caller's own report (if any), so clients can offer "retract
        # report" with the original reason pre-filled instead of "report".
        my_report = post.postreport_set.active().filter(user=request.user).first()
        post_data = {
            Fields.post_identifier: post.post_identifier,
            Fields.image_url: sign_compressed_url(post.image_url),
            # Full-res original, used as a client fallback while the async
            # Lambda-generated compressed copy is still missing (#252/#254).
            Fields.original_image_url: sign_original_url(post.image_url),
            Fields.image_blurhash: post.image_blurhash,
            Fields.is_uncompressed: post.is_uncompressed,
            Fields.caption: post.caption,
            **_caption_style_fields(post),
            Fields.creation_time: post.creation_time,
            Fields.edited_time: post.edited_time,
            Fields.post_likes: total_likes,
            Fields.is_liked: post.postlike_set.filter(user=request.user).exists(),
            Fields.is_saved: post.savedpost_set.filter(user=request.user).exists(),
            Fields.is_reported: my_report is not None,
            Fields.report_reason: my_report.reason if my_report is not None else None,
            Fields.author_username: post.author.username,
            Fields.audience: post.audience,
            Fields.comments_disabled: post.comments_disabled,
            **_author_identity_fields(post.author),
            **_post_tags(post),
            **_author_status_fields(post, request.user),
        }
        if post.author_id == request.user.id:
            post_data[Fields.image_replacement] = _image_replacement_state(post)
        return log_and_return_json("get_post_details", post_data)
    else:
        logger.warning(f"Get post details failed: Post {post_identifier} not found")
        return log_and_return_json("get_post_details", {'error': "No post with that identifier"}, status=400)


@api_login_required
@ratelimit(key='user', rate='60/m', block=True)
@require_GET
def get_posts_for_tag(request, tag, batch):
    """Posts carrying a given #hashtag, newest first (issue #379).

    The tag feed a client opens when a user taps a #tag in a caption. Uses the
    same visibility and block rules as the other listing endpoints, so a hidden,
    pending, shadow-banned or blocked author's post never surfaces here — the
    tag is just an extra filter layered on top of visible_posts."""
    logger.info("Endpoint get_posts_for_tag invoked by IP or User")
    if not is_valid_pattern(tag, Patterns.tag):
        return log_and_return_json("get_posts_for_tag", {'error': "Invalid tag"}, status=400)
    if batch < 0:
        return log_and_return_json("get_posts_for_tag", {'error': "Invalid batch parameter"}, status=400)

    # Tags are stored lowercased, so match case-insensitively by normalizing the
    # request the same way extract_tag_names does.
    normalized_tag = tag.lower()

    blocked_users = request.user.blocked.all()
    blocking_users = request.user.blocked_by.all()
    tagged_posts = (
        Post.objects.filter(tags__name=normalized_tag)
        .exclude(author__in=blocked_users)
        .exclude(author__in=blocking_users)
    )
    relevant_posts = (
        visible_posts(tagged_posts, request.user)
        .order_by('-creation_time')
        # select_related('author') so the per-row author reads (username, avatar,
        # status) don't each issue a query; prefetch_related('tags') for the M2M.
        .select_related('author')
        .prefetch_related('tags')
    )

    # .exists() rather than .count() > 0: it avoids the extra COUNT(*) before the
    # batch query, matching get_saved_posts.
    if relevant_posts.exists():
        batched_posts = get_queryset_batch(relevant_posts, batch, POST_BATCH_SIZE)
        interaction_state = build_post_interaction_state(request.user, batched_posts)
        posts_data = [
            {
                Fields.post_identifier: post.post_identifier,
                Fields.image_url: sign_compressed_url(post.image_url),
                # Full-res original, used as a client fallback while the async
                # Lambda-generated compressed copy is still missing (#252/#254).
                Fields.original_image_url: sign_original_url(post.image_url),
                Fields.image_blurhash: post.image_blurhash,
                Fields.is_uncompressed: post.is_uncompressed,
                Fields.author_username: post.author.username,
                **_author_identity_fields(post.author),
                Fields.caption: post.caption,
                Fields.comments_disabled: post.comments_disabled,
                Fields.edited_time: post.edited_time,
                **_caption_style_fields(post),
                **_post_tags(post),
                **interaction_state(post),
                **_author_status_fields(post, request.user),
            }
            for post in batched_posts
        ]
        return log_and_return_json("get_posts_for_tag", posts_data, safe=False)
    else:
        return log_and_return_json("get_posts_for_tag", [], safe=False)


# =============================================================================
# COMMENT VIEWS
# =============================================================================

def _comments_locked_for_update(post):
    """Re-read comments_disabled under a row lock (issue #492). Call inside
    transaction.atomic() just before creating a comment/reply: lock_comments'
    UPDATE takes the same row lock, so a lock that lands while the classifier
    runs is either seen here or waits until the new comment is committed —
    never slips in between. Returns None if the post has since been deleted."""
    return (Post.objects.select_for_update(no_key=True)
            .filter(pk=post.pk)
            .values_list('comments_disabled', flat=True)
            .first())


def _post_author_still_admits(post, viewer):
    """Re-check the post author's privacy for `viewer` under the author's row
    lock (issue #96). Call inside the transaction that then writes the
    interaction — a comment or reply (alongside _comments_locked_for_update), a
    like, report, save, or their undo: set_account_privacy takes this lock, so
    an owner going private is either seen here or waits until the write is
    committed. The lock is only held for the check and the write, never across
    classification or moderation follow-up."""
    author = get_user_model().objects.select_for_update(no_key=True).get(pk=post.author_id)
    return privacy_admits(author, viewer)


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='20/h', block=True)
@require_POST
def comment_on_post(request, post_identifier):
    logger.info("Endpoint comment_on_post invoked by IP or User")
    # user is on request.user
    data = _get_json_body(request)
    if data is None:
        return log_and_return_json("comment_on_post", {'error': "Invalid JSON data"}, status=400)

    comment_text = data.get(Fields.comment_text)

    if not is_valid_pattern(post_identifier, Patterns.uuid4):
        return log_and_return_json("comment_on_post", {'error': "Invalid post_identifier"}, status=400)
    if not _is_valid_comment_text(comment_text):
        return log_and_return_json("comment_on_post", {'error': "Invalid comment text"}, status=400)
    if len(comment_text) > MAX_COMMENT_LENGTH:
        return log_and_return_json("comment_on_post", {'error': f"Comment exceeds maximum length of {MAX_COMMENT_LENGTH} characters"}, status=400)

    # Optional inline formatting (issue #318) over the plain comment text.
    body_formatting, formatting_error = validate_comment_formatting(
        data.get(Fields.body_formatting), comment_text)
    if formatting_error is not None:
        return log_and_return_json("comment_on_post", {'error': f"Invalid formatting: {formatting_error}"}, status=400)

    # Who may see the comment (issue #445). Defaults to public, mirroring posts.
    audience, audience_valid = _normalize_audience(data)
    if not audience_valid:
        return log_and_return_json("comment_on_post", {'error': f"Invalid fields {[Fields.audience]}"}, status=400)

    # Resolve and visibility-check the post before running the (expensive) AI
    # classifier, so a leaked/guessed UUID for a missing or hidden post cannot
    # trigger classifier calls (avoidable cost / billing amplification). Treat a
    # post the caller cannot see (hidden, or by a shadow-banned author) the same
    # as a missing one so its existence is not revealed.
    post = get_post_with_identifier(post_identifier)
    if post is None or not can_view_post(post, request.user):
        logger.warning(f"Comment on post failed: Post {post_identifier} not found or not visible")
        return log_and_return_json("comment_on_post", {'error': "No post with that identifier"}, status=400)

    # The author may disable commenting at creation time or lock it afterward
    # (issue #492). Existing comments stay visible; only new ones are blocked.
    if post.comments_disabled:
        logger.warning(f"Comment on post failed: Comments disabled for post {post_identifier}")
        return log_and_return_json("comment_on_post", {'error': "Comments are disabled for this post"}, status=403)

    # A final (non-appealable) rejection blocks the comment; an appealable one
    # creates it hidden pending appeal.
    text_result = text_classifier_class.is_text_positive(comment_text)
    if not text_result and not text_result.appealable:
        return log_and_return_json("comment_on_post", {
            'error': f"Text is not positive because your comment {text_result.public_reason()}. "
                     "This decision is final and cannot be appealed.",
            Fields.reason_code: text_result.public_reason_code(),
            Fields.appealable: False,
        }, status=400)

    hidden = not text_result
    # Which tiers judged the comment (issue #511), so a report-triggered
    # re-review leads with a different one.
    models_tried, model_chain_used = model_chain.record_round([], [], [text_result])

    with transaction.atomic():
        # Re-check under a row lock: the owner may have locked comments while
        # the classifier ran (issue #492).
        locked = _comments_locked_for_update(post)
        if locked is None:
            return log_and_return_json("comment_on_post", {'error': "No post with that identifier"}, status=400)
        if locked:
            logger.warning(f"Comment on post failed: Comments disabled for post {post_identifier}")
            return log_and_return_json("comment_on_post", {'error': "Comments are disabled for this post"}, status=403)
        # The author may have gone private while the classifier ran (issue #96).
        if not _post_author_still_admits(post, request.user):
            return log_and_return_json("comment_on_post", {'error': "No post with that identifier"}, status=400)

        # Create a new thread for this top-level comment
        comment_thread = post.commentthread_set.create()
        new_comment = comment_thread.comment_set.create(
            author=request.user, body=comment_text, body_formatting=body_formatting,
            audience=audience,
            hidden=hidden,
            hidden_reason=HIDDEN_REASON_CLASSIFIER if hidden else HIDDEN_REASON_NONE,
            classification_models_tried=models_tried, classification_model_chain=model_chain_used)

    response_data = {
        Fields.comment_thread_identifier: comment_thread.comment_thread_identifier,
        Fields.comment_identifier: new_comment.comment_identifier
    }
    if hidden:
        logger.info(f"Comment on post created hidden pending appeal: comment_id: {new_comment.comment_identifier} for user_id: {request.user.id}")
        response_data[Fields.hidden] = True
        response_data[Fields.hidden_reason] = HIDDEN_REASON_CLASSIFIER
        response_data[Fields.reason_code] = text_result.public_reason_code()
        response_data[Fields.appealable] = True
        response_data['message'] = (f"Your comment did not pass automated review because it "
                                    f"{text_result.public_reason()}. It is hidden for now "
                                    "but you can appeal the decision.")
    else:
        logger.info(f"Comment on post successful: post_id: {post_identifier}, comment_id: {new_comment.comment_identifier} for user_id: {request.user.id}")
        # Best-effort push to the post's author (issue #444); a comment hidden
        # pending appeal stays quiet, since nobody else can see it.
        notifications.notify_new_comment(new_comment)
    return log_and_return_json("comment_on_post", response_data, status=201)


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='20/h', block=True)
@require_POST
def reply_to_comment_thread(request, post_identifier, comment_thread_identifier):
    logger.info("Endpoint reply_to_comment_thread invoked by IP or User")
    # user is on request.user
    data = _get_json_body(request)
    if data is None:
        return log_and_return_json("reply_to_comment_thread", {'error': "Invalid JSON data"}, status=400)

    comment_text = data.get(Fields.comment_text)

    invalid_fields = []
    if not is_valid_pattern(post_identifier, Patterns.uuid4):
        invalid_fields.append(Params.post_identifier)
    if not is_valid_pattern(comment_thread_identifier, Patterns.uuid4):
        invalid_fields.append(Params.comment_thread_identifier)
    if not _is_valid_comment_text(comment_text):
        invalid_fields.append(Params.comment_text)

    if len(invalid_fields) > 0:
        return log_and_return_json("reply_to_comment_thread", {'error': f"Invalid fields {invalid_fields}"}, status=400)

    if len(comment_text) > MAX_COMMENT_LENGTH:
        return log_and_return_json("reply_to_comment_thread", {'error': f"Comment exceeds maximum length of {MAX_COMMENT_LENGTH} characters"}, status=400)

    # Optional inline formatting (issue #318) over the plain reply text.
    body_formatting, formatting_error = validate_comment_formatting(
        data.get(Fields.body_formatting), comment_text)
    if formatting_error is not None:
        return log_and_return_json("reply_to_comment_thread", {'error': f"Invalid formatting: {formatting_error}"}, status=400)

    # Who may see the reply (issue #445). Defaults to public, mirroring posts.
    audience, audience_valid = _normalize_audience(data)
    if not audience_valid:
        return log_and_return_json("reply_to_comment_thread", {'error': f"Invalid fields {[Fields.audience]}"}, status=400)

    # Resolve and visibility-check the thread/parent post before running the
    # (expensive) AI classifier, so a leaked/guessed UUID for a missing or
    # hidden thread cannot trigger classifier calls (avoidable cost / billing
    # amplification). A caller who cannot see the parent post is treated as if
    # the thread is not there so its existence is not revealed.
    try:
        comment_thread = CommentThread.objects.get(
            comment_thread_identifier=comment_thread_identifier,
            post__post_identifier=post_identifier
        )
    except CommentThread.DoesNotExist:
        return log_and_return_json("reply_to_comment_thread", {'error': "Comment thread not found for the given post"}, status=400)

    if not can_view_post(comment_thread.post, request.user):
        return log_and_return_json("reply_to_comment_thread", {'error': "Comment thread not found for the given post"}, status=400)

    # The author may disable commenting at creation time or lock it afterward
    # (issue #492). Existing comments stay visible; only new replies are blocked.
    if comment_thread.post.comments_disabled:
        logger.warning(f"Reply to comment failed: Comments disabled for post {post_identifier}")
        return log_and_return_json("reply_to_comment_thread", {'error': "Comments are disabled for this post"}, status=403)

    # A final (non-appealable) rejection blocks the reply; an appealable one
    # creates it hidden pending appeal.
    text_result = text_classifier_class.is_text_positive(comment_text)
    if not text_result and not text_result.appealable:
        return log_and_return_json("reply_to_comment_thread", {
            'error': f"Text is not positive because your reply {text_result.public_reason()}. "
                     "This decision is final and cannot be appealed.",
            Fields.reason_code: text_result.public_reason_code(),
            Fields.appealable: False,
        }, status=400)

    hidden = not text_result
    # As in comment_on_post: record which tiers judged the reply (issue #511).
    models_tried, model_chain_used = model_chain.record_round([], [], [text_result])
    with transaction.atomic():
        # Re-check under a row lock, as in comment_on_post (issue #492).
        locked = _comments_locked_for_update(comment_thread.post)
        if locked is None:
            return log_and_return_json("reply_to_comment_thread", {'error': "Comment thread not found for the given post"}, status=400)
        if locked:
            logger.warning(f"Reply to comment failed: Comments disabled for post {post_identifier}")
            return log_and_return_json("reply_to_comment_thread", {'error': "Comments are disabled for this post"}, status=403)
        # The author may have gone private while the classifier ran (issue #96).
        if not _post_author_still_admits(comment_thread.post, request.user):
            return log_and_return_json("reply_to_comment_thread", {'error': "Comment thread not found for the given post"}, status=400)

        new_comment = comment_thread.comment_set.create(
            author=request.user, body=comment_text, body_formatting=body_formatting,
            audience=audience,
            hidden=hidden,
            hidden_reason=HIDDEN_REASON_CLASSIFIER if hidden else HIDDEN_REASON_NONE,
            classification_models_tried=models_tried, classification_model_chain=model_chain_used)

    response_data = {Fields.comment_identifier: new_comment.comment_identifier}
    if hidden:
        logger.info(f"Reply created hidden pending appeal: comment_id: {new_comment.comment_identifier} for user_id: {request.user.id}")
        response_data[Fields.hidden] = True
        response_data[Fields.hidden_reason] = HIDDEN_REASON_CLASSIFIER
        response_data[Fields.reason_code] = text_result.public_reason_code()
        response_data[Fields.appealable] = True
        response_data['message'] = (f"Your reply did not pass automated review because it "
                                    f"{text_result.public_reason()}. It is hidden for now "
                                    "but you can appeal the decision.")
    else:
        logger.info(f"Reply to comment successful: comment_thread_id: {comment_thread_identifier}, comment_id: {new_comment.comment_identifier} for user_id: {request.user.id}")
        # As in comment_on_post: push to the thread's starter and the post's author (issue #444).
        notifications.notify_new_comment(new_comment)
    return log_and_return_json("reply_to_comment_thread", response_data, status=201)


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='60/m', block=True)
@require_POST
def like_comment(request, post_identifier, comment_thread_identifier, comment_identifier):
    logger.info("Endpoint like_comment invoked by IP or User")
    # user is on request.user
    invalid_fields = []
    if not is_valid_pattern(post_identifier, Patterns.uuid4):
        invalid_fields.append(Params.post_identifier)
    if not is_valid_pattern(comment_thread_identifier, Patterns.uuid4):
        invalid_fields.append(Params.comment_thread_identifier)
    if not is_valid_pattern(comment_identifier, Patterns.uuid4):
        invalid_fields.append(Params.comment_identifier)
    if len(invalid_fields) > 0:
        return log_and_return_json("like_comment", {'error': f"Invalid fields {invalid_fields}"}, status=400)

    try:
        comment = Comment.objects.get(
            comment_identifier=comment_identifier,
            comment_thread__comment_thread_identifier=comment_thread_identifier,
            comment_thread__post__post_identifier=post_identifier
        )
    except Comment.DoesNotExist:
        logger.warning(f"Like comment failed: Comment {comment_identifier} not found")
        return log_and_return_json("like_comment", {'error': "Comment not found"}, status=400)

    # A comment from a different age band is treated as absent, so cross-band
    # interaction cannot be smuggled in via known ids (issue #329). Both the
    # comment's author and its post's author must share the caller's band, so
    # even an inconsistent legacy record (a cross-band comment on a post) stays
    # unreachable. A comment on a private account's post is equally out of reach
    # for a non-follower (issue #96), who cannot see the post it sits on.
    # Check and write in one transaction under the post author's row
    # lock, which set_account_privacy also takes: an owner going private
    # is either seen here or waits until this commits (issue #96).
    with transaction.atomic():
        if not in_same_age_band(comment.author, request.user) \
                or not in_same_age_band(comment.comment_thread.post.author, request.user) \
                or not _post_author_still_admits(comment.comment_thread.post, request.user) \
                or not audience_admits(comment, request.user):
            logger.warning(f"Like comment failed: Comment {comment_identifier} not visible to user_id: {request.user.id}")
            return log_and_return_json("like_comment", {'error': "Comment not found"}, status=400)

        if comment.author == request.user:
            logger.warning(f"Like comment failed: Cannot like own comment for user_id: {request.user.id}")
            return log_and_return_json("like_comment", {'error': "Cannot like own comment"}, status=400)

        like, created = comment.commentlike_set.get_or_create(user=request.user)
    if not created:
        logger.warning(f"Like comment failed: Already liked for user_id: {request.user.id} on comment: {comment_identifier}")
        return log_and_return_json("like_comment", {'error': "Already liked comment"}, status=400)

    logger.info(f"Like comment successful: comment_id: {comment_identifier} for user_id: {request.user.id}")
    notifications.notify_comment_like(comment, request.user)
    return log_and_return_json("like_comment", {'message': 'Comment liked'})


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='60/m', block=True)
@require_POST  # Or @require_DELETE
def unlike_comment(request, post_identifier, comment_thread_identifier, comment_identifier):
    logger.info("Endpoint unlike_comment invoked by IP or User")
    # user is on request.user
    invalid_fields = []
    if not is_valid_pattern(post_identifier, Patterns.uuid4):
        invalid_fields.append(Params.post_identifier)
    if not is_valid_pattern(comment_thread_identifier, Patterns.uuid4):
        invalid_fields.append(Params.comment_thread_identifier)
    if not is_valid_pattern(comment_identifier, Patterns.uuid4):
        invalid_fields.append(Params.comment_identifier)
    if len(invalid_fields) > 0:
        return log_and_return_json("unlike_comment", {'error': f"Invalid fields {invalid_fields}"}, status=400)

    try:
        comment = Comment.objects.get(
            comment_identifier=comment_identifier,
            comment_thread__comment_thread_identifier=comment_thread_identifier,
            comment_thread__post__post_identifier=post_identifier
        )
    except Comment.DoesNotExist:
        logger.warning(f"Unlike comment failed: Comment {comment_identifier} not found")
        return log_and_return_json("unlike_comment", {'error': "Comment not found"}, status=400)

    # Treat a cross-band comment as absent (issue #329) so the "not liked yet"
    # vs "no such comment" responses cannot be used as an existence oracle.
    # A comment on a private account's post is equally absent for a non-follower
    # (issue #96), even one who interacted before the account went private.
    # Check and write in one transaction under the post author's row
    # lock, which set_account_privacy also takes: an owner going private
    # is either seen here or waits until this commits (issue #96).
    with transaction.atomic():
        if not in_same_age_band(comment.author, request.user) \
                or not in_same_age_band(comment.comment_thread.post.author, request.user) \
                or not _post_author_still_admits(comment.comment_thread.post, request.user) \
                or not audience_admits(comment, request.user):
            logger.warning(f"Unlike comment failed: Comment {comment_identifier} not visible to user_id: {request.user.id}")
            return log_and_return_json("unlike_comment", {'error': "Comment not found"}, status=400)

        if comment.author == request.user:
            logger.warning(f"Unlike comment failed: Cannot unlike own comment for user_id: {request.user.id}")
            return log_and_return_json("unlike_comment", {'error': "Cannot unlike own comment"}, status=400)

        deleted_count, _ = comment.commentlike_set.filter(user=request.user).delete()
    if deleted_count == 0:
        logger.warning(f"Unlike comment failed: Comment not liked yet for user_id: {request.user.id} on comment: {comment_identifier}")
        return log_and_return_json("unlike_comment", {'error': "Comment not liked yet"}, status=400)

    logger.info(f"Unlike comment successful: comment_id: {comment_identifier} for user_id: {request.user.id}")
    return log_and_return_json("unlike_comment", {'message': 'Comment unliked'})


@api_login_required
@ratelimit(key='user', rate='60/m', block=True)
@require_GET
def get_comment_likers(request, post_identifier, comment_thread_identifier, comment_identifier, batch):
    """The users who liked one of the requester's own comments (issue #478).

    Owner-only in the same way get_post_likers is: the lookup is scoped to
    request.user's comments, so somebody else's comment is reported exactly like
    a nonexistent one. No audience or age-band check is needed on top of that —
    the caller authored the comment, and the author is always admitted to their
    own content.
    """
    logger.info("Endpoint get_comment_likers invoked by IP or User")
    invalid_fields = []
    if not is_valid_pattern(post_identifier, Patterns.uuid4):
        invalid_fields.append(Params.post_identifier)
    if not is_valid_pattern(comment_thread_identifier, Patterns.uuid4):
        invalid_fields.append(Params.comment_thread_identifier)
    if not is_valid_pattern(comment_identifier, Patterns.uuid4):
        invalid_fields.append(Params.comment_identifier)
    if len(invalid_fields) > 0:
        return log_and_return_json("get_comment_likers", {'error': f"Invalid fields {invalid_fields}"}, status=400)
    if batch < 0:
        return log_and_return_json("get_comment_likers", {'error': "Invalid batch parameter"}, status=400)

    try:
        comment = request.user.comment_set.get(
            comment_identifier=comment_identifier,
            comment_thread__comment_thread_identifier=comment_thread_identifier,
            comment_thread__post__post_identifier=post_identifier
        )
    except Comment.DoesNotExist:
        logger.warning(f"Get comment likers failed: Comment {comment_identifier} not found for user_id: {request.user.id}")
        return log_and_return_json("get_comment_likers",
                                   {'error': "No comment with that identifier by that user"}, status=400)

    users_data = _liker_batch(CommentLike.objects.filter(comment=comment), request.user, batch)
    logger.info(f"Get comment likers successful: comment_id: {comment_identifier} count: {len(users_data)} "
                f"for user_id: {request.user.id}")
    return log_and_return_json("get_comment_likers", users_data, safe=False)


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='30/h', block=True)
@require_POST  # Or @require_DELETE
def delete_comment(request, post_identifier, comment_thread_identifier, comment_identifier):
    logger.info("Endpoint delete_comment invoked by IP or User")
    # user is on request.user
    invalid_fields = []
    if not is_valid_pattern(post_identifier, Patterns.uuid4):
        invalid_fields.append(Params.post_identifier)
    if not is_valid_pattern(comment_thread_identifier, Patterns.uuid4):
        invalid_fields.append(Params.comment_thread_identifier)
    if not is_valid_pattern(comment_identifier, Patterns.uuid4):
        invalid_fields.append(Params.comment_identifier)
    if len(invalid_fields) > 0:
        return log_and_return_json("delete_comment", {'error': f"Invalid fields {invalid_fields}"}, status=400)

    try:
        comment = Comment.objects.select_related('comment_thread__post').get(
            comment_identifier=comment_identifier,
            comment_thread__comment_thread_identifier=comment_thread_identifier,
            comment_thread__post__post_identifier=post_identifier
        )
    except Comment.DoesNotExist:
        logger.warning(f"Delete comment failed: Comment {comment_identifier} not found")
        return log_and_return_json("delete_comment", {'error': "Comment not found"}, status=400)

    # A comment's author may always delete it. A post's author may also delete
    # other people's comments on their post (issue #603) so they can moderate
    # their own comment section — but only comments they can actually see there.
    # A hidden comment (possibly under appeal) or one from a shadow-banned or
    # audience-excluded commenter is not theirs to remove, and refusing it the
    # same way as a stranger's keeps this from probing what they are not shown.
    is_comment_author = comment.author_id == request.user.id
    is_post_author = comment.comment_thread.post.author_id == request.user.id
    if not is_comment_author and not (
            is_post_author
            and visible_comments(Comment.objects.filter(pk=comment.pk), request.user).exists()):
        logger.warning(f"Delete comment failed: Unauthorized for user_id: {request.user.id} on comment: {comment_identifier}")
        return log_and_return_json("delete_comment", {'error': "Not authorized to delete comment"}, status=400)

    comment.delete()
    logger.info(f"Delete comment successful: comment_id: {comment_identifier} for user_id: {request.user.id} "
                f"({'author' if is_comment_author else 'post author'})")
    return log_and_return_json("delete_comment", {'message': 'Comment deleted'})


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='20/h', block=True)
@require_POST
def edit_comment(request, post_identifier, comment_thread_identifier, comment_identifier):
    """Author-only: replace a comment's (or reply's) text and formatting
    (issue #462).

    Judged inline by the text cascade like a new comment, but any rejection
    refuses the edit and keeps the original: a comment that already passed is
    never swapped for, or hidden behind, text that did not. The comment keeps
    its audience. A comment on a post whose author has turned commenting off
    (#492) is frozen as it stands, and so is one that is hidden or whose report
    review is still open."""
    logger.info("Endpoint edit_comment invoked by IP or User")
    data = _get_json_body(request)
    # Any JSON value decodes; only an object has the fields an edit reads.
    if not isinstance(data, dict):
        return log_and_return_json("edit_comment", {'error': "Invalid JSON data"}, status=400)
    invalid_fields = []
    if not is_valid_pattern(post_identifier, Patterns.uuid4):
        invalid_fields.append(Params.post_identifier)
    if not is_valid_pattern(comment_thread_identifier, Patterns.uuid4):
        invalid_fields.append(Params.comment_thread_identifier)
    if not is_valid_pattern(comment_identifier, Patterns.uuid4):
        invalid_fields.append(Params.comment_identifier)
    if len(invalid_fields) > 0:
        return log_and_return_json("edit_comment", {'error': f"Invalid fields {invalid_fields}"}, status=400)

    comment_text = data.get(Fields.comment_text)
    if not _is_valid_comment_text(comment_text):
        return log_and_return_json("edit_comment", {'error': "Invalid comment text"}, status=400)
    if len(comment_text) > MAX_COMMENT_LENGTH:
        return log_and_return_json("edit_comment", {'error': f"Comment exceeds maximum length of {MAX_COMMENT_LENGTH} characters"}, status=400)
    # Formatting spans index into the text, so they are always resent with it;
    # omitting them means the edited comment is plain.
    body_formatting, formatting_error = validate_comment_formatting(
        data.get(Fields.body_formatting), comment_text)
    if formatting_error is not None:
        return log_and_return_json("edit_comment", {'error': f"Invalid formatting: {formatting_error}"}, status=400)

    # Someone else's comment answers exactly like a missing one, so the
    # endpoint can't be used to probe whose comment an identifier names.
    comment = (Comment.objects.select_related('comment_thread__post')
               .filter(comment_identifier=comment_identifier,
                       comment_thread__comment_thread_identifier=comment_thread_identifier,
                       comment_thread__post__post_identifier=post_identifier,
                       author=request.user)
               .first())
    post = comment.comment_thread.post if comment is not None else None
    # A post the author can no longer see (hidden, blocked, gone private) is
    # treated as missing, as when commenting on it.
    if comment is None or not can_view_post(post, request.user):
        logger.warning(f"Edit comment failed: Comment {comment_identifier} not found for user_id: {request.user.id}")
        return log_and_return_json("edit_comment", {'error': "Comment not found"}, status=400)

    if post.comments_disabled:
        return log_and_return_json("edit_comment", {'error': "Comments are disabled for this post"}, status=403)
    if comment.hidden:
        return log_and_return_json("edit_comment", {'error': "This comment can't be edited right now"}, status=409)
    if _under_open_review(comment):
        return log_and_return_json("edit_comment", {'error': "This comment can't be edited while it is being reviewed"}, status=409)
    if comment_text != comment.body and _review_decided(comment):
        return log_and_return_json("edit_comment", {'error': "This comment's text can't be changed after a moderator has reviewed it"}, status=409)

    if comment_text == comment.body and body_formatting == comment.body_formatting:
        return log_and_return_json("edit_comment", {
            Fields.body: comment.body,
            Fields.body_formatting: comment.body_formatting,
            Fields.edited_time: comment.edited_time,
        })

    # Only the text is judged — formatting is presentation over the same
    # characters — so a formatting-only change skips the classifier.
    if comment_text != comment.body:
        text_result = text_classifier_class.is_text_positive(comment_text)
        if text_result.provider_failure:
            return log_and_return_json("edit_comment", {'error': "Your edit couldn't be reviewed right now. Please try again."}, status=503)
        if not text_result:
            logger.warning(f"Edit comment failed: Text rejected by the classifier for user_id: {request.user.id}")
            return _rejected_edit_response("edit_comment", "comment", text_result)
    else:
        text_result = None

    with transaction.atomic():
        # Re-check what the classifier's run could have changed: the owner
        # locking comments (#492) or going private (#96), or the comment being
        # hidden or deleted.
        locked_comments = _comments_locked_for_update(post)
        if locked_comments is None:
            return log_and_return_json("edit_comment", {'error': "Comment not found"}, status=400)
        if locked_comments:
            return log_and_return_json("edit_comment", {'error': "Comments are disabled for this post"}, status=403)
        if not _post_author_still_admits(post, request.user):
            return log_and_return_json("edit_comment", {'error': "Comment not found"}, status=400)
        # The post may have been hidden (or its author banned or blocked)
        # while the classifier ran; re-read it now that its row is locked and
        # refuse the edit if the commenter can no longer see it.
        current_post = Post.objects.select_related('author').filter(pk=post.pk).first()
        if current_post is None or not can_view_post(current_post, request.user):
            return log_and_return_json("edit_comment", {'error': "Comment not found"}, status=400)
        # The content row lock every review transition also takes first
        # (moderation.lock_reviewed_content): held from these checks through
        # the write, no review can open or escalate in between.
        locked = Comment.objects.select_for_update(no_key=True).filter(pk=comment.pk, hidden=False).first()
        if (locked is None or _under_open_review(locked)
                or (text_result is not None and _review_decided(locked))
                # Classification was skipped because the text matched the body
                # read before the lock; if another edit has since changed it,
                # saving would restore unjudged old text under the new text's
                # model chain (and past any decision made on it).
                or (text_result is None and comment_text != locked.body)):
            return log_and_return_json("edit_comment", {'error': "This comment can't be edited right now"}, status=409)
        update_fields = ['body', 'body_formatting', 'edited_time', 'updated_time']
        previous_body = locked.body
        locked.body = comment_text
        locked.body_formatting = body_formatting
        locked.edited_time = timezone.now()
        if text_result is not None:
            # New text is new content: a fresh model chain, as for a new
            # comment (issue #511).
            locked.classification_models_tried, locked.classification_model_chain = \
                model_chain.record_round([], [], [text_result])
            update_fields.extend(model_chain.CHAIN_FIELDS)
        locked.save(update_fields=update_fields)

    # Only people the edit newly tags hear about it (issue #635).
    notifications.notify_edited_comment_mentions(locked, previous_text=previous_body)

    logger.info(f"Comment edited: comment_id: {comment_identifier} by user_id: {request.user.id}")
    return log_and_return_json("edit_comment", {
        Fields.body: locked.body,
        Fields.body_formatting: locked.body_formatting,
        Fields.edited_time: locked.edited_time,
    })


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='30/h', block=True)
@require_POST
def set_comment_audience(request, post_identifier, comment_thread_identifier, comment_identifier):
    """Author-only: change who may see an existing comment or reply (issue #650).

    Like set_post_audience, only the audience is written. Unlike an edit it
    stays available when the post's author has turned commenting off (#492) or
    the commenter can no longer see the post: as with deleting, a commenter
    keeps control of who sees what they wrote. Someone else's comment answers
    exactly like a missing one."""
    logger.info("Endpoint set_comment_audience invoked by IP or User")
    invalid_fields = []
    if not is_valid_pattern(post_identifier, Patterns.uuid4):
        invalid_fields.append(Params.post_identifier)
    if not is_valid_pattern(comment_thread_identifier, Patterns.uuid4):
        invalid_fields.append(Params.comment_thread_identifier)
    if not is_valid_pattern(comment_identifier, Patterns.uuid4):
        invalid_fields.append(Params.comment_identifier)
    audience = _required_audience(request)
    if audience is None:
        invalid_fields.append(Fields.audience)
    if len(invalid_fields) > 0:
        return log_and_return_json("set_comment_audience", {'error': f"Invalid fields {invalid_fields}"}, status=400)

    if not request.user.comment_set.filter(
            comment_identifier=comment_identifier,
            comment_thread__comment_thread_identifier=comment_thread_identifier,
            comment_thread__post__post_identifier=post_identifier,
    ).update(audience=audience):
        logger.warning(f"Set comment audience failed: Comment {comment_identifier} not found for user_id: {request.user.id}")
        return log_and_return_json("set_comment_audience", {'error': "Comment not found"}, status=400)

    logger.info(f"Comment audience changed: comment_id: {comment_identifier} by user_id: {request.user.id}")
    return log_and_return_json("set_comment_audience", {Fields.audience: audience})


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='20/h', block=True)
@require_POST
def report_comment(request, post_identifier, comment_thread_identifier, comment_identifier):
    logger.info("Endpoint report_comment invoked by IP or User")
    # user is on request.user
    data = _get_json_body(request)
    if data is None:
        return log_and_return_json("report_comment", {'error': "Invalid JSON data"}, status=400)

    reason = data.get(Fields.reason)

    invalid_fields = []
    if not is_valid_pattern(post_identifier, Patterns.uuid4):
        invalid_fields.append(Params.post_identifier)
    if not is_valid_pattern(comment_thread_identifier, Patterns.uuid4):
        invalid_fields.append(Params.comment_thread_identifier)
    if not is_valid_pattern(comment_identifier, Patterns.uuid4):
        invalid_fields.append(Params.comment_identifier)
    if not reason or not is_valid_pattern(reason, Patterns.alphanumeric_with_special_chars):
        invalid_fields.append(Params.reason)
    if len(invalid_fields) > 0:
        return log_and_return_json("report_comment", {'error': f"Invalid fields {invalid_fields}"}, status=400)

    try:
        comment = Comment.objects.get(
            comment_identifier=comment_identifier,
            comment_thread__comment_thread_identifier=comment_thread_identifier,
            comment_thread__post__post_identifier=post_identifier
        )
    except Comment.DoesNotExist:
        logger.warning(f"Report comment failed: Comment {comment_identifier} not found")
        return log_and_return_json("report_comment", {'error': "Comment not found"}, status=400)

    # A comment from a different age band is treated as absent, so cross-band
    # interaction cannot be smuggled in via known ids (issue #329). Both the
    # comment's author and its post's author must share the caller's band, so
    # even an inconsistent legacy record (a cross-band comment on a post) stays
    # unreachable. A comment on a private account's post is equally out of reach
    # for a non-follower (issue #96), who cannot see the post it sits on.
    # Check and write in one transaction under the post author's row
    # lock, which set_account_privacy also takes: an owner going private
    # is either seen here or waits until this commits (issue #96).
    with transaction.atomic():
        if not in_same_age_band(comment.author, request.user) \
                or not in_same_age_band(comment.comment_thread.post.author, request.user) \
                or not _post_author_still_admits(comment.comment_thread.post, request.user) \
                or not audience_admits(comment, request.user):
            logger.warning(f"Report comment failed: Comment {comment_identifier} not visible to user_id: {request.user.id}")
            return log_and_return_json("report_comment", {'error': "Comment not found"}, status=400)

        # The comment's row next (issue #462), so the report and the review
        # it opens or advances commit together under the lock an edit holds
        # through its final check and save. After the author lock above — the
        # order edit_comment takes them in too.
        if moderation.lock_reviewed_content(comment=comment) is None:
            return log_and_return_json("report_comment", {'error': "Comment not found"}, status=400)

        if comment.author == request.user:
            logger.warning(f"Report comment failed: Cannot report own comment for user_id: {request.user.id}")
            return log_and_return_json("report_comment", {'error': "Cannot report own comment"}, status=400)

        if comment.commentreport_set.active().filter(user=request.user).exists():
            logger.warning(f"Report comment failed: Already reported by user_id: {request.user.id}")
            return log_and_return_json("report_comment", {'error': "Cannot report comment twice"}, status=400)

        if moderation.daily_report_limit_reached(request.user):
            logger.warning(f"Report comment failed: Daily report limit reached by user_id: {request.user.id}")
            return log_and_return_json("report_comment", {'error': "Daily report limit reached"}, status=400)

        comment.commentreport_set.create(user=request.user, reason=reason)
        # As for posts, a report never hides a comment (issue #467) — it opens
        # a moderation review of the comment itself. See moderation.py.
        review, opened = moderation.advance_review(comment=comment)
    logger.info(f"Report comment successful: comment_id: {comment_identifier} by user_id: {request.user.id}")
    moderation.queue_opened_review(review, opened)

    return log_and_return_json("report_comment", {'message': 'Comment reported'})


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='20/h', block=True)
@require_POST
def retract_report_comment(request, post_identifier, comment_thread_identifier, comment_identifier):
    logger.info("Endpoint retract_report_comment invoked by IP or User")
    # user is on request.user
    invalid_fields = []
    if not is_valid_pattern(post_identifier, Patterns.uuid4):
        invalid_fields.append(Params.post_identifier)
    if not is_valid_pattern(comment_thread_identifier, Patterns.uuid4):
        invalid_fields.append(Params.comment_thread_identifier)
    if not is_valid_pattern(comment_identifier, Patterns.uuid4):
        invalid_fields.append(Params.comment_identifier)
    if len(invalid_fields) > 0:
        return log_and_return_json("retract_report_comment", {'error': f"Invalid fields {invalid_fields}"}, status=400)

    try:
        comment = Comment.objects.get(
            comment_identifier=comment_identifier,
            comment_thread__comment_thread_identifier=comment_thread_identifier,
            comment_thread__post__post_identifier=post_identifier
        )
    except Comment.DoesNotExist:
        logger.warning(f"Retract report comment failed: Comment {comment_identifier} not found")
        return log_and_return_json("retract_report_comment", {'error': "Comment not found"}, status=400)

    # Treat a cross-band comment as absent (issue #329) so the "not reported
    # yet" vs "no such comment" responses cannot be used as an existence oracle.
    # A comment on a private account's post is equally absent for a non-follower
    # (issue #96), even one who interacted before the account went private.
    # Check and write in one transaction under the post author's row
    # lock, which set_account_privacy also takes: an owner going private
    # is either seen here or waits until this commits (issue #96).
    with transaction.atomic():
        if not in_same_age_band(comment.author, request.user) \
                or not in_same_age_band(comment.comment_thread.post.author, request.user) \
                or not _post_author_still_admits(comment.comment_thread.post, request.user) \
                or not audience_admits(comment, request.user):
            logger.warning(f"Retract report comment failed: Comment {comment_identifier} not visible to user_id: {request.user.id}")
            return log_and_return_json("retract_report_comment", {'error': "Comment not found"}, status=400)

        # Stamped, not deleted, exactly as for posts (issue #467).
        retracted_count = comment.commentreport_set.active().filter(user=request.user).update(
            retracted_time=timezone.now())
    if retracted_count == 0:
        logger.warning(f"Retract report comment failed: Comment not reported by user_id: {request.user.id}")
        return log_and_return_json("retract_report_comment", {'error': "Comment not reported yet"}, status=400)

    logger.info(f"Comment report retracted: comment_id: {comment_identifier} by user_id: {request.user.id}")

    # As for posts, a retraction never un-hides anything (issue #467); it only
    # clears an escalation nobody is still reporting.
    moderation.withdraw_report(comment=comment)

    return log_and_return_json("retract_report_comment", {'message': 'Comment report retracted'})


@api_login_required  # Original had @login_required
@ratelimit(key='user', rate='60/m', block=True)
@require_GET
def get_comments_for_post(request, post_identifier, batch):
    logger.info("Endpoint get_comments_for_post invoked by IP or User")
    if not is_valid_pattern(post_identifier, Patterns.uuid4):
        return log_and_return_json("get_comments_for_post", {'error': "Invalid post identifier"}, status=400)
    if batch < 0:
        return log_and_return_json("get_comments_for_post", {'error': "Invalid batch parameter"}, status=400)

    # Optional group filter (issue #445): ?category=following|friend|family keeps
    # only threads with a visible comment by an author the viewer labeled with
    # exactly that category — the followed-feed toggle applied to comments.
    category_filter = request.GET.get(Fields.category) or None
    if category_filter is not None and category_filter not in FOLLOW_CATEGORIES:
        return log_and_return_json("get_comments_for_post", {'error': "Invalid category"}, status=400)

    post = get_post_with_identifier(post_identifier)
    if not post or not can_view_post(post, request.user):
        logger.warning(f"Get comments for post failed: Post {post_identifier} not found or not visible")
        return log_and_return_json("get_comments_for_post", {'error': "No post with that identifier"}, status=400)

    comment_threads = visible_comment_threads(post.commentthread_set.all(), request.user, category_filter)

    relevant_comment_threads = feed_algorithm_class.get_comment_threads_weighted_for_post(comment_threads)

    # DB-level LIMIT/OFFSET (not get_batch, whose len() evaluates every ranked
    # thread): the post page pages through all thread batches, so each request
    # must cost one batch, not the whole post. An empty batch serializes to [].
    batched_comment_threads = get_queryset_batch(
        relevant_comment_threads, batch, COMMENT_THREAD_BATCH_SIZE)
    data = [{Fields.comment_thread_identifier: ct.comment_thread_identifier} for ct in batched_comment_threads]
    return log_and_return_json("get_comments_for_post", data, safe=False)


@api_login_required  # Original had @login_required
@ratelimit(key='user', rate='60/m', block=True)
@require_GET
def get_comments_for_thread(request, comment_thread_identifier, batch):
    logger.info("Endpoint get_comments_for_thread invoked by IP or User")
    if not is_valid_pattern(comment_thread_identifier, Patterns.uuid4):
        return log_and_return_json("get_comments_for_thread", {'error': "Invalid comment thread identifier"}, status=400)
    if batch < 0:
        return log_and_return_json("get_comments_for_thread", {'error': "Invalid batch parameter"}, status=400)

    # Optional group filter (issue #445): ?category=following|friend|family
    # narrows the comments to authors the viewer labeled with exactly that
    # category — the same toggle the followed feed offers. Absent/empty means the
    # whole (audience-permitted) comment list, matching the feed's behavior.
    category_filter = request.GET.get(Fields.category) or None
    if category_filter is not None and category_filter not in FOLLOW_CATEGORIES:
        return log_and_return_json("get_comments_for_thread", {'error': "Invalid category"}, status=400)

    comment_thread = get_comment_thread_with_identifier(comment_thread_identifier)
    if not comment_thread or not can_view_post(comment_thread.post, request.user):
        logger.warning(f"Get comments for thread failed: Thread {comment_thread_identifier} not found or not visible")
        return log_and_return_json("get_comments_for_thread", {'error': "No comment thread with that identifier"}, status=400)

    # Resolve the ids the viewer may see first, then rank a clean queryset built
    # from those ids. Feeding the visible_comments queryset (which carries the
    # audience-join fan-out) straight into the like-count weighting would inflate
    # the counts, so we go through ids exactly like visible_comment_threads does.
    # The values_list is passed straight into __in as a subquery (not
    # materialized), so the ids never round-trip through Python.
    visible_comment_ids = visible_comments(
        comment_thread.comment_set.all(), request.user, category_filter
    ).values_list('comment_identifier', flat=True)
    # select_related('author') so serializing author_username and the author's
    # profile photo per comment does not fan out into a query per row.
    comments = Comment.objects.filter(
        comment_identifier__in=visible_comment_ids
    ).select_related('author')
    relevant_comments = feed_algorithm_class.get_comments_weighted_for_thread(comments)

    # DB-level LIMIT/OFFSET (not get_batch, whose len() evaluates the whole
    # thread): the post page pages through every comment batch, so a thread of
    # N comments must not repeat a full-thread query N/30 times.
    batched_comments = get_queryset_batch(relevant_comments, batch, COMMENT_BATCH_SIZE)
    # Single query to find which of these comments the requesting user has liked,
    # avoiding an N+1 .exists() call per comment.
    liked_comment_ids = set(
        request.user.commentlike_set
        .filter(comment__in=batched_comments)
        .values_list('comment_id', flat=True)
    )
    # The caller's own report reason per comment (single query, like the likes
    # set above), so clients can offer "retract report" with the original
    # reason pre-filled instead of "report".
    my_report_reasons = dict(
        request.user.commentreport_set.active()
        .filter(comment__in=batched_comments)
        .values_list('comment_id', 'reason')
    )
    # Like counts for the whole batch in one grouped query, so we avoid a
    # per-comment COUNT (N+1) inside the comprehension below.
    like_counts = dict(
        CommentLike.objects
        .filter(comment__in=batched_comments)
        .values('comment_id')
        .annotate(count=Count('comment_id'))
        .values_list('comment_id', 'count')
    )
    comments_data = [
        {
            Fields.comment_identifier: comment.comment_identifier,
            Fields.body: comment.body,
            Fields.body_formatting: comment.body_formatting,
            Fields.audience: comment.audience,
            Fields.author_username: comment.author.username,
            **_author_identity_fields(comment.author),
            Fields.creation_time: comment.creation_time,
            Fields.updated_time: comment.updated_time,
            Fields.edited_time: comment.edited_time,
            Fields.comment_likes: like_counts.get(comment.comment_identifier, 0),
            Fields.is_liked: comment.comment_identifier in liked_comment_ids,
            Fields.is_reported: comment.comment_identifier in my_report_reasons,
            Fields.report_reason: my_report_reasons.get(comment.comment_identifier)
        }
        for comment in batched_comments
    ]
    return log_and_return_json("get_comments_for_thread", comments_data, safe=False)


# =============================================================================
# PUBLIC (SIGNED-OUT) SHARE VIEWS — issue #381
# =============================================================================
#
# A shared link (`https://smiling.social/post/<id>`, optionally with a
# `#comment-<id>` fragment) has to open something usable for a recipient who has
# no account. These endpoints are the read-only, unauthenticated half of that:
# the post, its comment threads, and an HTML document a link-preview crawler can
# unfurl.
#
# Every one of them resolves visibility against `PUBLIC_VIEWER` rather than
# `request.user`, so the answer does not depend on who is asking — a signed-in
# browser, a signed-out one, and Slack's crawler all get identical bytes. That
# makes the public surface exactly: not hidden, not pending, not a
# final-rejection tombstone, author not shadow banned, `audience` public, and
# author not a verified minor. Anything else is reported as 404 (or, from the
# preview endpoints, the generic site card), the same as a
# post that never existed, so the endpoints cannot be used to probe moderation
# state or enumerate restricted-audience posts.
#
# They are rate limited by client IP (there is no user to key on) and never
# serialize per-viewer state (is_liked / is_saved / is_reported / report_reason)
# or the author-only classification fields — there is no viewer to have it.

# Comment exposure for the `#comment-<id>` fragment shipped in Scope A (#34):
# the public view serves the *containing thread*, batched exactly like the
# signed-in view, and the fragment is resolved client-side by scrolling to that
# comment. Serving a single comment in isolation would strip the conversation a
# shared reply only makes sense inside of, and would need its own endpoint to
# say "this comment lives in that thread" anyway. Batched, not exhaustive: the
# client pages through thread batches to find a shared comment (see
# PostDetailPage), so these stay ordinary paginated listings.

def _public_post_fields(post, post_likes=None):
    """A post serialized for a signed-out viewer.

    The signed-in payload minus everything that is about the viewer: no
    like/save/report flags (nobody to have them) and no author-only
    classification status (a public post is approved by construction).

    `post_likes` lets a list caller pass a count it already fetched for the
    whole batch in one grouped query (get_public_posts_for_user); left None, the
    single-post caller counts here."""
    return {
        Fields.post_identifier: post.post_identifier,
        Fields.image_url: sign_compressed_url(post.image_url),
        # Full-res original, used as a client fallback while the async
        # Lambda-generated compressed copy is still missing (#252/#254).
        Fields.original_image_url: sign_original_url(post.image_url),
        Fields.image_blurhash: post.image_blurhash,
        Fields.is_uncompressed: post.is_uncompressed,
        Fields.caption: post.caption,
        **_caption_style_fields(post),
        Fields.creation_time: post.creation_time,
        Fields.edited_time: post.edited_time,
        Fields.post_likes: post.postlike_set.count() if post_likes is None else post_likes,
        Fields.author_username: post.author.username,
        Fields.audience: post.audience,
        Fields.comments_disabled: post.comments_disabled,
        **_author_identity_fields(post.author),
        **_post_tags(post),
    }


def _get_public_post(post_identifier):
    """The post behind a shared link, or None when it is missing or not public.

    Collapsing "no such post" and "not publicly visible" into one None is the
    point: callers turn both into the same 404 (or generic preview card)."""
    if not is_valid_pattern(post_identifier, Patterns.uuid4):
        return None
    post = get_post_with_identifier(post_identifier)
    if post is None or not can_view_post(post, PUBLIC_VIEWER):
        return None
    return post


@ratelimit(key=_get_client_ip, rate='60/m', block=True)
@require_GET
def get_public_post_details(request, post_identifier):
    """A shared post, for a recipient who is not logged in (issue #381)."""
    logger.info("Endpoint get_public_post_details invoked by IP")
    post = _get_public_post(post_identifier)
    if post is None:
        # No explicit warning here: log_and_return_json already logs one for any
        # status >= 400, and on an unauthenticated endpoint a 404 is a routine
        # outcome anyone can trigger at will (a link to a deleted post, a probed
        # uuid). Logging it twice at warning level is how a real signal gets
        # buried. Same below, and in the other public views.
        return log_and_return_json(
            "get_public_post_details", {'error': "No post with that identifier"}, status=404)
    return log_and_return_json("get_public_post_details", _public_post_fields(post))


@ratelimit(key=_get_client_ip, rate='60/m', block=True)
@require_GET
def get_public_comments_for_post(request, post_identifier, batch):
    """Comment threads on a shared post, for a signed-out viewer.

    No `?category=` filter: the relationship toggle (issue #445) is meaningless
    without a viewer to have relationships."""
    logger.info("Endpoint get_public_comments_for_post invoked by IP")
    if batch < 0:
        return log_and_return_json(
            "get_public_comments_for_post", {'error': "Invalid batch parameter"}, status=400)

    post = _get_public_post(post_identifier)
    if post is None:
        return log_and_return_json(
            "get_public_comments_for_post", {'error': "No post with that identifier"}, status=404)

    comment_threads = visible_comment_threads(post.commentthread_set.all(), PUBLIC_VIEWER)
    relevant_comment_threads = feed_algorithm_class.get_comment_threads_weighted_for_post(comment_threads)
    # get_queryset_batch, not get_batch: the latter calls len() and so evaluates
    # every ranked thread on the post before slicing. That is a cost anyone can
    # impose here without an account, so let the DB apply LIMIT/OFFSET instead.
    # Dropping the .count() guard that used to precede this removes another
    # whole-queryset aggregate — an empty batch already serializes to [].
    batched_comment_threads = get_queryset_batch(
        relevant_comment_threads, batch, COMMENT_THREAD_BATCH_SIZE)
    data = [{Fields.comment_thread_identifier: ct.comment_thread_identifier} for ct in batched_comment_threads]
    return log_and_return_json("get_public_comments_for_post", data, safe=False)


@ratelimit(key=_get_client_ip, rate='60/m', block=True)
@require_GET
def get_public_comments_for_thread(request, comment_thread_identifier, batch):
    """Comments within a thread on a shared post, for a signed-out viewer.

    A thread on a post that is not publicly visible 404s even when the thread id
    is known, so a leaked thread id cannot be used to read a restricted post's
    conversation."""
    logger.info("Endpoint get_public_comments_for_thread invoked by IP")
    if not is_valid_pattern(comment_thread_identifier, Patterns.uuid4):
        return log_and_return_json(
            "get_public_comments_for_thread", {'error': "Invalid comment thread identifier"}, status=400)
    if batch < 0:
        return log_and_return_json(
            "get_public_comments_for_thread", {'error': "Invalid batch parameter"}, status=400)

    comment_thread = get_comment_thread_with_identifier(comment_thread_identifier)
    if not comment_thread or not can_view_post(comment_thread.post, PUBLIC_VIEWER):
        return log_and_return_json(
            "get_public_comments_for_thread", {'error': "No comment thread with that identifier"}, status=404)

    # Mirrors get_comments_for_thread: resolve the visible ids first, then rank a
    # clean queryset built from them, so the audience join's fan-out cannot
    # inflate the like-count weighting.
    visible_comment_ids = visible_comments(
        comment_thread.comment_set.all(), PUBLIC_VIEWER
    ).values_list('comment_identifier', flat=True)
    comments = Comment.objects.filter(
        comment_identifier__in=visible_comment_ids
    ).select_related('author')
    relevant_comments = feed_algorithm_class.get_comments_weighted_for_thread(comments)
    # DB-level LIMIT/OFFSET rather than get_batch's len(), for the same reason as
    # the thread listing above.
    batched_comments = get_queryset_batch(relevant_comments, batch, COMMENT_BATCH_SIZE)
    # Like counts for the whole batch in one grouped query (no N+1 COUNT).
    like_counts = dict(
        CommentLike.objects
        .filter(comment__in=batched_comments)
        .values('comment_id')
        .annotate(count=Count('comment_id'))
        .values_list('comment_id', 'count')
    )
    comments_data = [
        {
            Fields.comment_identifier: comment.comment_identifier,
            Fields.body: comment.body,
            Fields.body_formatting: comment.body_formatting,
            Fields.audience: comment.audience,
            Fields.author_username: comment.author.username,
            **_author_identity_fields(comment.author),
            Fields.creation_time: comment.creation_time,
            Fields.updated_time: comment.updated_time,
            Fields.edited_time: comment.edited_time,
            Fields.comment_likes: like_counts.get(comment.comment_identifier, 0),
        }
        for comment in batched_comments
    ]
    return log_and_return_json("get_public_comments_for_thread", comments_data, safe=False)


def _post_canonical_url(post_identifier):
    """The website URL a shared post link points at — the URL that was shared,
    and the one a preview must declare as canonical."""
    return f"{settings.FRONTEND_BASE_URL}/post/{post_identifier}"


@ratelimit(key=_get_client_ip, rate='60/m', block=True)
@require_GET
def get_post_link_preview(request, post_identifier):
    """Open Graph / Twitter Card HTML for a shared post link (issue #381).

    The website is a client-only SPA, so a crawler fetching
    `https://smiling.social/post/<id>` sees an empty root div. CloudFront routes
    crawler user-agents here instead (see `website/cloudfront/link-preview.js`),
    and this returns a tiny meta-only document describing the post.

    A post that is missing or not publicly visible gets the generic site card,
    so a crawler cannot tell the two cases apart. The status is 200 rather than
    404 because Messages shows no card at all for an error (issue #590). A post
    with no photo gets the site's branded image.

    The response is cached only briefly: `og:image` is a CloudFront-signed URL
    that expires, so a long-lived cached document would eventually hand crawlers
    an image they cannot fetch.
    """
    logger.info("Endpoint get_post_link_preview invoked by IP")
    post = _get_public_post(post_identifier)
    if post is None:
        # info, not warning: this path builds its own response rather than going
        # through log_and_return_json, and unfurling a link to a since-deleted
        # or moderated post is the expected case it exists to handle, not a
        # problem worth paging anyone about.
        logger.info(f"Post link preview: Post {post_identifier} not publicly visible")
        response = HttpResponse(
            link_preview.render_missing_preview(
                site_url=settings.FRONTEND_BASE_URL,
                shared_url=_post_canonical_url(post_identifier)),
            content_type='text/html; charset=utf-8',
        )
    else:
        response = HttpResponse(
            link_preview.render_post_preview(
                title=f"{post.author.username} on {link_preview.SITE_NAME}",
                description=link_preview.truncate_description(post.caption),
                canonical_url=_post_canonical_url(post.post_identifier),
                image_url=(sign_compressed_url(post.image_url)
                           or link_preview.site_image_url(settings.FRONTEND_BASE_URL)),
            ),
            content_type='text/html; charset=utf-8',
        )
    response['Cache-Control'] = 'public, max-age=300'
    return response


# --- Shared profiles (issue #510) -------------------------------------------
#
# A profile can be shared the same way a post can: its options menu hands off
# `https://smiling.social/profile/<username>`, and the website renders that
# page for a recipient with no account. These are the public half of that —
# the profile header (stats, avatar, bio, join number) and the user's post grid.
#
# The same fixed anonymous viewer decides what is served. An account is public
# when `searchable_users` would list it for PUBLIC_VIEWER: not shadow banned and
# not a verified minor. Its grid is `visible_posts` for the same viewer, so it
# holds exactly the posts the public post endpoint would serve individually —
# a shared profile can never show a post its own link would 404. A profile that
# is not public answers exactly like a username that was never registered (a 404,
# or the generic card from the preview endpoint), so these cannot be used to confirm a shadow ban or find a minor's account.
#
# Nothing per-viewer is serialized: no is_following / follow_category /
# is_blocked (nobody to have them) and none of the owner-only photo-review
# fields — only the approved, live photo is anyone else's business.

def _get_public_profile_user(username):
    """The account behind a shared profile link, or None when it is missing or
    not public. Both collapse into one None so callers return the same 404 (or
    generic preview card)."""
    if not is_valid_pattern(username, Patterns.username):
        return None
    profile_user = get_user_by_handle(username)
    if profile_user is None:
        return None
    # The same exclusion user search applies for this viewer: a shadow-banned
    # account and a verified minor's account are both invisible to the open
    # internet, exactly as they are to a signed-in adult who searches by name.
    if not searchable_users(
            get_user_model().objects.filter(pk=profile_user.pk), PUBLIC_VIEWER).exists():
        return None
    return profile_user


@ratelimit(key=_get_client_ip, rate='60/m', block=True)
@require_GET
def get_public_profile_details(request, username):
    """A shared profile's header, for a recipient who is not logged in (issue
    #510): the same stats, avatar, join number and bio a signed-in viewer sees,
    minus everything that is about the viewer."""
    logger.info("Endpoint get_public_profile_details invoked by IP")
    profile_user = _get_public_profile_user(username)
    if profile_user is None:
        return log_and_return_json(
            "get_public_profile_details", {'error': "User not found"}, status=404)

    # Each count is what this viewer could actually see, mirroring
    # get_profile_details: only public posts, and only followers/followees who
    # are themselves publicly listable (issue #398).
    # A private account (issue #96) still shows its header — name, photo, bio,
    # join number — on a shared link, but none of its counts, exactly as for a
    # signed-in non-follower; they are not even computed, so an anonymous hit on
    # a popular private profile costs no count queries. Its grid is already
    # empty: visible_posts admits no private account's posts for this viewer.
    if profile_user.is_private:
        post_count = follower_count = following_count = 0
    else:
        post_count = visible_posts(profile_user.post_set.all(), PUBLIC_VIEWER).count()
        follower_count = searchable_users(profile_user.followers.all(), PUBLIC_VIEWER).count()
        following_count = searchable_users(profile_user.following.all(), PUBLIC_VIEWER).count()

    live_avatar = profile_user.profile_image_url
    data = {
        Fields.username: profile_user.username,
        Fields.is_private: profile_user.is_private,
        Fields.post_count: post_count,
        Fields.follower_count: follower_count,
        Fields.following_count: following_count,
        Fields.identity_is_verified: profile_user.identity_is_verified,
        Fields.profile_image_url: sign_compressed_url(live_avatar),
        Fields.profile_image_original_url: sign_original_url(live_avatar),
        Fields.profile_image_blurhash: (
            profile_user.profile_image_blurhash if live_avatar else None),
        Fields.membership_number: profile_user.membership_number,
        # Moderated on write (issue #380), so safe for anyone to read.
        Fields.bio: profile_user.bio,
        Fields.mood: profile_user.mood,
    }
    return log_and_return_json("get_public_profile_details", data)


@ratelimit(key=_get_client_ip, rate='60/m', block=True)
@require_GET
def get_public_posts_for_user(request, username, batch):
    """A shared profile's post grid, for a signed-out viewer (issue #510).

    Serialized with `_public_post_fields`, so each tile carries exactly what the
    public post-details endpoint would serve for it and nothing per-viewer."""
    logger.info("Endpoint get_public_posts_for_user invoked by IP")
    if batch < 0:
        return log_and_return_json(
            "get_public_posts_for_user", {'error': "Invalid batch parameter"}, status=400)

    profile_user = _get_public_profile_user(username)
    if profile_user is None:
        return log_and_return_json(
            "get_public_posts_for_user", {'error': "User not found"}, status=404)

    # select_related('author'): _public_post_fields reads the author's name and
    # avatar for every tile, which would otherwise be a lazy FK fetch per post.
    relevant_posts = visible_posts(
        feed_algorithm_class.get_posts_weighted_for_user(profile_user, Post), PUBLIC_VIEWER
    ).select_related('author').prefetch_related('tags')
    # DB-level LIMIT/OFFSET with no preceding .exists()/.count(): an empty batch
    # already serializes to [], and this is a cost anyone can impose without an
    # account (see get_public_comments_for_post).
    batched_posts = get_queryset_batch(relevant_posts, batch, POST_BATCH_SIZE)
    # One grouped query for the batch's like counts, handed to the serializer so
    # it does not fall back to its per-post COUNT — fine for the single post it
    # was written for, an N+1 across a grid.
    like_counts = dict(
        PostLike.objects
        .filter(post__in=batched_posts)
        .values('post_id')
        .annotate(count=Count('post_id'))
        .values_list('post_id', 'count')
    )
    posts_data = [
        _public_post_fields(post, post_likes=like_counts.get(post.post_identifier, 0))
        for post in batched_posts
    ]
    return log_and_return_json("get_public_posts_for_user", posts_data, safe=False)


def _profile_canonical_url(username):
    """The website URL a shared profile link points at."""
    return f"{settings.FRONTEND_BASE_URL}/profile/{username}"


@ratelimit(key=_get_client_ip, rate='60/m', block=True)
@require_GET
def get_profile_link_preview(request, username):
    """Open Graph / Twitter Card HTML for a shared profile link (issue #510).

    The profile counterpart of get_post_link_preview: CloudFront routes
    link-preview crawlers fetching `https://smiling.social/profile/<username>`
    here. The card is the username, the bio (or a generic profile line when there
    is none) and the profile photo (or the site's branded image). A profile that
    is missing or not public gets the generic site card, indistinguishable from
    an unregistered name.
    """
    logger.info("Endpoint get_profile_link_preview invoked by IP")
    profile_user = _get_public_profile_user(username)
    if profile_user is None:
        logger.info(f"Profile link preview: profile {username} not publicly visible")
        response = HttpResponse(
            link_preview.render_missing_preview(
                site_url=settings.FRONTEND_BASE_URL,
                shared_url=_profile_canonical_url(quote(username, safe=''))),
            content_type='text/html; charset=utf-8',
        )
    else:
        response = HttpResponse(
            link_preview.render_post_preview(
                title=f"{profile_user.username} on {link_preview.SITE_NAME}",
                description=link_preview.truncate_description(
                    profile_user.bio, default=link_preview.DEFAULT_PROFILE_DESCRIPTION),
                canonical_url=_profile_canonical_url(profile_user.username),
                image_url=(sign_compressed_url(profile_user.profile_image_url)
                           or link_preview.site_image_url(settings.FRONTEND_BASE_URL)),
                og_type='profile',
            ),
            content_type='text/html; charset=utf-8',
        )
    # Brief, for the same reason as the post preview: og:image is a signed URL
    # that expires.
    response['Cache-Control'] = 'public, max-age=300'
    return response


# =============================================================================
# USER / PROFILE VIEWS
# =============================================================================

@api_login_required
@ratelimit(key='user', rate='30/m', block=True)
@require_GET
def get_users_matching_fragment(request, username_fragment):
    logger.info("Endpoint get_users_matching_fragment invoked by IP or User")
    # user is on request.user
    if not is_valid_pattern(username_fragment, Patterns.short_alphanumeric):
        return log_and_return_json("get_users_matching_fragment", {'error': "Invalid username fragment"}, status=400)

    
    try:
        batch = int(request.GET.get('batch', 0))
    except (TypeError, ValueError):
        return log_and_return_json(
            "get_users_matching_fragment",
            {'error': "Invalid batch parameter"},
            status=400,
        )

    if batch < 0:
        return log_and_return_json(
            "get_users_matching_fragment",
            {'error': "Invalid batch parameter"},
            status=400,
        )
    # Results are returned in deterministic batches of ten so the search bar
    # can show the first batch and the dialog can load the remaining matches.
    users = PositiveOnlySocialUser.objects.filter(
        username__istartswith=username_fragment
    ).exclude(pk=request.user.pk)

    # User B cannot search for User A if User A blocked User B.
    # request.user is B (searcher). We must exclude any user A who has blocked B.
    # We must also exclude users that B has blocked? Spec says: "If user A blocks user B then user A can search for user B"
    # So if I blocked someone, I can still search them.
    # But if someone blocked me, I cannot search them.
    users_who_blocked_me = request.user.blocked_by.all()
    users = searchable_users(users.exclude(pk__in=users_who_blocked_me), request.user,).order_by('username', 'pk')

    users = get_queryset_batch(users, batch, 10)

    users_data = [
        {
            Fields.username: user.username,
            Fields.identity_is_verified: user.identity_is_verified,
            **_author_identity_fields(user),
        }
        for user in users
    ]
    logger.info(f"User search matching fragment successful: count: {len(users_data)} for user_id: {request.user.id}")
    return log_and_return_json("get_users_matching_fragment", users_data, safe=False)


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='30/m', block=True)
@require_POST
def follow_user(request, username_to_follow):
    logger.info("Endpoint follow_user invoked by IP or User")
    # user is on request.user
    if not is_valid_pattern(username_to_follow, Patterns.username):
        return log_and_return_json("follow_user", {'error': "Invalid username fragment"}, status=400)

    user_to_follow_obj = get_user_by_handle(username_to_follow)
    # An account outside the follower's age band is treated as if it does not
    # exist (issue #329) — the same response as a genuinely missing user, so an
    # adult cannot even confirm an underage account by name, and vice versa.
    if not user_to_follow_obj or not in_same_age_band(request.user, user_to_follow_obj):
        return log_and_return_json("follow_user", {'error': "User does not exist"}, status=400)

    if request.user == user_to_follow_obj:
        return log_and_return_json("follow_user", {'error': "Cannot follow self"}, status=400)

    # An optional relationship category (issue #392). No body / null keeps the
    # default "following" bucket, so bodiless follow calls from older clients
    # still work. A body that is present but not valid JSON is ignored rather
    # than rejected for the same backward-compatibility reason.
    category = FOLLOW_CATEGORY_FOLLOWING
    data = _get_json_body(request)
    if data:
        raw_category = data.get(Fields.category)
        if raw_category is not None:
            if raw_category not in FOLLOW_CATEGORIES:
                return log_and_return_json("follow_user", {'error': "Invalid category"}, status=400)
            category = raw_category

    if request.user.following.filter(pk=user_to_follow_obj.pk).exists():
        return log_and_return_json("follow_user", {'error': "Already following user"}, status=400)

    with transaction.atomic():
        # Decide follow-vs-request on a locked, fresh read of the target, and
        # write in the same transaction (issue #96). set_account_privacy takes
        # the same row lock, so an account cannot go private between the check
        # and the write (gaining an unapproved follower) or go public between
        # them (stranding a request no one will ever need to approve).
        #
        # Both accounts are locked, in primary-key order like every other lock in
        # this flow, and re-read fresh: either one may have verified into the
        # other age band since `request.user` and the first lookup were loaded,
        # and the band check below must see the rows the write happens under.
        _lock_users(request.user, user_to_follow_obj)
        caller = get_user_model().objects.get(pk=request.user.pk)
        user_to_follow_obj = get_user_model().objects.get(pk=user_to_follow_obj.pk)

        # Re-check the age band on the locked, fresh rows (issue #329): neither a
        # follow nor a request may cross bands.
        if not in_same_age_band(caller, user_to_follow_obj):
            return log_and_return_json("follow_user", {'error': "User does not exist"}, status=400)

        # Re-check the edge under the lock: an approval (which holds the same
        # lock) may have turned a pending request into a follow since the check
        # above, and filing a fresh request on top of it would leave both.
        if request.user.following.filter(pk=user_to_follow_obj.pk).exists():
            return log_and_return_json("follow_user", {'error': "Already following user"}, status=400)

        # A private account (issue #96) is not followed outright: the call files
        # a follow request the owner approves or denies, carrying the chosen
        # category so approval creates exactly the edge the requester asked for.
        if user_to_follow_obj.is_private:
            return _request_to_follow(request, user_to_follow_obj, category)

        # Create the through row directly so the category is set; .add() cannot
        # pass extra through-model fields. The pre-check above handles the common
        # case, but two concurrent follow requests can still race past it, so the
        # unique (user_from, user_to) constraint is the real guard: translate the
        # resulting IntegrityError into the same clean "Already following" 400
        # rather than a 500.
        # A public account can still hold this caller's request while a
        # going-public backlog drains (issue #96). Drop it under the same locks
        # before following, or the conversion would later recreate the edge even
        # after the caller unfollows.
        FollowRequest.objects.filter(user_from=caller, user_to=user_to_follow_obj).delete()
        try:
            with transaction.atomic():
                follow = UserFollow.objects.create(
                    user_from=request.user, user_to=user_to_follow_obj, category=category)
        except IntegrityError:
            return log_and_return_json("follow_user", {'error': "Already following user"}, status=400)
    # Tell the followed account (issue #604), off the request path.
    notifications.notify_new_follower(follow)
    logger.info(f"Follow user successful: target_user_id: {user_to_follow_obj.id} by user_id: {request.user.id}")
    return log_and_return_json("follow_user", {
        'message': 'User followed',
        Fields.follow_category: category,
        Fields.follow_request_pending: False,
    })


def _lock_users(*users):
    """Row-lock the given accounts for the rest of the current transaction, in
    primary-key order so two transactions locking the same pair can never
    deadlock. Serializes follow requests, approvals and blocks between the same
    two people (issue #96).

    Every lock in this flow (here, in follow_user and in set_account_privacy) is
    FOR NO KEY UPDATE rather than FOR UPDATE. On PostgreSQL, inserting a
    FollowRequest or UserFollow takes a FOR KEY SHARE lock on both referenced
    accounts for the foreign-key check; FOR UPDATE conflicts with that, so a
    transaction holding the owner and inserting would wait on a toggle_block that
    holds the requester and waits on the owner — a deadlock. FOR NO KEY UPDATE
    still serializes these flows against each other but never blocks a foreign
    key check, so that cycle cannot form. (SQLite ignores row locks entirely.)"""
    pks = sorted(user.pk for user in users)
    list(get_user_model().objects.select_for_update(no_key=True).filter(pk__in=pks).order_by('pk'))


def _blocked_either_way(user_a, user_b):
    """Whether either account has blocked the other."""
    return UserBlock.objects.filter(
        Q(user_blocker=user_a, user_blocked=user_b) | Q(user_blocker=user_b, user_blocked=user_a)
    ).exists()


def _request_to_follow(request, target_user, category):
    """follow_user's private-account branch (issue #96): file a follow request
    instead of a follow edge.

    Called inside follow_user's transaction with the target's row locked, which
    toggle_block also locks, so a block cannot land between the check below and
    the insert and leave a pending request from a blocked user behind.

    A block in either direction refuses the request with the same "User does not
    exist" a missing account gets, so a blocker never receives requests from
    someone they blocked and the blocked user cannot tell the account is there.
    The unique (user_from, user_to) constraint guards against two concurrent
    requests the same way it does for follows."""
    if _blocked_either_way(request.user, target_user):
        return log_and_return_json("follow_user", {'error': "User does not exist"}, status=400)

    try:
        with transaction.atomic():
            follow_request = FollowRequest.objects.create(
                user_from=request.user, user_to=target_user, category=category)
    except IntegrityError:
        return log_and_return_json("follow_user", {'error': "Follow already requested"}, status=400)
    # Tell the owner (issue #604). Enqueued on commit, so the job sees the request.
    notifications.notify_follow_request(follow_request)
    logger.info(f"Follow request filed: target_user_id: {target_user.id} by user_id: {request.user.id}")
    return log_and_return_json("follow_user", {
        'message': 'Follow requested',
        Fields.follow_category: None,
        Fields.follow_request_pending: True,
    })


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='30/m', block=True)
@require_POST  # Or @require_DELETE
def unfollow_user(request, username_to_unfollow):
    logger.info("Endpoint unfollow_user invoked by IP or User")
    # user is on request.user
    if not is_valid_pattern(username_to_unfollow, Patterns.username):
        return log_and_return_json("unfollow_user", {'error': "Invalid username fragment"}, status=400)

    user_to_unfollow_obj = get_user_by_handle(username_to_unfollow)
    # A cross-band account is treated as if it does not exist (issue #329), the
    # same response as a genuinely missing user, so neither band can confirm the
    # other by name.
    if not user_to_unfollow_obj or not in_same_age_band(request.user, user_to_unfollow_obj):
        return log_and_return_json("unfollow_user", {'error': "User does not exist"}, status=400)

    if not request.user.following.filter(pk=user_to_unfollow_obj.pk).exists():
        return log_and_return_json("unfollow_user", {'error': "Not following user"}, status=400)

    request.user.following.remove(user_to_unfollow_obj)
    logger.info(f"Unfollow user successful: target_user_id: {user_to_unfollow_obj.id} by user_id: {request.user.id}")
    return log_and_return_json("unfollow_user", {'message': 'User unfollowed'})


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='30/m', block=True)
@require_POST
def set_follow_category(request, username):
    """Change the relationship category on an existing follow edge (issue #392).

    The caller must already follow the target — the category lives on the
    follow relationship, so there is nothing to categorize otherwise. Clients
    that want to both follow and categorize in one shot pass `category` to
    follow_user instead.
    """
    logger.info("Endpoint set_follow_category invoked by IP or User")
    if not is_valid_pattern(username, Patterns.username):
        return log_and_return_json("set_follow_category", {'error': "Invalid username fragment"}, status=400)

    target_user = get_user_by_handle(username)
    if not target_user:
        return log_and_return_json("set_follow_category", {'error': "User does not exist"}, status=400)

    if request.user == target_user:
        return log_and_return_json("set_follow_category", {'error': "Cannot categorize self"}, status=400)

    data = _get_json_body(request)
    if data is None:
        return log_and_return_json("set_follow_category", {'error': "Invalid JSON data"}, status=400)

    category = data.get(Fields.category)
    if category not in FOLLOW_CATEGORIES:
        return log_and_return_json("set_follow_category", {'error': "Invalid category"}, status=400)

    edge = UserFollow.objects.filter(user_from=request.user, user_to=target_user).first()
    if edge is None:
        return log_and_return_json("set_follow_category", {'error': "Not following user"}, status=400)

    edge.category = category
    edge.save(update_fields=['category'])
    logger.info(f"Set follow category successful: target_user_id: {target_user.id} by user_id: {request.user.id} to {category}")
    return log_and_return_json("set_follow_category", {'message': 'Category updated', Fields.follow_category: category})


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='30/m', block=True)
@require_POST
def toggle_block(request, username_to_toggle_block):
    logger.info("Endpoint toggle_block invoked by IP or User")
    # user is on request.user
    if not is_valid_pattern(username_to_toggle_block, Patterns.username):
        return log_and_return_json("toggle_block", {'error': "Invalid username"}, status=400)

    user_to_toggle_obj = get_user_by_handle(username_to_toggle_block)
    # A cross-band account is treated as if it does not exist (issue #329): the
    # bands never interact, so there is nothing to block, and the response must
    # not confirm the account by name.
    if not user_to_toggle_obj or not in_same_age_band(request.user, user_to_toggle_obj):
        return log_and_return_json("toggle_block", {'error': "User does not exist"}, status=400)

    if request.user == user_to_toggle_obj:
        return log_and_return_json("toggle_block", {'error': "Cannot block self"}, status=400)

    with transaction.atomic():
        # Lock both accounts (issue #96): follow_user locks the target of a
        # follow request and approve_follow_request locks its owner, so a block
        # between these two people is serialized with any request being filed or
        # approved — the requests deleted below cannot be recreated or turned
        # into a follow edge behind the block.
        _lock_users(request.user, user_to_toggle_obj)

        if request.user.blocked.filter(pk=user_to_toggle_obj.pk).exists():
            # Unblock
            request.user.blocked.remove(user_to_toggle_obj)
            return log_and_return_json("toggle_block", {'message': 'User unblocked'})

        # Block
        request.user.blocked.add(user_to_toggle_obj)
        # Also force unfollow? Typically blocking unfollows.
        if request.user.following.filter(pk=user_to_toggle_obj.pk).exists():
            request.user.following.remove(user_to_toggle_obj)
        if user_to_toggle_obj.following.filter(pk=request.user.pk).exists():
            user_to_toggle_obj.following.remove(request.user)
        # A block also drops any pending follow request in either direction
        # (issue #96), so neither side is left with a request it cannot act on.
        FollowRequest.objects.filter(
            Q(user_from=request.user, user_to=user_to_toggle_obj)
            | Q(user_from=user_to_toggle_obj, user_to=request.user)
        ).delete()

    logger.info(f"User blocked successful: target_user_id: {user_to_toggle_obj.id} by user_id: {request.user.id}")
    return log_and_return_json("toggle_block", {'message': 'User blocked'})


def _reportable_account(request, endpoint, username):
    """Resolve the account `username` names for a report endpoint, or an error
    response. A cross-age-band account is treated as absent (issue #329), as
    everywhere else, so the report endpoints cannot confirm it exists."""
    if not is_valid_pattern(username, Patterns.username):
        return None, log_and_return_json(endpoint, {'error': f"Invalid fields ['{Params.username}']"}, status=400)
    account = get_user_by_handle(username)
    if account is None or not in_same_age_band(request.user, account):
        return None, log_and_return_json(endpoint, {'error': "User does not exist"}, status=400)
    return account, None


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='20/h', block=True)
@require_POST
def report_account(request, username):
    """Report an account (issue #602) — its username, bio or profile photo.

    Exactly like reporting a post, a report hides nothing by itself: the first
    one opens a moderation review, whose automated re-review classifies the
    account's username, bio and approved photo (never the reports), and enough
    further reports after a clear escalate it to a human. See moderation.py.
    Reporting is open to anyone who can see the account's name, including a
    requester the account has blocked — blocking hides a profile's details, not
    the fact of who someone is — and counts against the same daily budget as
    post and comment reports.
    """
    logger.info("Endpoint report_account invoked by IP or User")
    data = _get_json_body(request)
    # Valid JSON need not be an object ([] or 42 parse fine), and only an object
    # has a reason to read.
    if not isinstance(data, dict):
        return log_and_return_json("report_account", {'error': "Invalid JSON data"}, status=400)

    reason = data.get(Fields.reason)
    # A string check first: is_valid_pattern stringifies its input, so a number
    # or list would otherwise pass as a "reason".
    if not isinstance(reason, str) or not reason.strip() \
            or not is_valid_pattern(reason, Patterns.alphanumeric_with_special_chars):
        return log_and_return_json("report_account", {'error': f"Invalid fields ['{Params.reason}']"}, status=400)

    account, error = _reportable_account(request, "report_account", username)
    if error is not None:
        return error
    if account == request.user:
        return log_and_return_json("report_account", {'error': "Cannot report own account"}, status=400)

    with transaction.atomic():
        # The account's row first (issue #462's protocol): the report and the
        # review it opens or advances commit together under the lock set_bio
        # and the profile-photo worker take before changing the profile.
        if moderation.lock_reviewed_content(account=account) is None:
            return log_and_return_json("report_account", {'error': "User does not exist"}, status=400)

        if account.account_reports.active().filter(user=request.user).exists():
            logger.warning(f"Report account failed: already reported by user_id: {request.user.id}")
            return log_and_return_json("report_account", {'error': "Cannot report account twice"}, status=400)

        if moderation.daily_report_limit_reached(request.user):
            logger.warning(f"Report account failed: Daily report limit reached by user_id: {request.user.id}")
            return log_and_return_json("report_account", {'error': "Daily report limit reached"}, status=400)

        AccountReport.objects.create(user=request.user, reported_user=account, reason=reason)
        review, opened = moderation.advance_review(account=account)
    logger.info(f"Report account successful: target_user_id: {account.id} by user_id: {request.user.id}")
    moderation.queue_opened_review(review, opened)

    return log_and_return_json("report_account", {'message': 'Account reported'})


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='20/h', block=True)
@require_POST
def retract_report_account(request, username):
    """Withdraw the caller's report of an account. As for posts, the row is
    stamped rather than deleted (it still counts against the daily budget), and
    a retraction never undoes anything a review did — it can only take an
    escalation nobody is still reporting back off the moderator's queue."""
    logger.info("Endpoint retract_report_account invoked by IP or User")
    account, error = _reportable_account(request, "retract_report_account", username)
    if error is not None:
        return error

    retracted_count = account.account_reports.active().filter(user=request.user).update(
        retracted_time=timezone.now())
    if retracted_count == 0:
        return log_and_return_json("retract_report_account", {'error': "Account not reported yet"}, status=400)

    logger.info(f"Account report retracted: target_user_id: {account.id} by user_id: {request.user.id}")
    moderation.withdraw_report(account=account)
    return log_and_return_json("retract_report_account", {'message': 'Account report retracted'})


@api_login_required
@ratelimit(key='user', rate='30/m', block=True)
@require_GET
def get_blocked_users(request):
    logger.info("Endpoint get_blocked_users invoked by IP or User")
    # user is on request.user
    blocked_users = request.user.blocked.order_by('username')
    # An account that blocked the requester back stays listed (so it can be
    # unblocked), but its mood is redacted exactly as get_profile_details
    # redacts it (issue #628).
    blocked_me = set(request.user.blocked_by.filter(pk__in=blocked_users).values_list('pk', flat=True))

    users_data = [
        {
            Fields.username: user.username,
            Fields.identity_is_verified: user.identity_is_verified,
            **_author_identity_fields(user),
            **({Fields.author_mood: ""} if user.pk in blocked_me else {}),
        }
        for user in blocked_users
    ]
    logger.info(f"Get blocked users successful: count: {len(users_data)} for user_id: {request.user.id}")
    return log_and_return_json("get_blocked_users", users_data, safe=False)


# --- Private accounts & follow requests (issue #96) --------------------------
#
# A private account's posts are visible only to its approved followers (the
# rule lives in visibility.py), so following one goes through a request:
# follow_user files a FollowRequest instead of a UserFollow, the owner lists
# their incoming requests and approves or denies each, and the requester can
# cancel one they no longer want. Approval creates the follow edge with the
# category the requester asked for. Comments are untouched — they keep their
# own per-comment audience.


@api_login_required
@ratelimit(key='user', rate='30/m', block=True)
@require_GET
def get_follow_requests(request):
    """The requester's own incoming follow requests, newest first.

    There is no username parameter, so nobody can read another account's
    requests. Requesters are filtered through searchable_users for the same
    reasons the follower list is (issue #398): a shadow-banned account stays
    hidden from everyone but itself, and a cross-age-band account must never be
    surfaced (follow_user already refuses cross-band follows, but an account can
    change band by verifying its age after asking).

    Keyset-paginated, newest first: each row carries its `request_id`, and
    `?after=<request_id>` returns the next FOLLOW_REQUEST_BATCH_SIZE requests
    older than it (no parameter is the first page). A cursor, not an offset,
    because the owner answers rows while paging: removing an answered row from
    an offset page would shift a later request into a page already read and
    skip it."""
    logger.info("Endpoint get_follow_requests invoked by IP or User")
    after = request.GET.get('after')
    try:
        after = int(after) if after not in (None, '') else None
    except (TypeError, ValueError):
        return log_and_return_json("get_follow_requests", {'error': "Invalid after parameter"}, status=400)

    incoming = FollowRequest.objects.filter(
        user_to=request.user,
        user_from__in=searchable_users(PositiveOnlySocialUser.objects.all(), request.user),
    ).select_related('user_from').order_by('-pk')
    if after is not None:
        incoming = incoming.filter(pk__lt=after)

    users_data = [
        {
            Fields.username: follow_request.user_from.username,
            Fields.identity_is_verified: follow_request.user_from.identity_is_verified,
            Fields.request_id: follow_request.pk,
            **_author_identity_fields(follow_request.user_from),
        }
        for follow_request in incoming[:FOLLOW_REQUEST_BATCH_SIZE]
    ]
    logger.info(f"Get follow requests successful: count: {len(users_data)} for user_id: {request.user.id}")
    return log_and_return_json("get_follow_requests", users_data, safe=False)


def _incoming_follow_request(request, endpoint, username):
    """Resolve the pending request `username` sent the caller, or an error
    response. A cross-band requester is treated as absent like everywhere else
    (issue #329), so these endpoints cannot confirm such an account exists."""
    if not is_valid_pattern(username, Patterns.username):
        return None, log_and_return_json(endpoint, {'error': "Invalid username"}, status=400)
    requester = get_user_by_handle(username)
    # Compare against a fresh read of the owner, not the `request.user` loaded at
    # authentication: callers lock the owner first, and an identity verification
    # may have changed its band in between.
    owner = get_user_model().objects.get(pk=request.user.pk)
    if requester is None or not in_same_age_band(owner, requester):
        return None, log_and_return_json(endpoint, {'error': "User does not exist"}, status=400)
    follow_request = FollowRequest.objects.filter(user_from=requester, user_to=request.user).first()
    if follow_request is None:
        return None, log_and_return_json(endpoint, {'error': "No follow request from user"}, status=400)
    return follow_request, None


def _approve_follow_request(follow_request):
    """Turn a pending request into the follow edge it asked for. get_or_create
    so an edge that somehow already exists (e.g. created before the account went
    private) is kept rather than tripping the unique constraint. Returns the
    follow edge."""
    with transaction.atomic():
        follow, _ = UserFollow.objects.get_or_create(
            user_from=follow_request.user_from, user_to=follow_request.user_to,
            defaults={'category': follow_request.category})
        follow_request.delete()
    return follow


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='60/m', block=True)
@require_POST
def approve_follow_request(request, username):
    """Approve the follow request `username` sent the caller: they become a
    follower and can see the caller's posts."""
    logger.info("Endpoint approve_follow_request invoked by IP or User")
    with transaction.atomic():
        # Lock both accounts in primary-key order (as toggle_block does), then
        # read the request and the requester's age band under those locks: a
        # block between the two people either deleted the request already or
        # waits until the follow edge exists and then removes it, and an
        # identity verification moving the requester into the other band can't
        # land between the band check and the insert.
        requester = (get_user_by_handle(username)
                     if is_valid_pattern(username, Patterns.username) else None)
        _lock_users(request.user, *([requester] if requester else []))
        follow_request, error = _incoming_follow_request(request, "approve_follow_request", username)
        if error is not None:
            return error
        follow = _approve_follow_request(follow_request)
    # Tell the requester (issue #604), off the request path.
    notifications.notify_follow_accepted(follow)
    logger.info(f"Follow request approved: requester_id: {follow_request.user_from_id} by user_id: {request.user.id}")
    return log_and_return_json("approve_follow_request", {'message': 'Follow request approved'})


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='60/m', block=True)
@require_POST
def deny_follow_request(request, username):
    """Deny the follow request `username` sent the caller. The requester is not
    told; their profile view simply stops showing the request as pending, and
    they are free to ask again."""
    logger.info("Endpoint deny_follow_request invoked by IP or User")
    with transaction.atomic():
        # The owner lock approve_follow_request takes, so an approval and a
        # denial of the same request cannot both succeed.
        _lock_users(request.user)
        follow_request, error = _incoming_follow_request(request, "deny_follow_request", username)
        if error is not None:
            return error
        follow_request.delete()
    logger.info(f"Follow request denied: requester_id: {follow_request.user_from_id} by user_id: {request.user.id}")
    return log_and_return_json("deny_follow_request", {'message': 'Follow request denied'})


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='30/m', block=True)
@require_POST
def cancel_follow_request(request, username):
    """Withdraw the caller's own pending request to follow `username`."""
    logger.info("Endpoint cancel_follow_request invoked by IP or User")
    if not is_valid_pattern(username, Patterns.username):
        return log_and_return_json("cancel_follow_request", {'error': "Invalid username"}, status=400)
    target_user = get_user_by_handle(username)
    if target_user is None:
        return log_and_return_json("cancel_follow_request", {'error': "User does not exist"}, status=400)
    with transaction.atomic():
        # Lock the owner, as approving (one at a time or all at once when going
        # public) does, so a cancellation that reports success can never be
        # followed by that same request turning into a follow edge. The caller
        # is locked too (both in primary-key order), so the age-band decision
        # below reads rows an identity verification can't change underneath it.
        _lock_users(request.user, target_user)
        caller = get_user_model().objects.get(pk=request.user.pk)
        target_user = get_user_model().objects.get(pk=target_user.pk)
        # Withdrawing your own request works even if one of you has since
        # verified into the other age band — otherwise the request would be
        # stuck, since the owner can no longer see or answer it. Only a
        # cross-band target with *no* request from the caller reads as missing,
        # so this can't confirm such an account exists.
        deleted_count, _ = FollowRequest.objects.filter(user_from=caller, user_to=target_user).delete()
        cross_band = deleted_count == 0 and not in_same_age_band(caller, target_user)
    if cross_band:
        return log_and_return_json("cancel_follow_request", {'error': "User does not exist"}, status=400)
    if deleted_count == 0:
        return log_and_return_json("cancel_follow_request", {'error': "No follow request to cancel"}, status=400)
    logger.info(f"Follow request cancelled: target_user_id: {target_user.id} by user_id: {request.user.id}")
    return log_and_return_json("cancel_follow_request", {'message': 'Follow request cancelled'})


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='30/m', block=True)
@require_POST
def set_account_privacy(request):
    """Turn the caller's private account setting on or off (issue #96).

    Going private keeps every existing follower — they were already approved by
    virtue of following a public account — and only changes how new followers
    arrive. Going public approves every pending request, since a public account
    has nothing left to approve and those people asked to follow."""
    logger.info("Endpoint set_account_privacy invoked by IP or User")
    data = _get_json_body(request)
    # Valid JSON need not be an object ([] or false would fail .get below).
    if not isinstance(data, dict):
        return log_and_return_json("set_account_privacy", {'error': "Invalid JSON data"}, status=400)
    is_private = data.get(Fields.is_private)
    if not isinstance(is_private, bool):
        return log_and_return_json(
            "set_account_privacy", {'error': f"Invalid fields ['{Fields.is_private}']"}, status=400)

    with transaction.atomic():
        # The same row lock follow_user takes, so a concurrent follow sees either
        # the old setting or the new one — never decides on one and writes under
        # the other.
        # NO KEY UPDATE, like _lock_users, so the approval inserts below (and
        # concurrent ones elsewhere) never wait on it for a foreign-key check.
        user = get_user_model().objects.select_for_update(no_key=True).get(pk=request.user.pk)
        user.is_private = is_private
        user.save(update_fields=['is_private'])
    # Convert the pending backlog once the setting has committed: the first
    # chunk inline, so a typical account's requests are all approved (and its
    # counts correct) by the time the client reloads; anything beyond that is
    # background work (tasks.convert_follow_requests_job), so this request stays
    # bounded however large the backlog. Requests still waiting on a now-public
    # account are harmless meanwhile: they grant no visibility, and following
    # directly simply works.
    if not is_private:
        try:
            if not tasks.convert_follow_requests(user.pk, max_rounds=1):
                tasks.enqueue_follow_request_conversion(user.pk)
        except Exception:
            # The privacy change has already committed, so report it as made: a
            # 500 here would make clients revert their toggle to private while
            # the account is public. The conversion is best-effort — hand it to
            # the background job, and sweep_classifications backstops even that.
            logger.exception(f"Inline follow-request conversion failed for user_id: {user.id}; queueing it")
            tasks.enqueue_follow_request_conversion(user.pk)
    logger.info(f"Account privacy set to {is_private} for user_id: {user.id}")
    return log_and_return_json("set_account_privacy", {Fields.is_private: is_private})


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='10/h', block=True)
@require_POST
def set_profile_photo(request):
    """Set the caller's profile photo to an already-uploaded S3 image.

    The client first uploads the JPEG through the presigned-PUT flow
    (POST /posts/upload-url/, which scopes the key to the user), then calls this
    with the returned canonical image_url. The photo is stored *pending* and
    shown to nobody else until the async image classifier approves it (issue
    #7) — the same off-the-request-path moderation posts use. A previously
    approved photo stays live and visible while the new one is under review; a
    still-pending upload being replaced is cleaned up from S3. Rate limited like
    make_post since each call enqueues a billable classification.
    """
    logger.info("Endpoint set_profile_photo invoked by IP or User")
    data = _get_json_body(request)
    if data is None:
        return log_and_return_json("set_profile_photo", {'error': "Invalid JSON data"}, status=400)

    raw_image_url = data.get(Fields.image_url)
    # Strip any query/fragment first (e.g. a client that sends the presigned PUT
    # URL by mistake) so the signing params (X-Amz-*) are never validated,
    # stored, or later echoed back to clients — only the canonical object URL is.
    if isinstance(raw_image_url, str):
        raw_image_url = strip_query_and_fragment(raw_image_url)
    # The URL must be a well-formed S3 image URL in *our* source bucket whose key
    # is scoped to this user (clients upload to `{user_id}/...` via our presigned
    # flow). The bucket check — not just the key prefix — stops a client from
    # pointing their avatar at another (attacker-controlled) bucket, which would
    # make the classifier fetch arbitrary remote content and mint CloudFront URLs
    # for objects that don't exist in our buckets.
    if (not isinstance(raw_image_url, str)
            or not raw_image_url
            or not is_valid_pattern(raw_image_url, Patterns.image_url)
            or not is_source_bucket_url(raw_image_url)
            or not image_url_to_key(raw_image_url).startswith(f"{request.user.id}/")):
        logger.warning(f"Set profile photo failed: invalid image_url for user_id: {request.user.id}")
        return log_and_return_json("set_profile_photo", {'error': f"Invalid fields ['{Params.image_url}']"}, status=400)

    user = request.user
    # A previous pending upload that never finished review is now superseded and
    # orphaned; its S3 object is dropped after the row is saved. Any approved
    # photo is left untouched so it stays visible while the new one is reviewed.
    superseded_pending = user.pending_profile_image_url

    user.pending_profile_image_url = raw_image_url
    user.profile_image_status = PROFILE_IMAGE_STATUS_PENDING
    user.profile_image_reason_code = None
    user.profile_image_classification_attempts = 0
    user.profile_image_classification_alerted = False
    user.profile_image_classification_time = timezone.now()
    user.save(update_fields=[
        'pending_profile_image_url', 'profile_image_status',
        'profile_image_reason_code', 'profile_image_classification_attempts',
        'profile_image_classification_alerted', 'profile_image_classification_time',
    ])

    tasks.enqueue_profile_photo_classification(user.id)

    if superseded_pending and superseded_pending != raw_image_url:
        delete_image(superseded_pending)

    logger.info(f"Profile photo set pending classification for user_id: {user.id}")
    return log_and_return_json("set_profile_photo", {
        Fields.profile_image_status: PROFILE_IMAGE_STATUS_PENDING,
        'message': "Your photo is being reviewed and will be shown once it is approved.",
    }, status=202)


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='10/h', block=True)
@require_POST
def remove_profile_photo(request):
    """Remove the caller's profile photo entirely — the approved one and any
    pending upload. Clears the stored URLs and best-effort deletes both S3
    objects (the orphan sweeper backstops any delete that fails)."""
    logger.info("Endpoint remove_profile_photo invoked by IP or User")
    user = request.user
    live_url = user.profile_image_url
    pending_url = user.pending_profile_image_url

    user.profile_image_url = None
    user.pending_profile_image_url = None
    user.profile_image_status = PROFILE_IMAGE_STATUS_NONE
    user.profile_image_reason_code = None
    # Cleared with the photo it described (issue #460): leaving it would make a
    # removed avatar keep flashing a blurred preview of itself.
    user.profile_image_blurhash = None
    user.save(update_fields=[
        'profile_image_url', 'pending_profile_image_url',
        'profile_image_status', 'profile_image_reason_code',
        'profile_image_blurhash',
    ])

    for url in (live_url, pending_url):
        if url:
            delete_image(url)

    logger.info(f"Profile photo removed for user_id: {user.id}")
    return log_and_return_json("remove_profile_photo", {
        Fields.profile_image_status: PROFILE_IMAGE_STATUS_NONE,
        'message': "Your profile photo has been removed.",
    })


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='20/h', block=True)
@require_POST
def set_bio(request):
    """Set (or clear) the caller's profile bio (issue #380).

    A bio is short free text shown on the user's profile. Because it is plain
    text it is moderated synchronously by the text classifier, exactly like a
    username or a comment — a bio that is not positive is rejected outright and
    never stored, so there is no pending/approved lifecycle. The user simply
    edits it and tries again, so a rejection is not appealable. A blank (or
    whitespace-only) bio clears any existing one and skips the classifier. Rate
    limited per user since each non-empty save runs a billable classification.
    """
    logger.info("Endpoint set_bio invoked by IP or User")
    data = _get_json_body(request)
    if data is None:
        return log_and_return_json("set_bio", {'error': "Invalid JSON data"}, status=400)

    bio = data.get(Fields.bio)
    if not isinstance(bio, str):
        return log_and_return_json("set_bio", {'error': f"Invalid fields ['{Params.bio}']"}, status=400)

    user = request.user

    # A blank bio just clears it — nothing to classify. Still a profile change,
    # so it releases any report-review decision exactly like a new bio does
    # (see moderation.profile_content_changed).
    if not bio.strip():
        with transaction.atomic():
            moderation.lock_reviewed_content(account=user)
            user.bio = ""
            user.save(update_fields=['bio'])
            moderation.profile_content_changed(user)
        logger.info(f"Bio cleared for user_id: {user.id}")
        return log_and_return_json("set_bio", {
            Fields.bio: "",
            'message': "Your bio has been cleared.",
        })

    if len(bio) > MAX_BIO_LENGTH:
        logger.warning(f"Set bio failed: bio too long ({len(bio)} chars) for user_id: {user.id}")
        return log_and_return_json("set_bio", {
            'error': f"Bio exceeds maximum length of {MAX_BIO_LENGTH} characters"}, status=400)

    # The semicolon is disallowed in user text; call it out specifically since the
    # clients surface this 400 inline while the user is editing their bio. (Any
    # other content is left to the positivity classifier below — there is no
    # catch-all character pattern to enforce, since a bio is free-form text.)
    if ";" in bio:
        return log_and_return_json("set_bio", {
            'error': "Your bio cannot contain a semicolon (;)."}, status=400)

    # Synchronous positivity check, like a username. A bio that is not positive is
    # never stored; the user can simply edit it, so the rejection is not appealable.
    text_result = text_classifier_class.is_text_positive(bio)
    if not text_result:
        logger.warning(f"Set bio failed: bio not positive for user_id: {user.id}")
        return log_and_return_json("set_bio", {
            'error': f"Text is not positive because your bio {text_result.public_reason()}.",
            Fields.reason_code: text_result.public_reason_code(),
            Fields.appealable: False,
        }, status=400)

    with transaction.atomic():
        # The user's row is the content row of any report review of this
        # account (issue #602), locked before the review it may release.
        moderation.lock_reviewed_content(account=user)
        user.bio = bio
        user.save(update_fields=['bio'])
        # A new bio is a new profile: a decision a report review made about
        # the old one must not bind it (see moderation.profile_content_changed).
        moderation.profile_content_changed(user)
    logger.info(f"Bio updated for user_id: {user.id}")
    return log_and_return_json("set_bio", {
        Fields.bio: user.bio,
        'message': "Your bio has been updated.",
    })



@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='20/h', block=True)
@require_POST
def set_mood(request):
    """Set (or clear) the caller's profile mood (issue #628).

    A mood is a short line — usually an emoji and a word — shown next to the
    username on a profile. It is either one of MOOD_PRESETS, which is stored as
    is (a preset is already known to be positive, so no classifier call), or
    the user's own text, which follows the rules for any user text: the length
    cap, no semicolon, and a synchronous positivity check exactly like a bio. A
    free-form mood that is not positive is rejected and never stored; the user
    just picks or writes another, so the rejection is not appealable. A blank
    mood clears it. Leading/trailing whitespace is dropped and a mood is one
    line, so control characters (newlines, tabs) and the Unicode line and
    paragraph separators are refused.
    """
    logger.info("Endpoint set_mood invoked by IP or User")
    data = _get_json_body(request)
    # Valid JSON can still be a list, string or number; only an object has
    # fields to read.
    if not isinstance(data, dict):
        return log_and_return_json("set_mood", {'error': "Invalid JSON data"}, status=400)

    mood = data.get(Fields.mood)
    if not isinstance(mood, str):
        return log_and_return_json("set_mood", {'error': f"Invalid fields ['{Params.mood}']"}, status=400)
    mood = mood.strip()

    user = request.user

    if mood and mood not in MOOD_PRESETS:
        if len(mood) > MAX_MOOD_LENGTH:
            logger.warning(f"Set mood failed: mood too long ({len(mood)} chars) for user_id: {user.id}")
            return log_and_return_json("set_mood", {
                'error': f"Mood exceeds maximum length of {MAX_MOOD_LENGTH} characters"}, status=400)
        # Cc covers newlines and tabs; Zl/Zp are U+2028/U+2029, line breaks
        # that are not control characters. A zero-width joiner (Cf) stays
        # allowed so composite emoji work.
        if any(unicodedata.category(ch) in ('Cc', 'Zl', 'Zp') for ch in mood):
            return log_and_return_json("set_mood", {
                'error': "Your mood must be a single line of text."}, status=400)
        # The semicolon is disallowed in user text, called out by name like the
        # bio so the clients can show an actionable inline error.
        if ";" in mood:
            return log_and_return_json("set_mood", {
                'error': "Your mood cannot contain a semicolon (;)."}, status=400)
        text_result = text_classifier_class.is_text_positive(mood)
        # Every provider failing is not a verdict on the mood: say so and let
        # the user retry, as the edit endpoints do.
        if text_result.provider_failure:
            logger.warning(f"Set mood failed: classifier providers unavailable for user_id: {user.id}")
            return log_and_return_json("set_mood", {
                'error': "Your mood couldn't be reviewed right now. Please try again."}, status=503)
        if not text_result:
            logger.warning(f"Set mood failed: mood not positive for user_id: {user.id}")
            return log_and_return_json("set_mood", {
                'error': f"Text is not positive because your mood {text_result.public_reason()}.",
                Fields.reason_code: text_result.public_reason_code(),
                Fields.appealable: False,
            }, status=400)

    with transaction.atomic():
        # A mood is part of what an account shows everyone, so it is reviewed
        # with the bio when the account is reported (issue #602): lock the row
        # first and release any decision about the old profile, as set_bio does.
        locked = moderation.lock_reviewed_content(account=user)
        # Only a mood that actually changes is a new profile. Re-saving the
        # same mood (or clearing an empty one) must not reset a review's
        # escalation count, or an owner could repeat it to keep the reports
        # against an unchanged profile from ever adding up.
        current = locked.mood if locked is not None else user.mood
        if current != mood:
            user.mood = mood
            user.save(update_fields=['mood'])
            moderation.profile_content_changed(user)
        else:
            user.mood = current
    logger.info(f"Mood {'updated' if mood else 'cleared'} for user_id: {user.id}")
    return log_and_return_json("set_mood", {
        Fields.mood: user.mood,
        'message': "Your mood has been updated." if mood else "Your mood has been cleared.",
    })

def _normalize_freeform_terms(raw_terms):
    """Clean an incoming freeform list into (terms, rejected).

    Terms are stripped, lowercased (so "Hiking" and "hiking" are one), deduped
    preserving order, and capped at MAX_FREEFORM_INTERESTS. A term over the
    length limit is dropped into `rejected` with a reason so the client can tell
    the user which entry was too long; anything past the count cap is silently
    ignored (the clients enforce the same cap). Both lists are bounded, and each
    echoed term is truncated at REJECTED_TEXT_ECHO_LIMIT, so a crafted payload
    cannot inflate the response. Note the caller appends its own classifier
    rejections to the same `rejected` list and applies the same cap, so the
    bound holds across both sources rather than per-source.
    """
    terms = []
    rejected = []
    seen = set()
    if not isinstance(raw_terms, list):
        return terms, rejected
    for raw in raw_terms:
        if not isinstance(raw, str):
            continue
        term = raw.strip()
        if not term:
            continue
        # Dedupe before deciding the term's fate, so a repeated entry is
        # considered once whatever the outcome. Doing this only for accepted
        # terms let the same over-length term be reported several times, which
        # both padded the response and handed the clients duplicate list keys.
        key = term.lower()
        if key in seen:
            continue
        seen.add(key)
        if len(term) > MAX_FREEFORM_INTEREST_LENGTH:
            # Over-length terms never reach the `terms` cap that ends this loop,
            # so bound them separately: a crafted payload of thousands of
            # over-length entries would otherwise build an arbitrarily large
            # response. Past the bound they are simply ignored.
            if len(rejected) < MAX_FREEFORM_INTERESTS:
                # Echo the term back so the client can show the user what they
                # typed (truncating to exactly the limit would display a value
                # that is no longer "too long"), but bound the echo — a single
                # term can be as large as the request body allows, and neither
                # we nor the client should render megabytes of it. The bound
                # stays well over the limit, so an elided term still reads as
                # too long.
                echo = term[:REJECTED_TEXT_ECHO_LIMIT]
                if len(term) > REJECTED_TEXT_ECHO_LIMIT:
                    echo += "…"
                rejected.append({
                    Fields.text: echo,
                    Fields.reason_code: 'too_long',
                    'reason': f"is longer than {MAX_FREEFORM_INTEREST_LENGTH} characters",
                })
            continue
        terms.append(key)
        if len(terms) >= MAX_FREEFORM_INTERESTS:
            break
    return terms, rejected


def apply_user_interests(user, category_slugs, freeform_terms):
    """Replace a user's positive-interest selection (issues #446/#35).

    Full-replace/set semantics: `category_slugs` and `freeform_terms` are the
    user's complete desired state, so anything absent is removed. Preset slugs
    are validated against the vocabulary. Each freeform term is checked for
    positivity (is_text_positive) and mapped to preset bucket(s)
    (categorize_text_interests); a term already stored is kept without
    re-classifying it. The user's interest_categories M2M is rebuilt as the
    union of picked presets and every bucket a freeform term mapped to, so feed
    weighting never has to walk the freeform rows.

    Returns a dict describing the applied state and any rejected freeform terms.
    Best-effort on the classifier calls (categorize_* never raise); a classifier
    that reports a positivity provider-failure rejects the term (fail closed),
    matching how a bio/username is treated.
    """
    # Preset picks: keep known slugs, deduped, order-preserving.
    picked = []
    if isinstance(category_slugs, list):
        for raw in category_slugs:
            if isinstance(raw, str):
                slug = raw.strip().lower()
                if slug in INTEREST_CATEGORY_SLUGS and slug not in picked:
                    picked.append(slug)

    terms, rejected = _normalize_freeform_terms(freeform_terms)

    # --- Phase 1: classification, deliberately OUTSIDE any transaction. ---
    # is_text_positive and categorize_text_interests call external providers and
    # can take seconds each, so running them inside the atomic block below would
    # pin a transaction open across slow network I/O. Same rule the async
    # classification worker follows ("the cascades run outside any DB
    # transaction/lock", tasks.classify_post). A term already stored is skipped
    # here, so the usual re-save does no provider work at all.
    existing = {f.text: f for f in
                user.freeform_interests.prefetch_related('categories').all()}
    accepted_terms = []
    union_slugs = set(picked)
    new_rows = []  # (text, [mapped_slug, ...])

    # Classify the genuinely new terms concurrently. Each costs up to two
    # sequential provider round trips (positivity, then mapping), and a single
    # save may carry MAX_FREEFORM_INTERESTS of them — run back to back that is
    # dozens of calls on the request path, and registration runs it inline.
    # Overlapping them makes the wait roughly one chain rather than their sum,
    # the same trick tasks.classify_post uses for its text/image cascades. The
    # pool is bounded so a traffic spike can't spawn unbounded threads, and the
    # work is pure network I/O — no DB access happens on these threads.
    def _classify(term):
        result = text_classifier_class.is_text_positive(term)
        if not result:
            return term, result, []
        return term, result, interest_classifier_class.categorize_text_interests(term)

    to_classify = [t for t in terms if t not in existing]
    # .map keeps input order, though the loop below reads results by key.
    classified = {term: (result, mapped)
                  for term, result, mapped in _INTEREST_EXECUTOR.map(_classify, to_classify)}

    for term in terms:
        row = existing.get(term)
        if row is not None:
            # Already accepted before — keep as-is, don't re-classify. Its
            # full set of mapped buckets rebuilds the union deterministically
            # (a term that mapped to several keeps them all across saves).
            accepted_terms.append(term)
            union_slugs.update(c.slug for c in row.categories.all())
            continue
        result, mapped = classified[term]
        if not result:
            # Bounded against the same cap the over-length rejections use — they
            # share this one list, so bounding only there let a payload of 20
            # too-long plus 20 non-positive terms return 40 entries, twice what
            # the response is documented to carry.
            if len(rejected) < MAX_FREEFORM_INTERESTS:
                rejected.append({
                    Fields.text: term,
                    Fields.reason_code: result.public_reason_code(),
                    'reason': result.public_reason(),
                })
            continue
        union_slugs.update(mapped)
        accepted_terms.append(term)
        new_rows.append((term, mapped))

    # --- Phase 2: the writes, in one short transaction. ---
    # Every write is last-writer-wins by design (this endpoint replaces the
    # user's whole interest state), and each is expressed against *this
    # request's* desired state rather than the Phase 1 snapshot, so a concurrent
    # save landing in between cannot leave the account in a state neither
    # request asked for: the delete keeps exactly the accepted terms,
    # get_or_create absorbs a duplicate insert, and set() replaces the M2M
    # wholesale.
    with transaction.atomic():
        # Keep exactly the terms this request accepted — deleting by the Phase 1
        # snapshot instead would miss a row a concurrent save inserted during
        # the (slow, transaction-free) classification above, stranding a term
        # the caller never asked for. An empty accepted set clears them all,
        # which is what an empty payload means.
        user.freeform_interests.exclude(text__in=accepted_terms).delete()

        # Resolve every slug we need (the whole union) once.
        cats_by_slug = {c.slug: c for c in
                        InterestCategory.objects.filter(slug__in=union_slugs)}

        for term, mapped_slugs in new_rows:
            # get_or_create, not create: (user, text) is UNIQUE, and two
            # concurrent saves that both introduce the same new term would race
            # — one insert wins and the other would raise IntegrityError (a 500).
            # get_or_create runs its insert in a nested atomic block, so losing
            # the race falls back to the existing row without poisoning this
            # transaction.
            new_row, _ = UserFreeformInterest.objects.get_or_create(user=user, text=term)
            mapped_cats = [cats_by_slug[s] for s in mapped_slugs if s in cats_by_slug]
            # Set unconditionally, including to empty. Skipping the empty case
            # would leave a row get_or_create *found* (one a concurrent save
            # inserted) carrying that writer's buckets, and the next save — which
            # treats a stored term as already-accepted and folds its buckets back
            # into the union — would reintroduce buckets this request mapped to
            # nothing. set([]) clears, which is what last-writer-wins means here.
            new_row.categories.set(mapped_cats)

        user.interest_categories.set(
            [cats_by_slug[s] for s in union_slugs if s in cats_by_slug])

    return {
        Fields.categories: sorted(user.interest_categories.values_list('slug', flat=True)),
        Fields.freeform: {
            Fields.accepted: accepted_terms,
            Fields.rejected: rejected,
        },
    }


@csrf_exempt
@require_GET
def get_interest_options(request):
    """The curated positive-interest bucket vocabulary (issues #446/#35).

    Public (no auth) because the registration screen — which has no session yet
    — needs it to render the picker. Static reference data, so it is cacheable.
    """
    logger.info("Endpoint get_interest_options invoked by IP or User")
    options = [{Fields.slug: slug, Fields.name: name}
               for slug, name in INTEREST_CATEGORY_CHOICES]
    response = log_and_return_json("get_interest_options", {Fields.options: options})
    response['Cache-Control'] = 'public, max-age=3600'
    return response


@api_login_required
@ratelimit(key='user', rate='60/m', block=True)
@require_GET
def get_interests(request):
    """The signed-in user's current interest selection (issues #446/#35):
    the preset bucket slugs they want to see and the freeform terms they
    entered, so the Settings picker can prefill and allow removal."""
    logger.info("Endpoint get_interests invoked by User")
    user = request.user
    data = {
        Fields.categories: sorted(user.interest_categories.values_list('slug', flat=True)),
        Fields.freeform: list(
            user.freeform_interests.order_by('creation_time').values_list('text', flat=True)),
    }
    return log_and_return_json("get_interests", data)


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='20/h', block=True)
@require_POST
def set_interests(request):
    """Replace the signed-in user's positive-interest selection (issues #446/#35).

    Body: {"categories": [slug, ...], "freeform": [text, ...]}. Full-replace
    semantics power removal in Settings — anything omitted is dropped, empty
    arrays clear everything. Rate limited per user like set_bio since each
    non-stored freeform term runs a billable positivity + mapping classification.
    """
    logger.info("Endpoint set_interests invoked by User")
    data = _get_json_body(request)
    if data is None:
        return log_and_return_json("set_interests", {'error': "Invalid JSON data"}, status=400)

    categories = data.get(Fields.categories, [])
    freeform = data.get(Fields.freeform, [])
    if categories is None:
        categories = []
    if freeform is None:
        freeform = []
    if not isinstance(categories, list) or not isinstance(freeform, list):
        return log_and_return_json("set_interests", {
            'error': f"Invalid fields ['{Fields.categories}', '{Fields.freeform}']"},
            status=400)

    result = apply_user_interests(request.user, categories, freeform)
    logger.info(f"Interests updated for user_id: {request.user.id}")
    result['message'] = "Your interests have been updated."
    return log_and_return_json("set_interests", result)


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='30/h', block=True)
@require_POST
def register_device(request):
    """Register (or refresh) the caller's native push-notification token (issue #342).

    The client calls this after the OS grants notification permission, and again
    whenever the provider rotates the token. Upsert on the device's natural key
    (platform, token): re-registering a token that already exists just repoints
    it at the current user and bumps updated_at, so a device that changed
    accounts is moved rather than duplicated. Push is best-effort and never the
    source of truth (#282 reconciliation is), so this endpoint only records the
    token — delivery and dead-token pruning happen off the request path in the
    worker send path. Rate limited per user since a client should register a
    device at most a handful of times a day.
    """
    logger.info("Endpoint register_device invoked by User")
    data = _get_json_body(request)
    # _get_json_body returns any valid JSON; a non-object (e.g. a JSON array)
    # would make data.get(...) raise -> 500, so require a dict up front.
    if not isinstance(data, dict):
        return log_and_return_json("register_device", {'error': "Invalid JSON data"}, status=400)

    platform = data.get(Fields.platform)
    token = data.get(Fields.token)
    # Strip first, then validate and store the same value — so length is checked
    # against what actually gets persisted (and indexed), not the raw input.
    if isinstance(token, str):
        token = token.strip()
    invalid_fields = []
    # isinstance guard first: a non-string JSON value (list/object) is unhashable,
    # so `x not in <frozenset>` would raise TypeError -> 500 instead of a 400.
    if not isinstance(platform, str) or platform not in DEVICE_PLATFORMS:
        invalid_fields.append(Params.platform)
    # Real APNs/FCM tokens are printable, non-space ASCII (hex / base64url-ish).
    # Requiring that rejects junk — control chars or embedded whitespace that
    # would break a provider request (APNs URL path, FCM INVALID_ARGUMENT) — and
    # keeps len(token) == the UTF-8 byte size, so the length cap actually bounds
    # what lands in the (platform, token) UNIQUE index (a multibyte 1024-char
    # string could otherwise blow past PostgreSQL's btree row limit at insert).
    if (not isinstance(token, str) or not token or not token.isascii()
            or not token.isprintable() or ' ' in token
            or len(token) > MAX_DEVICE_TOKEN_LENGTH):
        invalid_fields.append(Params.token)
    if invalid_fields:
        return log_and_return_json(
            "register_device", {'error': f"Invalid fields {invalid_fields}"}, status=400)

    with transaction.atomic():
        # Locked, or a device being signed out (issue #699) could put its token
        # back just after that removed it.
        user = sessions.lock_user(request.user)
        session = Session.objects.filter(management_user=user, management_token=request.token).first()
        if session is None:
            return log_and_return_json("register_device", {'error': INVALID_SESSION_TOKEN}, status=401)
        DeviceToken.objects.update_or_create(
            platform=platform, token=token,
            defaults={'user': user, 'login_identifier': session.login_identifier},
        )
    logger.info(f"Device registered ({platform}) for user_id: {request.user.id}")
    return log_and_return_json("register_device", {'message': "Device registered."})


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='60/h', block=True)
@require_http_methods(["GET", "POST"])
def notification_preferences(request):
    """Read or update the caller's push notification preferences (issues
    #342/#343; the Settings "Notifications" toggles).

    GET returns one {type, label, parent, enabled} row per known push type, in
    display order with every parent before its children (issue #444: a master
    switch, then a switch per kind, then one per relationship source). The
    clients render a toggle per row generically — indented under `parent` and
    hidden while an ancestor is off — so a new type shows up everywhere with no
    client change. Each row's `enabled` is the user's own setting for that row,
    not the effective one; send_push requires the whole ancestor chain to be on.
    Preferences default to enabled. POST {type, enabled} upserts one type's
    preference; send_push consults these before sending, so a type toggled off
    (or under a parent toggled off) is never delivered on any device.
    """
    if request.method == 'GET':
        overrides = {p.notification_type: p.enabled
                     for p in NotificationPreference.objects.filter(user=request.user)}
        prefs = [{
            Fields.notification_type: notification_type,
            Fields.label: label,
            Fields.parent: parent,
            Fields.enabled: overrides.get(notification_type, True),
        } for notification_type, label, parent in PUSH_TYPE_TREE]
        return log_and_return_json("notification_preferences", {Fields.preferences: prefs})

    if request.method == 'POST':
        data = _get_json_body(request)
        # Require a JSON object: a non-object (e.g. a JSON array) would make
        # data.get(...) raise -> 500.
        if not isinstance(data, dict):
            return log_and_return_json(
                "notification_preferences", {'error': "Invalid JSON data"}, status=400)
        notification_type = data.get(Fields.notification_type)
        enabled = data.get(Fields.enabled)
        invalid_fields = []
        # isinstance guard first: a non-string (unhashable) type value would make
        # `x not in <frozenset>` raise TypeError -> 500 instead of a 400.
        if not isinstance(notification_type, str) or notification_type not in PUSH_TYPES:
            invalid_fields.append(Params.notification_type)
        if not isinstance(enabled, bool):
            invalid_fields.append(Params.enabled)
        if invalid_fields:
            return log_and_return_json(
                "notification_preferences", {'error': f"Invalid fields {invalid_fields}"}, status=400)
        NotificationPreference.objects.update_or_create(
            user=request.user, notification_type=notification_type, defaults={'enabled': enabled})
        logger.info(f"Notification pref {notification_type}={enabled} for user_id: {request.user.id}")
        return log_and_return_json("notification_preferences", {
            Fields.notification_type: notification_type, Fields.enabled: enabled})

    # Unreachable: @require_http_methods already 405s any other verb (with the
    # Allow header). Kept as a defensive default so the view always returns.
    return log_and_return_json(
        "notification_preferences", {'error': "Method not allowed"}, status=405)


@api_login_required
@ratelimit(key='user', rate='30/m', block=True)
@require_GET
def get_followers(request):
    """List the users who follow the requester.

    Only ever returns the signed-in user's own followers — there is no username
    parameter, so a follower/following list can't be requested for anyone else.

    Filtered through searchable_users (issue #398), which drops two kinds of
    account for different reasons:
    - Cross-age-band accounts: get_profile_details returns "User not found" for
      a cross-band profile, so listing it here is the "couldn't load them" dead
      end from the bug report, and surfacing it would leak a cross-band
      account's existence — the age-segregation invariant forbids it (see
      docs/age-and-identity.md).
    - Shadow-banned accounts: their profile still opens, but shadow-ban
      semantics keep the account hidden from everyone else, so it is excluded
      here just as user search excludes it.
    """
    logger.info("Endpoint get_followers invoked by IP or User")
    # request.user.followers is the reverse side of the (non-symmetrical)
    # `following` relation: everyone with request.user in their `following`.
    followers = searchable_users(
        request.user.followers.all(), request.user
    ).order_by('username')

    users_data = [
        {
            Fields.username: user.username,
            Fields.identity_is_verified: user.identity_is_verified,
            **_author_identity_fields(user),
        }
        for user in followers
    ]
    logger.info(f"Get followers successful: count: {len(users_data)} for user_id: {request.user.id}")
    return log_and_return_json("get_followers", users_data, safe=False)


@api_login_required
@ratelimit(key='user', rate='30/m', block=True)
@require_GET
def get_following(request):
    """List the users the requester follows.

    Only ever returns the signed-in user's own following list — there is no
    username parameter, so this can't be requested for anyone else.

    Filtered through searchable_users (issue #398), for two distinct reasons: a
    cross-age-band profile is unopenable — get_profile_details returns "User not
    found" for it — so listing it is a dead end and would leak a cross-band
    account's existence (docs/age-and-identity.md); a shadow-banned account's
    profile still opens, but shadow-ban semantics keep it hidden from everyone
    else, so it is excluded here just as user search excludes it.
    """
    logger.info("Endpoint get_following invoked by IP or User")
    following = searchable_users(
        request.user.following.all(), request.user
    ).order_by('username')

    users_data = [
        {
            Fields.username: user.username,
            Fields.identity_is_verified: user.identity_is_verified,
            **_author_identity_fields(user),
        }
        for user in following
    ]
    logger.info(f"Get following successful: count: {len(users_data)} for user_id: {request.user.id}")
    return log_and_return_json("get_following", users_data, safe=False)


@api_login_required
@ratelimit(key='user', rate='30/m', block=True)
@require_GET
def get_current_user(request):
    """Return the signed-in account's own username and registered email for the
    Settings "Contact Information" section (issues #194/#197). Scoped to
    request.user, so it can only ever reveal the requester's own address."""
    logger.info("Endpoint get_current_user invoked by User")
    data = {
        Fields.username: request.user.username,
        Fields.email: request.user.email,
        # The private account setting (issue #96), so Settings can show its toggle.
        Fields.is_private: request.user.is_private,
        # Changing the username or email (issue #594): an address awaiting its
        # confirmation link, whether a change asks for the password (or for a
        # Google re-sign-in instead), and when the next rename is allowed.
        Fields.pending_email: request.user.pending_email,
        Fields.has_password: request.user.has_usable_password(),
        Fields.next_username_change_time: _next_username_change_time(request.user),
        **_former_username_fields(request.user),
        # Which version of the policies the member last agreed to (issue #620),
        # so clients skip the re-accept prompt when it is not older than the
        # version they bundle. Null when nothing is on record.
        Fields.policies_accepted_version: request.user.policies_accepted_version,
    }
    logger.info(f"Get current user successful for user_id: {request.user.id}")
    response = log_and_return_json("get_current_user", data, status=200)
    # The body is personal data (email address), so keep intermediary proxies
    # and browsers from caching it, matching the auth/token responses.
    response['Cache-Control'] = 'no-store'
    return response


@api_login_required
@ratelimit(key='user', rate='30/m', block=True)
@require_GET
def get_signed_in_devices(request):
    """Where the account is signed in, for Settings → Signed-In Devices
    (issue #699): the device asking first, then the most recently used."""
    logger.info("Endpoint get_signed_in_devices invoked by User")
    response = log_and_return_json("get_signed_in_devices", {
        Fields.devices: sessions.list_devices(request.user, request.token)})
    # IP addresses are personal data; see get_current_user.
    response['Cache-Control'] = 'no-store'
    return response


def _sign_out_devices(view_name, request, sign_out):
    """Run sign_out(user, current login identifier) under the user's row lock,
    unless the caller's own session ended while it waited. `sign_out` returns
    an error message, or None."""
    with transaction.atomic():
        user = sessions.lock_user(request.user)
        session = Session.objects.filter(management_user=user, management_token=request.token).first()
        if session is None:
            return log_and_return_json(view_name, {'error': INVALID_SESSION_TOKEN}, status=401)
        error = sign_out(user, sessions.ensure_login_identifier(session))
    if error is not None:
        return log_and_return_json(view_name, {'error': error}, status=400)
    return log_and_return_json(view_name, {'message': 'Signed out'})


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='30/m', block=True)
@require_POST
def sign_out_device(request, device_identifier):
    """Sign one other device out. Succeeds for one that is already signed out,
    or was never this account's: either way it isn't signed in now."""
    logger.info("Endpoint sign_out_device invoked by User")

    def sign_out(user, current):
        if device_identifier == current:
            # logout/ also clears the browser's cookies.
            return "Use log out to sign out of this device"
        sessions.end_login(user, device_identifier)

    return _sign_out_devices("sign_out_device", request, sign_out)


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='30/m', block=True)
@require_POST
def sign_out_other_devices(request):
    """Sign out every device except the one asking."""
    logger.info("Endpoint sign_out_other_devices invoked by User")
    return _sign_out_devices("sign_out_other_devices", request, sessions.end_other_logins)


@api_login_required
@ratelimit(key='user', rate='30/m', block=True)
@require_GET
def get_profile_details(request, username):
    logger.info("Endpoint get_profile_details invoked by IP or User")
    # user is on request.user (requesting_user)
    if not is_valid_pattern(username, Patterns.username):
        return log_and_return_json("get_profile_details", {'error': "Invalid username"}, status=400)

    profile_user = get_user_by_handle(username)
    if not profile_user:
        logger.warning(f"Get profile details failed: User with username fragment not found")
        return log_and_return_json("get_profile_details", {'error': "User not found"}, status=400)

    # Adults and underage accounts cannot view each other's profiles
    # (issue #329). Report it as not found (not a distinct error) so neither
    # side can confirm the other exists by name. An account sees its own profile.
    if profile_user != request.user and not in_same_age_band(request.user, profile_user):
        logger.warning("Get profile details refused: requester and profile are in different age bands")
        return log_and_return_json("get_profile_details", {'error': "User not found"}, status=400)

    # A private account shows non-followers none of its counts (issue #96) —
    # the grid is already empty for them via visible_posts, and the follower /
    # following numbers are the account's information too. Zeroed rather than
    # omitted, as for a blocker below, so clients keep a stable shape; the
    # clients hide the stats row for a locked profile instead of showing zeros.
    # Decided before counting, so a non-follower viewing a popular private
    # profile costs no count queries.
    if not privacy_admits(profile_user, request.user):
        post_count = follower_count = following_count = 0
    else:
        # Count only the posts the requesting user is allowed to see, so a
        # shadow-banned profile shows no posts to others (but all to its owner).
        post_count = visible_posts(profile_user.post_set.all(), request.user).count()

        # The follower/following counts must agree with the filtered lists
        # (issue #398): a shadow-banned or cross-age-band account is hidden from
        # the follower/following list, so it must not inflate the count either.
        # Apply the same searchable_users exclusion the list endpoints use —
        # mirroring how post_count above counts only visible_posts.
        follower_count = searchable_users(profile_user.followers.all(), request.user).count()
        following_count = searchable_users(profile_user.following.all(), request.user).count()

    # The follow edge (if any) carries the viewer's relationship category for
    # this profile user (issue #392); null when not following.
    follow_edge = UserFollow.objects.filter(user_from=request.user, user_to=profile_user).first()
    is_following = follow_edge is not None
    follow_category = follow_edge.category if follow_edge else None
    is_blocked = request.user.blocked.filter(pk=profile_user.pk).exists()

    # If I am blocked by them, should I see details?
    # Spec: "user B cannot search for user A".
    # Typically profiles are also hidden or return 404.
    # But `get_posts_for_user` will return empty.
    # Let's hide stats if blocked by them.
    is_blocked_by = request.user.blocked_by.filter(pk=profile_user.pk).exists()

    # Whether the viewer has asked to follow this (private) account and is
    # waiting on an answer (issue #96).
    follow_request_pending = FollowRequest.objects.filter(
        user_from=request.user, user_to=profile_user).exists()

    if is_blocked_by:
        # Return limited info or error?
        # Usually it looks like the user doesn't exist or empty profile.
        # Let's return empty stats.
        post_count = 0
        follower_count = 0
        following_count = 0
        is_following = False
        follow_category = None
        follow_request_pending = False

    # The approved, live profile photo (compressed + full-res fallback, like
    # posts). Hidden along with the stats when the profile has blocked the
    # requester, so a blocked user cannot even see their avatar.
    live_avatar = None if is_blocked_by else profile_user.profile_image_url

    # The bio (issue #380), moderated on write so safe to show to everyone —
    # except a requester the profile has blocked, who is redacted the same way as
    # the stats and avatar above so they cannot read the blocker's bio by name.
    visible_bio = "" if is_blocked_by else profile_user.bio
    # The mood (issue #628) is redacted the same way.
    visible_mood = "" if is_blocked_by else profile_user.mood

    data = {
        Fields.username: profile_user.username,
        Fields.post_count: post_count,
        Fields.follower_count: follower_count,
        Fields.following_count: following_count,
        Fields.is_following: is_following,
        Fields.follow_category: follow_category,
        Fields.is_private: profile_user.is_private,
        Fields.follow_request_pending: follow_request_pending,
        'is_blocked': is_blocked,
        Fields.identity_is_verified: profile_user.identity_is_verified,
        Fields.is_adult: profile_user.is_adult,
        Fields.profile_image_url: sign_compressed_url(live_avatar),
        Fields.profile_image_original_url: sign_original_url(live_avatar),
        # Keyed off live_avatar, so a requester the profile has blocked gets no
        # hash either — a blurred preview of the photo they were denied would
        # leak it back, one placeholder at a time.
        Fields.profile_image_blurhash: (
            profile_user.profile_image_blurhash if live_avatar else None),
        # Public join number — everyone can see "member #n" on any profile (#198).
        Fields.membership_number: profile_user.membership_number,
        # Empty string means the user has not set a bio (or the requester is
        # blocked; see visible_bio above).
        Fields.bio: visible_bio,
        # Empty string means no mood (or a blocked requester; see visible_mood).
        Fields.mood: visible_mood,
    }

    # The viewer's own standing report of this account (issue #602), so their
    # client can offer "Retract report" instead of "Report". Never anyone
    # else's: who reported an account is nobody's business but the reporter's.
    if profile_user.pk != request.user.pk:
        my_report = profile_user.account_reports.active().filter(user=request.user).first()
        data[Fields.is_reported] = my_report is not None
        data[Fields.report_reason] = my_report.reason if my_report is not None else None

    # Owner-only: the moderation state of a photo still under async review (or
    # the last rejected upload), so the owner's own client can show a
    # "reviewing" / "not approved" affordance. Never exposed for other users —
    # only the approved photo above is anyone else's business.
    if profile_user.pk == request.user.pk:
        pending_avatar = profile_user.pending_profile_image_url
        data[Fields.profile_image_status] = profile_user.profile_image_status
        data[Fields.profile_image_reason_code] = profile_user.profile_image_reason_code
        # The original (source-bucket) URL, not the compressed one: a just-
        # uploaded pending photo has no compressed copy yet (the Lambda runs
        # async), so the owner's immediate preview must point at the full-res
        # original or it would 404 to the placeholder.
        data[Fields.pending_profile_image_url] = sign_original_url(pending_avatar)
        # Incoming follow requests awaiting a decision (issue #96), so the owner's
        # client can badge its "Follow requests" entry. Counted through the same
        # searchable_users filter the request list applies, so the badge never
        # promises a request the list will not show.
        data[Fields.follow_request_count] = searchable_users(
            PositiveOnlySocialUser.objects.filter(
                pk__in=FollowRequest.objects.filter(user_to=profile_user).values('user_from_id')),
            request.user,
        ).count()

    return log_and_return_json("get_profile_details", data, status=200)


# =============================================================================
# APPEALS
# =============================================================================

def _appeal_target_type(appeal):
    """The kind of thing an appeal targets, or None if its target was deleted
    when the appeal was resolved (e.g. a denied post)."""
    if appeal.post_id:
        return APPEAL_TARGET_POST
    if appeal.comment_id:
        return APPEAL_TARGET_COMMENT
    if appeal.ban_id:
        return APPEAL_TARGET_BAN
    return None


def _appeal_target_identifier(appeal):
    if appeal.post_id:
        return appeal.post_id
    if appeal.comment_id:
        return appeal.comment_id
    if appeal.ban_id:
        return appeal.ban_id
    return None


@api_login_required
@ratelimit(key='user', rate='60/m', block=True)
@require_GET
def get_hidden_posts(request, batch):
    """The requesting user's own hidden posts, so they can see what was hidden
    and decide whether to appeal."""
    logger.info("Endpoint get_hidden_posts invoked by IP or User")
    if batch < 0:
        return log_and_return_json("get_hidden_posts", {'error': "Invalid batch parameter"}, status=400)

    # Pending posts have not been rejected (nothing to appeal yet) and final
    # rejections are terminal tombstones, so neither belongs on this screen.
    hidden = request.user.post_set.filter(hidden=True).exclude(
        hidden_reason__in=NON_APPEALABLE_HIDDEN_REASONS).order_by('-creation_time')
    batched = get_queryset_batch(hidden, batch, POST_BATCH_SIZE)
    appealed_ids = set(
        Appeal.objects.filter(post__in=batched).values_list('post_id', flat=True)
    )
    data = [
        {
            Fields.post_identifier: post.post_identifier,
            Fields.image_url: sign_compressed_url(post.image_url),
            Fields.image_blurhash: post.image_blurhash,
            Fields.is_uncompressed: post.is_uncompressed,
            Fields.caption: post.caption,
            **_caption_style_fields(post),
            Fields.hidden_reason: post.hidden_reason,
            Fields.creation_time: post.creation_time,
            Fields.has_appeal: post.post_identifier in appealed_ids,
        }
        for post in batched
    ]
    return log_and_return_json("get_hidden_posts", data, safe=False)


@api_login_required
@ratelimit(key='user', rate='60/m', block=True)
@require_GET
def get_hidden_comments(request, batch):
    """The requesting user's own hidden comments."""
    logger.info("Endpoint get_hidden_comments invoked by IP or User")
    if batch < 0:
        return log_and_return_json("get_hidden_comments", {'error': "Invalid batch parameter"}, status=400)

    hidden = Comment.objects.filter(author=request.user, hidden=True).order_by('-creation_time')
    batched = get_queryset_batch(hidden, batch, COMMENT_BATCH_SIZE)
    appealed_ids = set(
        Appeal.objects.filter(comment__in=batched).values_list('comment_id', flat=True)
    )
    data = [
        {
            Fields.comment_identifier: comment.comment_identifier,
            Fields.body: comment.body,
            Fields.body_formatting: comment.body_formatting,
            Fields.hidden_reason: comment.hidden_reason,
            Fields.creation_time: comment.creation_time,
            Fields.has_appeal: comment.comment_identifier in appealed_ids,
        }
        for comment in batched
    ]
    return log_and_return_json("get_hidden_comments", data, safe=False)


@api_login_required
@ratelimit(key='user', rate='60/m', block=True)
@require_GET
def get_my_appeals(request, batch):
    """The requesting user's appeals and their current status."""
    logger.info("Endpoint get_my_appeals invoked by IP or User")
    if batch < 0:
        return log_and_return_json("get_my_appeals", {'error': "Invalid batch parameter"}, status=400)

    appeals = request.user.appeals.order_by('-created')
    batched = get_queryset_batch(appeals, batch, POST_BATCH_SIZE)
    data = [
        {
            Fields.appeal_identifier: appeal.appeal_identifier,
            Fields.target_type: _appeal_target_type(appeal),
            Fields.target_identifier: _appeal_target_identifier(appeal),
            Fields.status: appeal.status,
            Fields.reason: appeal.reason,
            Fields.content_snapshot: appeal.content_snapshot,
            Fields.resolution_note: appeal.resolution_note,
            Fields.creation_time: appeal.created,
            Fields.resolved_time: appeal.resolved_time,
        }
        for appeal in batched
    ]
    return log_and_return_json("get_my_appeals", data, safe=False)


def _resolve_appeal_target(request, target_type, target_identifier):
    """Resolve and authorize the content an appeal targets. Returns
    (target_field, target_object, content_snapshot) or None if the caller may
    not appeal it (not theirs, not hidden, or not found).

    Only posts and comments are appealable in-app. Ban appeals go through the
    email-reply flow (see the suspension email) because an outright-banned user
    has no session and cannot reach an authenticated endpoint."""
    if target_type == APPEAL_TARGET_POST:
        if not is_valid_pattern(target_identifier, Patterns.uuid4):
            return None
        # A post pending classification has not been rejected (nothing to
        # appeal), and a final classifier rejection is terminal by definition.
        post = request.user.post_set.filter(
            post_identifier=target_identifier, hidden=True
        ).exclude(hidden_reason__in=NON_APPEALABLE_HIDDEN_REASONS).first()
        if post is None:
            return None
        return APPEAL_TARGET_POST, post, post.caption
    if target_type == APPEAL_TARGET_COMMENT:
        if not is_valid_pattern(target_identifier, Patterns.uuid4):
            return None
        comment = Comment.objects.filter(
            author=request.user, comment_identifier=target_identifier, hidden=True
        ).first()
        if comment is None:
            return None
        return APPEAL_TARGET_COMMENT, comment, comment.body
    return None


@csrf_exempt
@api_login_required
@ratelimit(key='user', rate='10/h', block=True)
@require_POST
def submit_appeal(request):
    """File an appeal against a hidden post or a hidden comment. One appeal per
    item: an item that already has an appeal (pending or resolved) cannot be
    appealed again. Ban appeals are not handled here — an outright-banned user
    has no session, so those go through the email-reply flow in the suspension
    email instead."""
    logger.info("Endpoint submit_appeal invoked by IP or User")
    data = _get_json_body(request)
    if data is None:
        return log_and_return_json("submit_appeal", {'error': "Invalid JSON data"}, status=400)

    target_type = data.get(Fields.target_type)
    target_identifier = data.get(Fields.target_identifier)
    reason = data.get(Fields.reason)

    # JSON values can be any type; reject non-string id/reason up front so the
    # validation below can't crash on them (UUID()/len() on a non-string would
    # otherwise 500).
    if target_type not in (APPEAL_TARGET_POST, APPEAL_TARGET_COMMENT):
        return log_and_return_json("submit_appeal", {'error': "Invalid target_type"}, status=400)
    if not isinstance(target_identifier, str):
        return log_and_return_json("submit_appeal", {'error': "Invalid target_identifier"}, status=400)
    if not isinstance(reason, str) or not reason or not is_valid_pattern(reason, Patterns.alphanumeric_with_special_chars):
        return log_and_return_json("submit_appeal", {'error': "Invalid reason"}, status=400)
    if len(reason) > MAX_APPEAL_REASON_LENGTH:
        return log_and_return_json(
            "submit_appeal",
            {'error': f"Reason exceeds maximum length of {MAX_APPEAL_REASON_LENGTH} characters"},
            status=400,
        )

    resolved = _resolve_appeal_target(request, target_type, target_identifier)
    if resolved is None:
        logger.warning(f"Submit appeal failed: target not found/appealable for user_id: {request.user.id}")
        return log_and_return_json("submit_appeal", {'error': "No appealable item with that identifier"}, status=400)

    target_field, target_object, content_snapshot = resolved

    # One appeal per item, regardless of status: an approval un-hides or a denial
    # removes the item, so a second appeal should never be needed. The exists()
    # check gives a friendly error in the common case; the unique constraint on
    # Appeal.post/comment is the real guard against two concurrent submissions
    # both passing this check.
    if Appeal.objects.filter(**{target_field: target_object}).exists():
        logger.warning(f"Submit appeal failed: item already appealed for user_id: {request.user.id}")
        return log_and_return_json("submit_appeal", {'error': "This item has already been appealed"}, status=400)

    try:
        appeal = Appeal.objects.create(
            appellant=request.user,
            reason=reason,
            content_snapshot=content_snapshot,
            **{target_field: target_object},
        )
    except IntegrityError:
        logger.warning(f"Submit appeal race: item already appealed for user_id: {request.user.id}")
        return log_and_return_json("submit_appeal", {'error': "This item has already been appealed"}, status=400)

    logger.info(f"Appeal submitted: appeal_id: {appeal.appeal_identifier} ({target_type}) for user_id: {request.user.id}")
    return log_and_return_json("submit_appeal", {Fields.appeal_identifier: appeal.appeal_identifier}, status=201)
