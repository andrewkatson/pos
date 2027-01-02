import hashlib
from datetime import timedelta
from unittest.mock import patch

import pyotp
from cryptography.hazmat.primitives.asymmetric import ec
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url

from pos_backend.passkey_origins import android_passkey_origins
from .software_authenticator import RP_ID, WEBSITE_ORIGIN, SoftwareAuthenticator, user_id_bytes
from .test_constants import true
from .test_parent_case import PositiveOnlySocialTestCase
from .. import passkeys
from ..constants import (
    ACCOUNT_BANNED, BAN_TYPE_OUTRIGHT, DEFAULT_PASSKEY_NAME, EMAIL_NOT_VERIFIED, Fields,
    GOOGLE_SIGN_IN_UNAVAILABLE, INVALID_PASSKEY, INVALID_SESSION_TOKEN, INVALID_TWO_FACTOR_CODE,
    MAX_PASSKEY_NAME_LENGTH, PASSKEY_LIMIT_REACHED, REAUTHENTICATION_REQUIRED, REMEMBER_ME_COOKIE_NAME,
)
from ..models import LoginCookie, Passkey, PasskeyChallenge, Session, UserBan
from ..views import _issue_recovery_codes

ANDROID_ORIGIN = 'android:apk-key-hash:CpPz7jKgfCIey1-cgIoRn9sWa27vw8b2R6vihje7gPI'
GOOGLE_TOKEN = 'aaaaaaaaaa.bbbbbbbbbb.cccccccccc'
PHONE_ID = '11111111-1111-4111-8111-111111111111'
OTHER_PHONE_ID = '22222222-2222-4222-8222-222222222222'


@override_settings(PASSKEY_RP_ID=RP_ID, PASSKEY_ORIGINS=[WEBSITE_ORIGIN, ANDROID_ORIGIN],
                   CORS_ALLOWED_ORIGINS=[WEBSITE_ORIGIN], RATELIMIT_ENABLE=False)
class PasskeyTestCase(PositiveOnlySocialTestCase):
    def setUp(self):
        super().setUp()
        super().register_user_and_setup_local_fields()
        self.user = get_user_model().objects.get(username=self.local_username)
        self.header = {'HTTP_AUTHORIZATION': f'Bearer {self.session_management_token}'}
        self.device = SoftwareAuthenticator()
        mail.outbox = []

    def _post(self, view, data=None, kwargs=None, **headers):
        return self.client.post(reverse(view, kwargs=kwargs), data=data or {},
                                content_type='application/json', **headers)

    def _ask_to_add(self, **data):
        return self._post('passkey_registration_options', {Fields.password: self.local_password, **data},
                          **self.header)

    def _options(self, **data):
        response = self._ask_to_add(**data)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()[Fields.public_key]

    def _register(self, credential, name='My phone', header=None):
        return self._post('register_passkey', {Fields.credential: credential, Fields.name: name},
                          **(header or self.header))

    def _add_passkey(self, device=None, **data):
        device = device or self.device
        response = self._register(device.create(self._options(**data)))
        self.assertEqual(response.status_code, 201, response.content)
        return Passkey.objects.get(pk=response.json()[Fields.passkey][Fields.passkey_id])

    def _login_options(self):
        response = self._post('passkey_login_options')
        self.assertEqual(response.status_code, 200)
        return response.json()[Fields.public_key]

    def _login(self, credential, **data):
        return self._post('login_user_passkey', {Fields.credential: credential, **data})

    def _assert_refused(self, response, error, status=400):
        self.assertEqual(response.status_code, status, response.content)
        self.assertEqual(response.json(), {'error': error})

    def _enable_totp(self):
        self.user.totp_secret = pyotp.random_base32()
        self.user.totp_enabled = True
        self.user.save()
        return pyotp.TOTP(self.user.totp_secret).now()


