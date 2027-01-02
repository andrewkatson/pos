"""Logins, as the "Signed-In Devices" list in Settings shows them (issue #699).

One sign-in on one device can own many Session rows: every remember-me refresh
issues a new session token and leaves the old one valid, since another tab may
still be using it. They all carry the `login_identifier` the sign-in was given,
and so do its LoginCookie and the push token registered under it. A device in
the list is one such login, and signing it out removes all of them together.

Callers that end or extend a login hold the user's row lock (lock_user), so a
remember-me refresh in flight can't bring back a login that was just ended.
"""
import uuid
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import F, Q, Window
from django.db.models.functions import RowNumber
from django.utils import timezone

from .constants import Fields
from .device_identity import ANDROID_APP, ANDROID_LIBRARY, IOS_APP, IOS_LIBRARY, get_device_type
from .models import DeviceToken, LoginCookie, Session
from .utils import generate_login_cookie_token, generate_management_token, generate_series_identifier

MAX_USER_AGENT_LENGTH = Session._meta.get_field('user_agent').max_length

# How stale last_active_time may get before a request writes it again, so that
# browsing the app doesn't cost a write per request.
SESSION_ACTIVITY_INTERVAL = timedelta(minutes=15)

# Stands for every session from before logins were identified that has not been
# used since: nothing says which device those belong to, so they are one entry.
EARLIER_LOGINS_IDENTIFIER = uuid.UUID(int=0)
EARLIER_LOGINS_NAME = 'Earlier sign-ins'

# Checked in order: most browsers also name the ones they descend from.
_BROWSERS = [
    ('edg', 'Edge'),
    ('opr/', 'Opera'),
    ('samsungbrowser', 'Samsung Internet'),
    ('firefox', 'Firefox'),
    ('fxios', 'Firefox'),
    ('chrome', 'Chrome'),
    ('crios', 'Chrome'),
    ('safari', 'Safari'),
]


def get_user_agent(request):
    return (request.META.get('HTTP_USER_AGENT', '') or '')[:MAX_USER_AGENT_LENGTH]


def describe_device(user_agent):
    """A short name for the device, e.g. "Chrome on macOS" or "Vibes for iOS"."""
    device_type = get_device_type(user_agent)
    user_agent = user_agent.lower()
    if any(app in user_agent for app in (ANDROID_APP, ANDROID_LIBRARY, IOS_APP, IOS_LIBRARY)):
        return f'Vibes for {device_type}'
    browser = next((name for marker, name in _BROWSERS if marker in user_agent), None)
    if browser is None:
        return device_type
    return browser if device_type == get_device_type('') else f'{browser} on {device_type}'


def lock_user(user):
    """Lock the user's row. Call inside a transaction."""
    return get_user_model().objects.select_for_update(no_key=True).get(pk=user.pk)


def create_session(user, ip, request, login_identifier, **fields):
    """A new session belonging to `login_identifier`. `login_time` defaults to
    now; a refresh passes on the one of the login it continues."""
    now = timezone.now()
    return user.session_set.create(**{
        'management_token': generate_management_token(),
        'ip': ip,
        'user_agent': get_user_agent(request),
        'login_identifier': login_identifier,
        'login_time': now,
        'last_active_time': now,
        **fields,
    })


def start_login(user, ip, request, remember_me):
    """The session of a new login, and its remember-me cookie or None.

    Made together under the user's row lock: a sign-out of the other devices
    must end both or neither, not take the cookie and leave the session."""
    login_identifier = uuid.uuid4()
    login_cookie = None
    with transaction.atomic():
        lock_user(user)
        if remember_me:
            login_cookie = user.logincookie_set.create(
                series_identifier=generate_series_identifier(),
                token=generate_login_cookie_token(),
                login_identifier=login_identifier)
        session = create_session(user, ip, request, login_identifier)
    return session, login_cookie


