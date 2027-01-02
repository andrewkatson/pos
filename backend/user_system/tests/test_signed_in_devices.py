import uuid
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.db.models.signals import post_init
from django.test import Client, SimpleTestCase
from django.urls import reverse
from django.utils import timezone

from .test_constants import false, true
from .test_parent_case import PositiveOnlySocialTestCase
from .. import sessions
from ..constants import Fields, INVALID_SESSION_TOKEN
from ..models import DeviceToken, LoginCookie, Session
from ..views import _link_google_identity

CHROME_MAC = ('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) '
              'Chrome/140.0.0.0 Safari/537.36')
SAFARI_IPHONE = ('Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) '
                 'Version/18.0 Mobile/15E148 Safari/604.1')
IOS_APP = 'Positive%20Only%20Social/1 CFNetwork/3860.100.1 Darwin/25.0.0'
ANDROID_APP = 'okhttp/4.12.0'


class DescribeDeviceTests(SimpleTestCase):

    def test_names(self):
        for user_agent, name in (
            ('Vibes-iOS/1.05.04 (iOS 18.1.0; iPhone16,2)', 'Vibes for iOS'),
            ('Vibes-Android/1.01.07 (Android 14; Pixel 7)', 'Vibes for Android'),
            # App versions from before they named themselves.
            (IOS_APP, 'Vibes for iOS'),
            (ANDROID_APP, 'Vibes for Android'),
            (CHROME_MAC, 'Chrome on macOS'),
            (CHROME_MAC + ' Edg/140.0.0.0', 'Edge on macOS'),
            (CHROME_MAC + ' OPR/120.0.0.0', 'Opera on macOS'),
            (SAFARI_IPHONE, 'Safari on iOS'),
            (SAFARI_IPHONE.replace('Version/18.0', 'CriOS/140.0'), 'Chrome on iOS'),
            ('Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0', 'Firefox on Linux'),
            ('Mozilla/5.0 (Windows NT 10.0; Win64; x64)', 'Windows'),
            ('curl/8.0', 'Unknown device'),
            ('', 'Unknown device'),
        ):
            with self.subTest(user_agent=user_agent):
                self.assertEqual(sessions.describe_device(user_agent), name)