class AddPasskeyTests(PasskeyTestCase):
    def test_add_stores_the_passkey_and_emails_the_owner(self):
        options = self._options()
        self.assertEqual(options['rp'], {'id': RP_ID, 'name': 'Vibes'})
        self.assertEqual(user_id_bytes(options), self.user.id.bytes)
        self.assertEqual(options['authenticatorSelection']['userVerification'], 'required')
        self.assertEqual(options['authenticatorSelection']['residentKey'], 'required')

        response = self._register(self.device.create(options), name='  My phone ')

        self.assertEqual(response.status_code, 201, response.content)
        passkey = self.user.passkeys.get()
        self.assertEqual(passkey.name, 'My phone')
        self.assertEqual(passkey.transports, ['hybrid', 'internal'])
        self.assertEqual(response.json()[Fields.passkey][Fields.name], 'My phone')
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.user.email])
        self.assertIn('My phone', mail.outbox[0].body)

    def test_a_failed_email_does_not_undo_the_passkey(self):
        credential = self.device.create(self._options())
        with patch('user_system.views.send_mail', side_effect=OSError):
            self.assertEqual(self._register(credential).status_code, 201)
        self.assertEqual(self.user.passkeys.count(), 1)

    def test_the_session_alone_is_not_enough(self):
        for password in (None, 'WrongPassword1-', 12345678, ''):
            self._assert_refused(self._ask_to_add(password=password), REAUTHENTICATION_REQUIRED)
        self.assertFalse(PasskeyChallenge.objects.exists())

    def test_two_factor_accounts_must_also_give_a_code(self):
        code = self._enable_totp()
        self._assert_refused(self._ask_to_add(), INVALID_TWO_FACTOR_CODE)
        wrong = '000000' if code != '000000' else '111111'
        self._assert_refused(self._ask_to_add(totp_code=wrong), INVALID_TWO_FACTOR_CODE)
        self._add_passkey(totp_code=code)

    def test_a_recovery_code_works_once(self):
        self._enable_totp()
        code = _issue_recovery_codes(self.user)[0]
        # Not spent when the password is wrong.
        self._assert_refused(self._ask_to_add(password='WrongPassword1-', recovery_code=code),
                             REAUTHENTICATION_REQUIRED)
        self._options(recovery_code=code.upper())
        self._assert_refused(self._ask_to_add(recovery_code=code), INVALID_TWO_FACTOR_CODE)

    def test_malformed_codes_are_validation_errors(self):
        for data in ({'totp_code': 123456}, {'totp_code': 'abc'}, {'recovery_code': 'zz'},
                     {'totp_code': '123456', 'recovery_code': 'aaaaaaaaaa'}):
            response = self._ask_to_add(**data)
            self.assertEqual(response.status_code, 400)
            self.assertIn('Invalid fields', response.json()['error'])

    def test_turning_on_two_factor_cancels_a_passkey_being_added(self):
        """It was approved without the code that is needed from now on."""
        credential = self.device.create(self._options())
        secret = self._post('setup_totp', **self.header).json()[Fields.totp_secret]
        confirmed = self._post('confirm_totp', {
            Fields.password: self.local_password, Fields.totp_code: pyotp.TOTP(secret).now()}, **self.header)
        self.assertEqual(confirmed.status_code, 200, confirmed.content)
        self._assert_refused(self._register(credential), INVALID_PASSKEY)
        self.assertFalse(Passkey.objects.exists())

    def _make_google_only(self):
        self.user.set_unusable_password()
        self.user.google_sub = 'mine'
        self.user.save()

    def _nonce(self, header=None):
        response = self._post('passkey_google_nonce', **(header or self.header))
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response['Cache-Control'], 'no-store')
        return response.json()[Fields.nonce]

    def _ask_with_google(self, nonce, sub='mine', **data):
        claims = {'sub': sub, 'email': self.user.email, 'email_verified': True, 'nonce': nonce}
        with override_settings(GOOGLE_OAUTH_CLIENT_IDS=['web']), \
                patch('user_system.views.verify_google_id_token', return_value=claims):
            return self._ask_to_add(id_token=GOOGLE_TOKEN, **data)

    def test_google_only_account_proves_itself_with_google(self):
        self._make_google_only()
        self._assert_refused(self._ask_to_add(), GOOGLE_SIGN_IN_UNAVAILABLE, 503)
        self._assert_refused(self._ask_with_google(self._nonce(), sub='someone-else'), REAUTHENTICATION_REQUIRED)

        approved = self._ask_with_google(self._nonce())
        self.assertEqual(approved.status_code, 200, approved.content)
        self.assertEqual(self._register(self.device.create(approved.json()[Fields.public_key])).status_code, 201)

    def test_an_earlier_google_token_is_not_enough(self):
        """One from signing in is valid for an hour, and carries no nonce of ours."""
        self._make_google_only()
        for nonce in (None, '', 'made-up', 5, ['x'], 'nul\x00'):
            self._assert_refused(self._ask_with_google(nonce), REAUTHENTICATION_REQUIRED)

    def test_a_google_nonce_works_once(self):
        self._make_google_only()
        nonce = self._nonce()
        self.assertEqual(self._ask_with_google(nonce).status_code, 200)
        self._assert_refused(self._ask_with_google(nonce), REAUTHENTICATION_REQUIRED)

    def test_a_refused_request_still_uses_up_the_google_nonce(self):
        self._make_google_only()
        code = self._enable_totp()
        nonce = self._nonce()
        self._assert_refused(self._ask_with_google(nonce), INVALID_TWO_FACTOR_CODE)
        self._assert_refused(self._ask_with_google(nonce, totp_code=code), REAUTHENTICATION_REQUIRED)

    def test_a_google_nonce_expires(self):
        self._make_google_only()
        nonce = self._nonce()
        PasskeyChallenge.objects.update(expires=timezone.now() - timedelta(seconds=1))
        self._assert_refused(self._ask_with_google(nonce), REAUTHENTICATION_REQUIRED)

    def test_a_google_nonce_belongs_to_one_account(self):
        other = self.make_user_with_prefix()
        nonce = self._nonce({'HTTP_AUTHORIZATION': f"Bearer {other[Fields.session_management_token]}"})
        self._make_google_only()
        self._assert_refused(self._ask_with_google(nonce), REAUTHENTICATION_REQUIRED)

    def test_a_google_nonce_is_not_a_go_ahead(self):
        """Anyone with a session can ask for one, so it must prove nothing alone,
        and a go-ahead must not pass for one either."""
        nonce = self._nonce()
        options = self._options()
        for challenge in (nonce, bytes_to_base64url(nonce.encode())):
            self._assert_refused(
                self._register(self.device.create({**options, 'challenge': challenge})), INVALID_PASSKEY)
        self._make_google_only()
        challenge = base64url_to_bytes(options['challenge']).decode('latin-1')
        for value in (options['challenge'], challenge):
            self._assert_refused(self._ask_with_google(value), REAUTHENTICATION_REQUIRED)
        self.assertFalse(Passkey.objects.exists())

    def test_a_challenge_works_once(self):
        options = self._options()
        self.assertEqual(self._register(self.device.create(options)).status_code, 201)
        self._assert_refused(self._register(SoftwareAuthenticator().create(options)), INVALID_PASSKEY)

    def test_a_failed_attempt_uses_up_the_challenge(self):
        options = self._options()
        self._assert_refused(self._register(self.device.create(options, verified=False)), INVALID_PASSKEY)
        self._assert_refused(self._register(self.device.create(options)), INVALID_PASSKEY)

    def test_expired_challenge_is_refused_and_later_swept(self):
        options = self._options()
        PasskeyChallenge.objects.update(expires=timezone.now() - timedelta(seconds=1))
        self._assert_refused(self._register(self.device.create(options)), INVALID_PASSKEY)
        self._login_options()
        self.assertEqual(PasskeyChallenge.objects.count(), 1)

    def test_challenges_are_bound_to_their_account_and_purpose(self):
        other = self._register_user('another_member_name', 'other@example.com', 'OtherPassword1-')
        other_header = {'HTTP_AUTHORIZATION': f'Bearer {other[Fields.session_management_token]}'}
        self._assert_refused(self._register(self.device.create(self._options()), header=other_header),
                             INVALID_PASSKEY)
        # A sign-in challenge needs no re-authentication, so it must not add a passkey.
        options = self._options()
        options['challenge'] = self._login_options()['challenge']
        self._assert_refused(self._register(self.device.create(options)), INVALID_PASSKEY)
        self.assertFalse(Passkey.objects.exists())

    def test_other_sites_are_refused(self):
        self._assert_refused(
            self._register(self.device.create(self._options(), origin='https://smiling.social.evil.example')),
            INVALID_PASSKEY)
        self._assert_refused(
            self._register(SoftwareAuthenticator(rp_id='evil.example').create(self._options())), INVALID_PASSKEY)

    def test_android_app_origin_is_accepted(self):
        device = SoftwareAuthenticator(origin=ANDROID_ORIGIN)
        self._add_passkey(device)
        self.assertEqual(self._login(device.sign_in(self._login_options())).status_code, 200)

    def test_same_passkey_cannot_be_added_twice(self):
        self._add_passkey()
        options = self._options()
        self.assertEqual([c['id'] for c in options['excludeCredentials']], [Passkey.objects.get().credential_id])
        self._assert_refused(self._register(self.device.create(options)), INVALID_PASSKEY)
        self.assertEqual(Passkey.objects.count(), 1)

    def test_limit(self):
        with patch('user_system.views.MAX_PASSKEYS_PER_USER', 1):
            first, second = self._options(), self._options()
            self.assertEqual(self._register(self.device.create(first)).status_code, 201)
            self._assert_refused(self._register(SoftwareAuthenticator().create(second)), PASSKEY_LIMIT_REACHED)
            self._assert_refused(self._ask_to_add(), PASSKEY_LIMIT_REACHED)

    def test_garbage_is_refused_without_a_server_error(self):
        good = self.device.create(self._options())
        for credential in ({}, {'response': None}, {'response': {'clientDataJSON': 5}},
                           {'response': {'clientDataJSON': 'bm90anNvbg'}},
                           {**good, 'response': {**good['response'], 'attestationObject': 'AAAA'}}):
            self._assert_refused(self._register(credential), INVALID_PASSKEY)
        for credential in (None, 'text', [1]):
            self.assertIn('CREDENTIAL', self._register(credential).json()['error'])

    def test_names(self):
        for name in ('x' * (MAX_PASSKEY_NAME_LENGTH + 1), 5, 'a\x00b'):
            self.assertIn('NAME', self._register(self.device.create(self._options()), name=name).json()['error'])
        response = self._register(self.device.create(self._options()), name='   ')
        self.assertEqual(response.json()[Fields.passkey][Fields.name], DEFAULT_PASSKEY_NAME)

    def test_a_session_revoked_meanwhile_cannot_finish(self):
        credential = self.device.create(self._options())
        verify = passkeys.verify_registration

        def verify_then_revoke(*args):
            result = verify(*args)
            Session.objects.all().delete()
            return result

        with patch('user_system.views.passkeys.verify_registration', verify_then_revoke):
            self._assert_refused(self._register(credential), 'Invalid session', 401)
        self.assertFalse(Passkey.objects.exists())