def ensure_login_identifier(session, login_identifier=None):
    """The session's login identifier, giving it one first if it predates them.
    None if the session has ended. Call with the user's row locked: otherwise a
    session could leave "Earlier sign-ins" while those are being signed out."""
    if session.login_identifier is None:
        Session.objects.filter(pk=session.pk, login_identifier__isnull=True).update(
            login_identifier=login_identifier or uuid.uuid4())
        session.login_identifier = Session.objects.filter(pk=session.pk).values_list(
            'login_identifier', flat=True).first()
    return session.login_identifier


def record_activity(session, ip, request):
    """Note that the session was just used, from where and by what. Returns False
    if it turned out to have ended."""
    if session.login_identifier is None:
        with transaction.atomic():
            lock_user(session.management_user)
            if ensure_login_identifier(session) is None:
                return False
    now = timezone.now()
    if session.last_active_time is not None and now - session.last_active_time < SESSION_ACTIVITY_INTERVAL:
        return True
    # update(), not save(): save() would put back a session signed out meanwhile.
    # It checks the interval again because `session` was read earlier: of several
    # requests at once, only one should write.
    Session.objects.filter(
        Q(last_active_time__isnull=True) | Q(last_active_time__lte=now - SESSION_ACTIVITY_INTERVAL),
        pk=session.pk,
    ).update(last_active_time=now, ip=ip, user_agent=get_user_agent(request))
    return True


def list_devices(user, current_token):
    """The user's logins: the current one first, then the most recently used."""
    sessions = Session.objects.filter(management_user=user)
    current = sessions.filter(management_token=current_token).values_list('login_identifier', flat=True).first()
    # Only each login's most recently used session: every refresh adds one, so a
    # login can have hundreds. Those with no login identifier count as one.
    most_recent_first = (F('last_active_time').desc(nulls_last=True), F('pk').desc())
    latest = {session.login_identifier: session for session in sessions.annotate(
        recency=Window(RowNumber(), partition_by=F('login_identifier'), order_by=most_recent_first),
    ).filter(recency=1).order_by(*most_recent_first)}
    earlier = latest.pop(None, None)

    devices = [{
        Fields.device_identifier: identifier,
        Fields.device_name: describe_device(session.user_agent),
        Fields.ip: session.ip,
        Fields.login_time: session.login_time,
        Fields.last_active_time: session.last_active_time,
        Fields.is_current: identifier == current,
    } for identifier, session in latest.items()]
    devices.sort(key=lambda device: not device[Fields.is_current])
    if earlier is not None:
        devices.append({
            Fields.device_identifier: EARLIER_LOGINS_IDENTIFIER,
            Fields.device_name: EARLIER_LOGINS_NAME,
            Fields.ip: None,
            Fields.login_time: None,
            Fields.last_active_time: None,
            Fields.is_current: False,
        })
    return devices


def end_login(user, login_identifier):
    """Sign out one device. Call with the user's row locked."""
    if login_identifier == EARLIER_LOGINS_IDENTIFIER:
        _end_logins(user, Q(login_identifier__isnull=True))
    else:
        _end_logins(user, Q(login_identifier=login_identifier))


def end_other_logins(user, login_identifier):
    """Sign out every device but this one. Call with the user's row locked."""
    _end_logins(user, ~Q(login_identifier=login_identifier))


def _end_logins(user, logins):
    # A cookie with no identifier stays: it may belong to the device asking,
    # which gets its session identified before its cookie. Another device's is no
    # use once its sessions are gone, as a refresh needs a live one.
    LoginCookie.objects.filter(logins, cookie_user=user, login_identifier__isnull=False).delete()
    Session.objects.filter(logins, management_user=user).delete()
    # Or the device would go on showing this account's notifications. It
    # registers again the next time someone signs in on it. A token from before
    # logins were identified may be this device's, so those go too: any other
    # device registers its own again the next time it is opened.
    DeviceToken.objects.filter(logins | Q(login_identifier__isnull=True), user=user).delete()


def drop_unverified_logins(user):
    """Discard the session registration issued. It was no use until the email
    was verified and no client keeps it, so once it is, it would only show up as
    a device nobody is signed in on."""
    Session.objects.filter(management_user=user).delete()
    LoginCookie.objects.filter(cookie_user=user).delete()