class SignedInDevicesTests(PositiveOnlySocialTestCase):

    def setUp(self):
        super().setUp()
        self.register_user_and_setup_local_fields()
        self.user = get_user_model().objects.get(username=self.local_username)
        # Start from nothing: registration signed in too.
        Session.objects.filter(management_user=self.user).delete()

    def test_old_code_can_still_sign_in_once_migrated(self):
        """A deploy migrates first and restarts the servers after."""
        with connection.cursor() as cursor:
            cursor.execute(
                'INSERT INTO user_system_session (management_token, management_user_id, ip) VALUES (%s, %s, %s)',
                ['old-code-token', Session._meta.get_field('management_user').get_db_prep_value(
                    self.user.pk, connection), '203.0.113.7'])
            cursor.execute(
                'INSERT INTO user_system_logincookie (series_identifier, token, cookie_user_id) VALUES (%s, %s, %s)',
                [LoginCookie._meta.pk.get_db_prep_value(uuid.uuid4(), connection), 'old-code-cookie',
                 LoginCookie._meta.get_field('cookie_user').get_db_prep_value(self.user.pk, connection)])

        self.assertEqual(Session.objects.get(management_token='old-code-token').user_agent, '')

    def _login(self, user_agent=CHROME_MAC, ip='203.0.113.7', remember_me=false):
        """Sign in on a device of its own; returns the response body."""
        response = Client().post(reverse('login_user'), data={
            'username_or_email': self.local_username,
            'password': self.local_password,
            'remember_me': remember_me,
        }, content_type='application/json', HTTP_USER_AGENT=user_agent, REMOTE_ADDR=ip)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def _refresh(self, login, user_agent=CHROME_MAC):
        return Client().post(reverse('login_user_with_remember_me'), data={
            field: login[field] for field in (
                Fields.session_management_token, Fields.series_identifier, Fields.login_cookie_token)
        }, content_type='application/json', HTTP_USER_AGENT=user_agent)

    def _call(self, method, view, token, user_agent=CHROME_MAC, data=None, **kwargs):
        return getattr(Client(), method)(
            reverse(view, kwargs=kwargs), data=data, content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {token}', HTTP_USER_AGENT=user_agent)

    def _devices(self, token):
        response = self._call('get', 'get_signed_in_devices', token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Cache-Control'], 'no-store')
        return response.json()[Fields.devices]

    def _sign_out(self, token, device_identifier):
        return self._call('post', 'sign_out_device', token, device_identifier=device_identifier)

    def _is_signed_in(self, token):
        return self._call('get', 'get_current_user', token).status_code == 200

    def _make_legacy(self, **filters):
        """Rewrite sessions and cookies as they were before this feature."""
        Session.objects.filter(management_user=self.user, **filters).update(
            login_identifier=None, user_agent='', login_time=None, last_active_time=None)
        LoginCookie.objects.filter(cookie_user=self.user).update(login_identifier=None)

    # --- Listing ---

    def test_lists_each_login_with_the_current_device_first(self):
        mac = self._login()[Fields.session_management_token]
        self._login(IOS_APP, ip='198.51.100.1')
        self._login(ANDROID_APP, ip='198.51.100.2')

        devices = self._devices(mac)

        self.assertEqual([(d[Fields.device_name], d[Fields.ip], d[Fields.is_current]) for d in devices], [
            ('Chrome on macOS', '203.0.113.7', True),
            ('Vibes for Android', '198.51.100.2', False),
            ('Vibes for iOS', '198.51.100.1', False),
        ])
        for device in devices:
            self.assertIsNotNone(device[Fields.login_time])
            self.assertIsNotNone(device[Fields.last_active_time])

    def test_never_returns_a_session_token(self):
        token = self._login()[Fields.session_management_token]
        response = self._call('get', 'get_signed_in_devices', token)
        self.assertNotIn(token, response.content.decode())

    def test_lists_only_the_callers_own_devices(self):
        token = self._login()[Fields.session_management_token]
        self.make_user_with_prefix('second')
        self.assertEqual(len(self._devices(token)), 1)

    def test_remember_me_refreshes_stay_one_device(self):
        login = self._login(IOS_APP, remember_me=true)
        before = self._devices(login[Fields.session_management_token])[0]
        for _ in range(3):
            login.update(self._refresh(login, IOS_APP).json())

        devices = self._devices(login[Fields.session_management_token])

        self.assertEqual(len(devices), 1)
        self.assertTrue(devices[0][Fields.is_current])
        self.assertEqual(devices[0][Fields.device_identifier], before[Fields.device_identifier])
        self.assertEqual(devices[0][Fields.login_time], before[Fields.login_time])

    def test_requires_a_session(self):
        self.assertEqual(Client().get(reverse('get_signed_in_devices')).status_code, 401)
        self.assertEqual(Client().post(reverse('sign_out_other_devices')).status_code, 401)
        self.assertEqual(Client().post(reverse(
            'sign_out_device', kwargs={'device_identifier': uuid.uuid4()})).status_code, 401)

    def test_loads_one_session_per_device_however_often_it_was_refreshed(self):
        token = self._login()[Fields.session_management_token]
        phone = self._login(IOS_APP, remember_me=true)
        for _ in range(5):
            phone.update(self._refresh(phone, IOS_APP).json())
        Session.objects.filter(management_token=phone[Fields.session_management_token]).update(ip='203.0.113.9')

        loaded = []

        def record(instance, **kwargs):
            loaded.append(instance)

        post_init.connect(record, sender=Session)
        self.addCleanup(post_init.disconnect, record, sender=Session)
        devices = sessions.list_devices(self.user, token)

        self.assertEqual(len(loaded), len(devices))
        self.assertEqual([(d[Fields.is_current], d[Fields.ip]) for d in devices][:2],
                         [(True, '203.0.113.7'), (False, '203.0.113.9')])

    # --- Activity ---

    def test_activity_is_recorded_at_most_once_per_interval(self):
        token = self._login()[Fields.session_management_token]
        recent = timezone.now() - sessions.SESSION_ACTIVITY_INTERVAL / 2
        Session.objects.update(last_active_time=recent)
        self._is_signed_in(token)
        self.assertEqual(Session.objects.get(management_token=token).last_active_time, recent)

        Session.objects.update(last_active_time=timezone.now() - timedelta(days=3))
        self._is_signed_in(token)
        session = Session.objects.get(management_token=token)
        self.assertLess(timezone.now() - session.last_active_time, timedelta(minutes=1))
        self.assertEqual(session.ip, '127.0.0.1')  # where it was last used from

    def test_activity_does_not_bring_back_an_ended_session(self):
        token = self._login()[Fields.session_management_token]
        session = Session.objects.get(management_token=token)
        session.last_active_time = None
        Session.objects.all().delete()
        sessions.record_activity(session, '127.0.0.1', Client().get('/').wsgi_request)
        self.assertFalse(Session.objects.filter(management_token=token).exists())

    def test_only_one_of_several_requests_at_once_records_activity(self):
        token = self._login()[Fields.session_management_token]
        for idle_since in (timezone.now() - timedelta(days=3), None):
            with self.subTest(idle_since=idle_since):
                Session.objects.update(last_active_time=idle_since)
                # Each request reads the session before either writes.
                first, second = (Session.objects.get(management_token=token) for _ in range(2))
                request = Client().get('/').wsgi_request
                self.assertTrue(sessions.record_activity(first, '203.0.113.1', request))
                self.assertTrue(sessions.record_activity(second, '203.0.113.2', request))
                self.assertEqual(Session.objects.get(management_token=token).ip, '203.0.113.1')

    # --- Signing out one device ---

    def test_signs_out_one_device_only(self):
        mac = self._login()[Fields.session_management_token]
        phone = self._login(IOS_APP, remember_me=true)
        tablet = self._login(ANDROID_APP)[Fields.session_management_token]
        phone_id = next(d for d in self._devices(mac) if d[Fields.device_name] == 'Vibes for iOS')[
            Fields.device_identifier]

        self.assertEqual(self._sign_out(mac, phone_id).status_code, 200)

        response = self._call('get', 'get_current_user', phone[Fields.session_management_token])
        self.assertEqual((response.status_code, response.json()['error']), (401, INVALID_SESSION_TOKEN))
        self.assertEqual(self._refresh(phone, IOS_APP).status_code, 400)
        self.assertFalse(LoginCookie.objects.filter(cookie_user=self.user).exists())
        self.assertTrue(self._is_signed_in(mac))
        self.assertTrue(self._is_signed_in(tablet))

    def test_signs_out_every_session_the_login_was_refreshed_into(self):
        mac = self._login()[Fields.session_management_token]
        phone = self._login(IOS_APP, remember_me=true)
        tokens = [phone[Fields.session_management_token]]
        phone.update(self._refresh(phone, IOS_APP).json())
        tokens.append(phone[Fields.session_management_token])

        self._sign_out(mac, self._devices(mac)[1][Fields.device_identifier])

        for token in tokens:
            self.assertFalse(self._is_signed_in(token))

    def test_signing_out_stops_that_devices_notifications(self):
        mac = self._login()[Fields.session_management_token]
        phone = self._login(IOS_APP)[Fields.session_management_token]
        for token, platform in ((mac, 'web'), (phone, 'ios')):
            self.assertEqual(self._call('post', 'register_device', token, data={
                Fields.platform: platform, Fields.token: f'{platform}-token'}).status_code, 200)

        self._sign_out(mac, self._devices(mac)[1][Fields.device_identifier])

        self.assertEqual(list(DeviceToken.objects.values_list('platform', flat=True)), ['web'])

    def test_signing_out_removes_push_tokens_from_before_logins_were_identified(self):
        # Nothing says which device such a token belongs to, so it may be the
        # one being signed out. The others register again when next opened.
        mac = self._login()[Fields.session_management_token]
        phone = self._login(IOS_APP)[Fields.session_management_token]
        self._call('post', 'register_device', mac, data={Fields.platform: 'web', Fields.token: 'web-token'})
        DeviceToken.objects.create(user=self.user, platform='ios', token='old-token')
        other = get_user_model().objects.create_user(username='someone_else', email='else@test.com')
        DeviceToken.objects.create(user=other, platform='ios', token='other-token')

        self._sign_out(mac, self._devices(mac)[1][Fields.device_identifier])

        self.assertFalse(self._is_signed_in(phone))
        self.assertEqual(set(DeviceToken.objects.values_list('token', flat=True)), {'web-token', 'other-token'})

    def test_refuses_to_sign_out_the_current_device(self):
        token = self._login()[Fields.session_management_token]
        self.assertEqual(self._sign_out(token, self._devices(token)[0][Fields.device_identifier]).status_code, 400)
        self.assertTrue(self._is_signed_in(token))

    def test_cannot_sign_out_another_accounts_device(self):
        token = self._login()[Fields.session_management_token]
        other = self.make_user_with_prefix('second')[Fields.session_management_token]
        other_id = Session.objects.get(management_token=other).login_identifier

        # Nothing to sign out of this account, so it reports success.
        self.assertEqual(self._sign_out(token, other_id).status_code, 200)

        self.assertTrue(self._is_signed_in(other))

    def test_signing_out_twice_succeeds(self):
        mac = self._login()[Fields.session_management_token]
        self._login(IOS_APP)
        phone_id = self._devices(mac)[1][Fields.device_identifier]
        self.assertEqual(self._sign_out(mac, phone_id).status_code, 200)
        self.assertEqual(self._sign_out(mac, phone_id).status_code, 200)

    def test_a_device_signed_out_meanwhile_cannot_sign_others_out(self):
        """The hook runs between the login check and the lock."""
        mac = self._login()[Fields.session_management_token]
        phone = self._login(IOS_APP)[Fields.session_management_token]
        lock_user = sessions.lock_user

        def end_then_lock(user):
            Session.objects.filter(management_token=phone).delete()
            return lock_user(user)

        with patch.object(sessions, 'lock_user', side_effect=end_then_lock):
            response = self._call('post', 'sign_out_other_devices', phone)

        self.assertEqual(response.status_code, 401)
        self.assertTrue(self._is_signed_in(mac))

    # --- Signing out the others ---

    def test_signs_out_all_other_devices(self):
        mac = self._login(remember_me=true)
        others = [self._login(agent, remember_me=true)[Fields.session_management_token]
                  for agent in (IOS_APP, ANDROID_APP)]
        other_account = self.make_user_with_prefix('second')[Fields.session_management_token]

        token = mac[Fields.session_management_token]
        self.assertEqual(self._call('post', 'sign_out_other_devices', token).status_code, 200)

        for other in others:
            self.assertFalse(self._is_signed_in(other))
        self.assertEqual(len(self._devices(token)), 1)
        self.assertEqual(self._refresh(mac).status_code, 200)  # still remembered here
        self.assertTrue(self._is_signed_in(other_account))

    # --- Logging out ---

    def test_logout_ends_the_whole_login(self):
        mac = self._login()[Fields.session_management_token]
        phone = self._login(IOS_APP, remember_me=true)
        phone.update(self._refresh(phone, IOS_APP).json())
        token = phone[Fields.session_management_token]
        self._call('post', 'register_device', token, data={Fields.platform: 'ios', Fields.token: 'ios-token'})

        self.assertEqual(self._call('post', 'logout_user', token).status_code, 200)

        self.assertEqual(len(self._devices(mac)), 1)
        self.assertFalse(LoginCookie.objects.filter(cookie_user=self.user).exists())
        self.assertFalse(DeviceToken.objects.exists())

    # --- Sessions from before logins were identified ---

    def test_unused_older_sessions_are_one_entry(self):
        mac = self._login()[Fields.session_management_token]
        old = [self._login(IOS_APP, remember_me=true)[Fields.session_management_token] for _ in range(3)]
        self._make_legacy(management_token__in=old)

        devices = self._devices(mac)

        self.assertEqual([d[Fields.device_name] for d in devices], ['Chrome on macOS', 'Earlier sign-ins'])
        self.assertIsNone(devices[1][Fields.last_active_time])

        self.assertEqual(self._sign_out(mac, devices[1][Fields.device_identifier]).status_code, 200)
        self.assertEqual(len(self._devices(mac)), 1)

    def test_signing_others_out_keeps_an_older_remembered_login_working(self):
        # Using the session identifies it, but not yet its cookie.
        for sign_out in (
                lambda token: self._call('post', 'sign_out_other_devices', token),
                lambda token: self._sign_out(token, sessions.EARLIER_LOGINS_IDENTIFIER)):
            mac = self._login(remember_me=true)
            phone = self._login(IOS_APP, remember_me=true)
            self._make_legacy()

            self.assertEqual(sign_out(mac[Fields.session_management_token]).status_code, 200)

            self.assertEqual(self._refresh(mac).status_code, 200)
            self.assertEqual(self._refresh(phone, IOS_APP).status_code, 400)

    def test_sign_out_others_includes_older_sessions(self):
        mac = self._login()[Fields.session_management_token]
        old = self._login(IOS_APP)[Fields.session_management_token]
        self._make_legacy(management_token=old)
        self._call('post', 'sign_out_other_devices', mac)
        self.assertFalse(Session.objects.filter(management_token=old).exists())

    def test_an_older_session_becomes_a_device_when_used(self):
        token = self._login()[Fields.session_management_token]
        self._make_legacy()

        devices = self._devices(token)

        self.assertEqual(len(devices), 1)
        self.assertEqual(devices[0][Fields.device_name], 'Chrome on macOS')
        self.assertTrue(devices[0][Fields.is_current])
        self.assertIsNone(devices[0][Fields.login_time])  # not known

    def test_refreshing_an_older_login_identifies_it_and_its_cookie(self):
        phone = self._login(IOS_APP, remember_me=true)
        self._make_legacy()

        phone.update(self._refresh(phone, IOS_APP).json())

        self.assertEqual(len(self._devices(phone[Fields.session_management_token])), 1)
        identifiers = set(Session.objects.filter(management_user=self.user).values_list('login_identifier', flat=True))
        self.assertEqual(identifiers, {LoginCookie.objects.get(cookie_user=self.user).login_identifier})
        self.assertNotIn(None, identifiers)

    def test_a_cookie_cannot_be_refreshed_with_another_logins_session(self):
        # Or it would move to that login and outlive signing out its own.
        mac = self._login(remember_me=true)
        phone = self._login(IOS_APP, remember_me=true)
        mixed = {**phone, Fields.session_management_token: mac[Fields.session_management_token]}

        self.assertEqual(self._refresh(mixed).status_code, 400)

        # Nothing was rotated: each still refreshes with its own session.
        self.assertEqual(self._refresh(phone, IOS_APP).status_code, 200)
        self.assertEqual(self._refresh(mac).status_code, 200)

    # --- The session registration issues ---

    def _registration_session_exists(self, username):
        return Session.objects.filter(management_user__username=username).exists()

    def test_verifying_the_email_drops_the_registration_session(self):
        username = self._get_unique_username('fresh')
        with patch('user_system.views.secrets.token_urlsafe', return_value='v' * 43):
            self._register_user(username, 'fresh@email.com', 'Fresh_Password123-', verify_email=False)
        self.assertTrue(self._registration_session_exists(username))

        response = Client().post(reverse('verify_email'), data={Fields.verification_token: 'v' * 43},
                                 content_type='application/json')

        self.assertEqual(response.status_code, 200)
        self.assertFalse(self._registration_session_exists(username))

    def test_verifying_the_email_before_registration_finishes_leaves_no_session(self):
        def verify(*args, **kwargs):
            self.assertEqual(Client().post(
                reverse('verify_email'), data={Fields.verification_token: 'v' * 43},
                content_type='application/json').status_code, 200)

        username = self._get_unique_username('fresh')
        with patch('user_system.views.secrets.token_urlsafe', return_value='v' * 43), \
                patch('user_system.views.send_mail', side_effect=verify) as send_mail:
            self._register_user(username, 'fresh@email.com', 'Fresh_Password123-', verify_email=False)

        send_mail.assert_called_once()
        self.assertFalse(self._registration_session_exists(username))

    def test_linking_google_drops_only_an_unverified_accounts_sessions(self):
        token = self._login()[Fields.session_management_token]
        _link_google_identity(self.user, {'sub': '1', 'email': self.user.email})
        self.assertTrue(self._is_signed_in(token))

        username = self._get_unique_username('fresh')
        self._register_user(username, 'fresh@email.com', 'Fresh_Password123-', verify_email=False)
        fresh = get_user_model().objects.get(username=username)
        _link_google_identity(fresh, {'sub': '2', 'email': fresh.email})
        self.assertFalse(self._registration_session_exists(username))