class ManagePasskeysTests(PasskeyTestCase):
    def _list(self):
        response = self.client.get(reverse('get_passkeys'), **self.header)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_list(self):
        self.assertEqual(self._list(), {'passkeys': [], 'has_password': True, 'totp_enabled': False})
        passkey = self._add_passkey()
        listed = self._list()['passkeys']
        self.assertEqual(len(listed), 1)
        self.assertEqual(set(listed[0]), {'passkey_id', 'name', 'creation_time', 'last_used_time'})
        self.assertEqual(listed[0]['passkey_id'], str(passkey.pk))
        self.assertIsNone(listed[0]['last_used_time'])
        self._login(self.device.sign_in(self._login_options()))
        self.assertIsNotNone(self._list()['passkeys'][0]['last_used_time'])

    def test_remove_stops_it_signing_in(self):
        passkey = self._add_passkey()
        remove = lambda: self._post('delete_passkey', kwargs={'passkey_id': passkey.pk}, **self.header)
        self.assertEqual(remove().status_code, 200)
        self._assert_refused(self._login(self.device.sign_in(self._login_options())), INVALID_PASSKEY)
        self.assertEqual(remove().status_code, 404)

    def test_cannot_remove_someone_elses(self):
        passkey = self._add_passkey()
        other = self._register_user('another_member_name', 'other@example.com', 'OtherPassword1-')
        response = self._post('delete_passkey', kwargs={'passkey_id': passkey.pk},
                              HTTP_AUTHORIZATION=f'Bearer {other[Fields.session_management_token]}')
        self.assertEqual(response.status_code, 404)
        self.assertTrue(Passkey.objects.filter(pk=passkey.pk).exists())

    def test_every_endpoint_needs_a_session(self):
        self.assertEqual(self.client.get(reverse('get_passkeys')).status_code, 401)
        for view, kwargs in (('passkey_registration_options', None), ('register_passkey', None),
                             ('delete_passkey', {'passkey_id': self.user.pk})):
            self.assertEqual(self._post(view, kwargs=kwargs).status_code, 401)

    def test_password_reset_removes_passkeys_and_unfinished_ones(self):
        self._add_passkey()
        pending = SoftwareAuthenticator().create(self._options())
        raw = 'a' * 64
        get_user_model().objects.filter(pk=self.user.pk).update(
            reset_token=hashlib.sha256(raw.encode()).hexdigest(),
            reset_token_expires=timezone.now() + timedelta(hours=1))
        response = self._post('reset_password', {
            'username': self.user.username, 'email': self.user.email, 'password': 'NewPassword1-',
            'reset_token': raw})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(Passkey.objects.exists())
        self.assertFalse(PasskeyChallenge.objects.filter(user=self.user).exists())
        self._assert_refused(self._login(self.device.sign_in(self._login_options())), INVALID_PASSKEY)
        self.assertEqual(self._register(pending).status_code, 401)

    def test_password_change_keeps_passkeys_but_drops_unfinished_ones(self):
        self._add_passkey()
        pending = SoftwareAuthenticator().create(self._options())
        response = self._post('change_password', {
            Fields.password: self.local_password, Fields.new_password: 'NewPassword1-'}, **self.header)
        self.assertEqual(response.status_code, 200, response.content)
        self._assert_refused(self._register(pending), INVALID_PASSKEY)
        self.assertEqual(self._login(self.device.sign_in(self._login_options())).status_code, 200)


