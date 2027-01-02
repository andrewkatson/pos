import json
from unittest.mock import patch

import pyotp
from django.contrib.auth import SESSION_KEY, get_user_model
from django.test import override_settings
from django.urls import reverse

from .test_constants import false, true
from .test_parent_case import PositiveOnlySocialTestCase
from ..constants import Fields, REMEMBER_ME_COOKIE_NAME
from ..models import LoginCookie, Session
from ..utils import generate_login_cookie_token

WEBSITE = 'https://smiling.social'
CREDENTIAL_FIELDS = (Fields.series_identifier, Fields.login_cookie_token)


@override_settings(CORS_ALLOWED_ORIGINS=[WEBSITE])
class RememberMeCookieTests(PositiveOnlySocialTestCase):
    """The website's HttpOnly remember-me cookie (issue #268). The JSON flow
    the native apps use is covered by test_login_remember_me_view."""

    def setUp(self):
        super().setUp()
        super().register_user_and_setup_local_fields()
        self.user = get_user_model().objects.get(username=self.local_username)

    def _post(self, view, data=None, origin=WEBSITE, **headers):
        if origin is not None:
            headers['HTTP_ORIGIN'] = origin
        return self.client.post(reverse(view), data=data, content_type='application/json', secure=True, **headers)

    def _login(self, remember_me=true, username=None, password=None, **kwargs):
        return self._post('login_user', {
            'username_or_email': username or self.local_username,
            'password': password or self.local_password,
            'remember_me': remember_me,
            Fields.remember_me_cookie: True,
        }, **kwargs)

    def _refresh(self, session_token, **kwargs):
        return self._post('login_user_with_remember_me', {
            Fields.session_management_token: session_token,
            Fields.remember_me_cookie: True,
        }, **kwargs)

    def _logout(self, session_token):
        return self._post('logout_user', HTTP_AUTHORIZATION=f'Bearer {session_token}')

    def _assert_no_credentials_in_body(self, response):
        for field in CREDENTIAL_FIELDS:
            self.assertNotIn(field, response.json())

    def _assert_cookie_matches_database(self, response):
        saved = LoginCookie.objects.get(cookie_user=self.user)
        self.assertEqual(response.cookies[REMEMBER_ME_COOKIE_NAME].value, f'{saved.series_identifier}.{saved.token}')

    def _assert_cookie_cleared(self, response):
        cookie = response.cookies[REMEMBER_ME_COOKIE_NAME]
        self.assertEqual(cookie.value, '')
        self.assertEqual(cookie['max-age'], 0)
        self.assertTrue(cookie['secure'])
        self.assertEqual(cookie['path'], '/')

    # --- Signing in ---

    def test_login_sets_a_hardened_cookie_and_keeps_credentials_out_of_the_body(self):
        response = self._login()

        self.assertEqual(response.status_code, 200)
        self._assert_no_credentials_in_body(response)
        self._assert_cookie_matches_database(response)
        cookie = response.cookies[REMEMBER_ME_COOKIE_NAME]
        self.assertTrue(cookie['httponly'])
        self.assertTrue(cookie['secure'])
        self.assertEqual(cookie['samesite'], 'Strict')
        self.assertEqual(cookie['path'], '/')
        self.assertEqual(cookie['domain'], '')
        self.assertGreater(cookie['max-age'], 0)

    def test_login_without_remember_me_sets_no_cookie(self):
        response = self._login(remember_me=false)

        self.assertEqual(response.status_code, 200)
        self.assertNotIn(REMEMBER_ME_COOKIE_NAME, response.cookies)
        self.assertFalse(LoginCookie.objects.filter(cookie_user=self.user).exists())

    def test_a_new_login_revokes_what_the_browser_remembered_before(self):
        self._login()
        response = self._login()
        self._assert_cookie_matches_database(response)  # exactly one row left

        response = self._login(remember_me=false)
        self._assert_cookie_cleared(response)
        self.assertFalse(LoginCookie.objects.filter(cookie_user=self.user).exists())

    def test_two_factor_login_sets_the_cookie(self):
        secret = pyotp.random_base32()
        self.user.totp_secret = secret
        self.user.totp_enabled = True
        self.user.save()
        challenge = self._login().json()[Fields.challenge_token]

        response = self._post('login_user_2fa', {
            Fields.challenge_token: challenge,
            Fields.totp_code: pyotp.TOTP(secret).now(),
            Fields.remember_me_cookie: True,
        })

        self.assertEqual(response.status_code, 200)
        self._assert_no_credentials_in_body(response)
        self._assert_cookie_matches_database(response)

    @override_settings(GOOGLE_OAUTH_CLIENT_IDS=['web'])
    def test_google_login_sets_the_cookie(self):
        claims = {'sub': 'sub-268', 'email': self.local_email, 'email_verified': True}
        with patch('user_system.views.verify_google_id_token', return_value=claims):
            response = self._post('login_user_google', {
                Fields.id_token: 'aaaaaaaaaa.bbbbbbbbbb.cccccccccc',
                'remember_me': true,
                Fields.remember_me_cookie: True,
            })

        self.assertEqual(response.status_code, 200, response.content)
        self._assert_no_credentials_in_body(response)
        self._assert_cookie_matches_database(response)

    def test_website_login_and_logout_leave_an_admin_session_alone(self):
        admin = get_user_model().objects.create_superuser('admin_user_268', 'a268@example.com', 'Password123-')
        self.client.force_login(admin)

        token = self._login().json()[Fields.session_management_token]
        self.assertEqual(self.client.session[SESSION_KEY], str(admin.pk))
        self.user.refresh_from_db()
        self.assertIsNotNone(self.user.last_login)

        self.assertEqual(self._logout(token).status_code, 200)
        self.assertEqual(self.client.session[SESSION_KEY], str(admin.pk))

    # --- Rotating ---

    def test_refresh_reads_and_rotates_the_cookie(self):
        login = self._login()
        old_cookie = login.cookies[REMEMBER_ME_COOKIE_NAME].value

        response = self._refresh(login.json()[Fields.session_management_token])

        self.assertEqual(response.status_code, 200)
        self._assert_no_credentials_in_body(response)
        self._assert_cookie_matches_database(response)
        self.assertNotEqual(response.cookies[REMEMBER_ME_COOKIE_NAME].value, old_cookie)

    def test_refresh_moves_credentials_sent_in_the_body_into_the_cookie(self):
        saved = LoginCookie.objects.create(cookie_user=self.user, token='a' * 32)

        response = self._post('login_user_with_remember_me', {
            Fields.session_management_token: self.session_management_token,
            Fields.series_identifier: str(saved.series_identifier),
            Fields.login_cookie_token: saved.token,
            Fields.remember_me_cookie: True,
        })

        self.assertEqual(response.status_code, 200)
        self._assert_no_credentials_in_body(response)
        self._assert_cookie_matches_database(response)

    def test_the_cookie_is_ignored_unless_asked_for(self):
        """Otherwise a script on the page could have the backend read the
        HttpOnly cookie and hand the rotated token back in the body."""
        token = self._login().json()[Fields.session_management_token]

        response = self._post('login_user_with_remember_me', {Fields.session_management_token: token})

        self.assertEqual(response.status_code, 400)

    def test_missing_or_malformed_cookie_is_rejected(self):
        self.assertEqual(self._refresh(self.session_management_token).status_code, 400)
        for value in ('junk', '.', 'not-a-uuid.' + 'a' * 32, f'{LoginCookie().series_identifier}.?'):
            self.client.cookies[REMEMBER_ME_COOKIE_NAME] = value
            self.assertEqual(self._refresh(self.session_management_token).status_code, 400, value)

    def test_refresh_does_not_bring_back_a_login_revoked_or_rotated_meanwhile(self):
        """The hook runs between the token check and the rotation."""
        for change in (lambda rows: rows.delete(), lambda rows: rows.update(token='b' * 32)):
            token = self._login().json()[Fields.session_management_token]
            rows = LoginCookie.objects.filter(cookie_user=self.user)
            sessions = Session.objects.filter(management_user=self.user).count()

            def change_then_generate():
                change(rows.all())
                return generate_login_cookie_token()

            with patch('user_system.views.generate_login_cookie_token', side_effect=change_then_generate):
                response = self._refresh(token)

            self.assertEqual(response.status_code, 400)
            self.assertNotIn(REMEMBER_ME_COOKIE_NAME, response.cookies)
            self.assertIn(list(rows.values_list('token', flat=True)), ([], ['b' * 32]))
            self.assertEqual(Session.objects.filter(management_user=self.user).count(), sessions)

    def test_login_revokes_the_old_login_even_if_its_token_was_just_rotated(self):
        self._login()
        LoginCookie.objects.filter(cookie_user=self.user).update(token='c' * 32)

        self._assert_cookie_matches_database(self._login())  # exactly one row left

    # --- CSRF ---

    def test_untrusted_origins_are_rejected(self):
        token = self._login().json()[Fields.session_management_token]
        before = LoginCookie.objects.get(cookie_user=self.user).token

        for origin in ('https://evil.example', 'https://smiling.social.evil.example', 'http://smiling.social',
                       'null', None):
            with self.subTest(origin=origin):
                for response in (self._login(origin=origin), self._refresh(token, origin=origin)):
                    self.assertEqual(response.status_code, 403)
                    self.assertNotIn(REMEMBER_ME_COOKIE_NAME, response.cookies)
        self.assertEqual(LoginCookie.objects.get(cookie_user=self.user).token, before)

    def test_a_cross_site_form_post_is_rejected(self):
        """text/plain needs no CORS preflight, so the view itself must refuse."""
        token = self._login().json()[Fields.session_management_token]
        response = self.client.post(
            reverse('login_user_with_remember_me'),
            data=json.dumps({Fields.session_management_token: token, Fields.remember_me_cookie: True}),
            content_type='text/plain', secure=True, HTTP_ORIGIN='https://evil.example',
        )
        self.assertEqual(response.status_code, 403)

    # --- Logging out ---

    def test_logout_revokes_and_clears_the_cookie(self):
        token = self._login().json()[Fields.session_management_token]

        response = self._logout(token)

        self.assertEqual(response.status_code, 200)
        self._assert_cookie_cleared(response)
        self.assertFalse(LoginCookie.objects.filter(cookie_user=self.user).exists())

    def test_logout_clears_a_cookie_that_is_no_longer_any_use(self):
        token = self._login().json()[Fields.session_management_token]
        LoginCookie.objects.all().delete()

        self._assert_cookie_cleared(self._logout(token))

    def test_logout_leaves_another_accounts_cookie_alone(self):
        self._login()
        other = self.make_user_with_prefix('second')

        response = self._logout(other[Fields.session_management_token])

        self.assertEqual(response.status_code, 200)
        self.assertNotIn(REMEMBER_ME_COOKIE_NAME, response.cookies)
        self.assertTrue(LoginCookie.objects.filter(cookie_user=self.user).exists())

    def test_logout_leaves_the_cookie_of_a_newer_login_alone(self):
        """One tab logs out after another has signed in again (issue #699)."""
        older = self._login().json()[Fields.session_management_token]
        newer = self._login().json()[Fields.session_management_token]

        response = self._logout(older)

        self.assertEqual(response.status_code, 200)
        self.assertNotIn(REMEMBER_ME_COOKIE_NAME, response.cookies)
        self.assertEqual(self._refresh(newer).status_code, 200)