class PasskeyLoginTests(PasskeyTestCase):
    def setUp(self):
        super().setUp()
        self.passkey = self._add_passkey()

    def _sign_in(self, **kwargs):
        return self.device.sign_in(self._login_options(), **kwargs)

    def test_login_gives_an_ordinary_session(self):
        options = self._login_options()
        self.assertEqual(options['rpId'], RP_ID)
        self.assertEqual(options['userVerification'], 'required')
        self.assertFalse(options.get('allowCredentials'))

        response = self._login(self.device.sign_in(options))

        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(body[Fields.username], self.user.username)
        self.assertNotIn(Fields.login_cookie_token, body)
        self.assertEqual(response['Cache-Control'], 'no-store')
        self.assertTrue(Session.objects.filter(
            management_user=self.user, management_token=body[Fields.session_management_token]).exists())

    def test_login_is_a_device_that_can_be_signed_out(self):
        body = self._login(self._sign_in(), remember_me=true).json()
        new_header = {'HTTP_AUTHORIZATION': f'Bearer {body[Fields.session_management_token]}'}

        devices = self.client.get(reverse('get_signed_in_devices'), **self.header).json()[Fields.devices]
        login = Session.objects.get(management_token=body[Fields.session_management_token]).login_identifier
        self.assertIn(str(login), [device[Fields.device_identifier] for device in devices])
        response = self._post('sign_out_device', kwargs={'device_identifier': login}, **self.header)

        self.assertEqual(response.status_code, 200, response.content)
        self._assert_refused(self.client.get(reverse('get_passkeys'), **new_header), INVALID_SESSION_TOKEN, 401)
        self.assertFalse(LoginCookie.objects.filter(cookie_user=self.user).exists())
        # Like the password, the passkey stays until it is removed itself.
        self.assertTrue(self.user.passkeys.exists())

    def test_two_factor_code_is_not_asked_for(self):
        self._enable_totp()
        self.assertIn(Fields.session_management_token, self._login(self._sign_in()).json())

    def test_remember_me(self):
        body = self._login(self._sign_in(), remember_me=true).json()
        self.assertEqual(body[Fields.login_cookie_token], LoginCookie.objects.get(cookie_user=self.user).token)

    def test_remember_me_cookie_for_the_website_only(self):
        data = {Fields.credential: self._sign_in(), 'remember_me': true, Fields.remember_me_cookie: True}
        refused = self.client.post(reverse('login_user_passkey'), data, content_type='application/json',
                                   secure=True, HTTP_ORIGIN='https://evil.example')
        self.assertEqual(refused.status_code, 403)
        response = self.client.post(reverse('login_user_passkey'), data, content_type='application/json',
                                    secure=True, HTTP_ORIGIN=WEBSITE_ORIGIN)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn(REMEMBER_ME_COOKIE_NAME, response.cookies)
        self.assertNotIn(Fields.login_cookie_token, response.json())

    def test_a_phone_is_known_by_its_install_id(self):
        mail.outbox = []
        for device_id, emails in ((PHONE_ID, 1), (PHONE_ID, 1), (OTHER_PHONE_ID, 2)):
            response = self._post('login_user_passkey', {
                Fields.credential: self.device.sign_in(self._login_options()), Fields.device_id: device_id,
            }, HTTP_USER_AGENT='Vibes/1.0 (Android 16; Pixel 9)', HTTP_X_FORWARDED_FOR='203.0.113.9')
            self.assertEqual(response.status_code, 200, response.content)
            self.assertEqual(len(mail.outbox), emails)

    def test_new_device_is_emailed(self):
        mail.outbox = []
        self.client.post(reverse('login_user_passkey'), {Fields.credential: self._sign_in()},
                         content_type='application/json', HTTP_USER_AGENT='A new browser',
                         HTTP_X_FORWARDED_FOR='203.0.113.9')
        self.assertEqual([m.subject for m in mail.outbox], ['New login to your account'])

    def test_bad_responses_are_refused(self):
        sessions = Session.objects.count()
        for credential in (
                self._sign_in(verified=False),
                self._sign_in(origin='https://evil.example'),
                self._sign_in(key=ec.generate_private_key(ec.SECP256R1())),
                self._sign_in(user_handle='AAAAAAAAAAAAAAAAAAAAAA'),
                SoftwareAuthenticator().sign_in(self._login_options(), user_handle='AAAA'),
                {'id': self.passkey.credential_id},
        ):
            self._assert_refused(self._login(credential), INVALID_PASSKEY)
        for credential in (None, {}, {'id': 5}, {'id': 'a\x00'}):
            self.assertIn('CREDENTIAL', self._login(credential).json()['error'])
        self.assertEqual(Session.objects.count(), sessions)

    def test_a_response_cannot_be_replayed(self):
        credential = self._sign_in()
        self.assertEqual(self._login(credential).status_code, 200)
        self._assert_refused(self._login(credential), INVALID_PASSKEY)

    def test_a_registration_challenge_cannot_sign_in(self):
        self._assert_refused(
            self._login(self.device.sign_in({'challenge': self._options()['challenge']})), INVALID_PASSKEY)

    def test_a_cloned_hardware_key_is_noticed(self):
        self.device.sign_count = 5
        self.assertEqual(self._login(self._sign_in()).status_code, 200)
        self.passkey.refresh_from_db()
        self.assertEqual(self.passkey.sign_count, 5)
        self._assert_refused(self._login(self._sign_in()), INVALID_PASSKEY)
        self.device.sign_count = 6
        self.assertEqual(self._login(self._sign_in()).status_code, 200)

    def test_banned_and_unverified_accounts_are_refused(self):
        get_user_model().objects.filter(pk=self.user.pk).update(email_verified=False)
        self._assert_refused(self._login(self._sign_in()), EMAIL_NOT_VERIFIED, 403)
        UserBan.objects.create(user=self.user, ban_type=BAN_TYPE_OUTRIGHT, reason='test')
        self._assert_refused(self._login(self._sign_in()), ACCOUNT_BANNED, 403)


class AndroidPasskeyOriginsTests(SimpleTestCase):
    FINGERPRINT = ('0A:93:F3:EE:32:A0:7C:22:1E:CB:5F:9C:80:8A:11:9F:'
                   'DB:16:6B:6E:EF:C3:C6:F6:47:AB:E2:86:37:BB:80:F2')

    def test_fingerprints_become_origins(self):
        self.assertEqual(android_passkey_origins(''), [])
        self.assertEqual(android_passkey_origins(f' {self.FINGERPRINT} ,'), [ANDROID_ORIGIN])
        self.assertEqual(len(android_passkey_origins(f'{self.FINGERPRINT},{"00" * 32}')), 2)

    def test_a_typo_is_an_error(self):
        for bad in ('nonsense', '0A:93'):
            with self.assertRaises(ValueError):
                android_passkey_origins(bad)
