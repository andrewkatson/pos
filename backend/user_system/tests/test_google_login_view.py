"""Tests for Google sign-in (issue #10).

`verify_google_id_token` is patched throughout: it is the only part of the flow
that talks to Google, and it has its own tests in test_google_auth.py. Patching
it here keeps every test about what the *endpoint* does with a set of claims.
"""

from unittest.mock import patch

from django.core import mail
from django.contrib.auth import get_user_model
from django.db import IntegrityError
from django.test import override_settings
from django.urls import reverse

from .test_constants import false, true
from .test_parent_case import PositiveOnlySocialTestCase
from .. import views
from ..constants import (
    ACCOUNT_BANNED, BAN_TYPE_OUTRIGHT, Fields, GOOGLE_EMAIL_AMBIGUOUS,
    GOOGLE_EMAIL_UNVERIFIED, GOOGLE_SIGN_IN_UNAVAILABLE, INVALID_GOOGLE_TOKEN,
    POLICY_ACCEPTANCE_REQUIRED, POLICY_VERSION, Patterns,
)
from ..google_auth import GoogleTokenError
from ..input_validator import is_valid_pattern
from ..models import UserBan

# A syntactically valid JWS compact serialization. The endpoint shape-checks the
# token before calling Google, so it has to look like a JWT even though the
# verification that would read it is patched out.
FAKE_ID_TOKEN = 'aaaaheader.bbbbpayloadbbbb.ccccsignature'

VERIFY_PATH = 'user_system.views.verify_google_id_token'
CLASSIFIER_PATH = 'user_system.views.text_classifier_class.is_text_positive'


def claims(sub='google-sub-1', email='hopefulperson@example.com', email_verified=True):
    return {'sub': sub, 'email': email, 'email_verified': email_verified}


@override_settings(GOOGLE_OAUTH_CLIENT_IDS=['test-client-id.apps.googleusercontent.com'])
class GoogleLoginTests(PositiveOnlySocialTestCase):

    def setUp(self):
        super().setUp()
        self.url = reverse('login_user_google')

    def _sign_in(self, token_claims=None, remember_me=false, accepted_policies=true,
                 policy_version=POLICY_VERSION, expect_status=200):
        """POST to login/google/ with `verify_google_id_token` stubbed to `token_claims`.

        Sends `accepted_policies` (and the version a client would have shown)
        by default, since most tests are about what happens once an account may
        be created; pass None to leave either out.
        """
        data = {'id_token': FAKE_ID_TOKEN, 'remember_me': remember_me}
        if accepted_policies is not None:
            data['accepted_policies'] = accepted_policies
        if policy_version is not None:
            data['policy_version'] = policy_version
        with patch(VERIFY_PATH, return_value=token_claims or claims()), \
                patch(CLASSIFIER_PATH) as classify:
            classify.return_value = True
            response = self.client.post(self.url, data=data, content_type='application/json')
        self.assertEqual(response.status_code, expect_status, response.content)
        return response

    # =========================================================================
    # Creating an account
    # =========================================================================

    def test_first_sign_in_records_the_install_id_without_a_login_alert(self):
        device_id = '3f2b8c1e-5d4a-4e6f-9a7b-1c2d3e4f5a6b'
        mail.outbox.clear()
        with patch(VERIFY_PATH, return_value=claims()), patch(CLASSIFIER_PATH, return_value=True):
            response = self.client.post(self.url, data={
                'id_token': FAKE_ID_TOKEN, 'remember_me': false, 'accepted_policies': true,
                'policy_version': POLICY_VERSION, 'device_id': device_id,
            }, content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        user = get_user_model().objects.get(id=response.json()[Fields.user_id])
        self.assertEqual([device.device_id for device in user.known_devices.all()], [device_id])
        self.assertNotIn('New login to your account', [message.subject for message in mail.outbox])

    def test_first_sign_in_creates_an_account_and_a_session(self):
        response = self._sign_in()
        body = response.json()

        self.assertTrue(is_valid_pattern(body[Fields.session_management_token], Patterns.hex_token))
        self.assertTrue(body[Fields.created_account])
        self.assertIsNotNone(body[Fields.membership_number])

        user = get_user_model().objects.get(id=body[Fields.user_id])
        self.assertEqual(user.google_sub, 'google-sub-1')
        self.assertEqual(user.email, 'hopefulperson@example.com')
        # Google has already proven the address, so no verification email is
        # owed and the account is usable immediately.
        self.assertTrue(user.email_verified)
        self.assertIsNone(user.email_verification_token)

    def test_created_account_has_no_usable_password(self):
        """There is no password behind a Google account, so none can be guessed."""
        body = self._sign_in().json()
        user = get_user_model().objects.get(id=body[Fields.user_id])
        self.assertFalse(user.has_usable_password())

        # And the password login path agrees: it must not let anyone in.
        response = self.client.post(
            reverse('login_user'),
            data={'username_or_email': user.username, 'password': 'AnyPassword123', 'remember_me': false},
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 400)

    def test_created_account_matches_a_registration_with_no_date_of_birth(self):
        """No ID token carries a birthday, so the account is age-unverified."""
        body = self._sign_in().json()
        user = get_user_model().objects.get(id=body[Fields.user_id])
        self.assertFalse(user.identity_is_verified)
        self.assertFalse(user.is_adult)

    def test_username_is_generated_from_the_email_local_part(self):
        body = self._sign_in(claims(email='hopefulperson@example.com')).json()
        self.assertEqual(body[Fields.username], 'hopefulperson')

    def test_non_word_characters_are_stripped_from_the_generated_username(self):
        body = self._sign_in(claims(email='hopeful.person-42@example.com')).json()
        self.assertEqual(body[Fields.username], 'hopefulperson42')

    def test_short_local_part_is_padded_to_a_valid_username(self):
        """Usernames must be at least 10 word characters, so a short one grows."""
        body = self._sign_in(claims(email='amy@example.com')).json()
        username = body[Fields.username]
        self.assertTrue(username.startswith('amy'))
        self.assertTrue(is_valid_pattern(username, Patterns.username))

    def test_taken_username_gets_a_suffix_instead_of_failing(self):
        taken = 'hopefulperson'
        self._register_user(taken, 'someoneelse@example.com', f'Password_{self.prefix}123-')

        body = self._sign_in(claims(email='hopefulperson@example.com')).json()
        self.assertNotEqual(body[Fields.username], taken)
        self.assertTrue(body[Fields.username].startswith(taken))

    def test_a_concurrent_first_sign_in_is_adopted_rather_than_looped_over(self):
        """Two unique columns can trip the insert, and only one is retryable.

        If a concurrent first-ever sign-in for the same Google account wins the
        race, the constraint that fails is google_sub, not username — so drawing
        new digits could never succeed, and looping would burn every attempt and
        end in a 500. The row the winner created has to be adopted instead.

        Exercised against the helper rather than the endpoint: the winner's row
        has to be committed *outside* the atomic block the insert runs in, or the
        savepoint rollback would take it away again and the test would be
        checking its own artifact.
        """
        user_model = get_user_model()
        winner = user_model.objects.create(
            username='racewinner01', email='winner@example.com', google_sub='google-sub-1',
        )

        with patch.object(
            user_model.objects, 'create_user',
            side_effect=IntegrityError('duplicate key value violates unique constraint "google_sub"'),
        ), patch(CLASSIFIER_PATH, return_value=True):
            adopted, created = views._create_user_for_google(None, claims(), '127.0.0.1', POLICY_VERSION)

        self.assertEqual(adopted, winner)
        # The winner created it, not this request — so the caller must not greet
        # the same person as a new member a second time.
        self.assertFalse(created)
        self.assertEqual(user_model.objects.filter(google_sub='google-sub-1').count(), 1)

    def test_a_username_collision_alone_keeps_retrying(self):
        """The other unique column is still worth drawing new digits for."""
        user_model = get_user_model()
        real_create = user_model.objects.create_user
        attempts = []

        def create_once_taken(**kwargs):
            attempts.append(kwargs['username'])
            if len(attempts) == 1:
                raise IntegrityError('duplicate key value violates unique constraint "username"')
            return real_create(**kwargs)

        with patch.object(user_model.objects, 'create_user', side_effect=create_once_taken), \
                patch(CLASSIFIER_PATH, return_value=True):
            created_user, created = views._create_user_for_google(None, claims(), '127.0.0.1', POLICY_VERSION)

        self.assertTrue(created)
        self.assertEqual(len(attempts), 2)
        self.assertNotEqual(attempts[0], attempts[1])
        self.assertEqual(created_user.google_sub, 'google-sub-1')

    def test_non_positive_local_part_falls_back_to_a_neutral_username(self):
        """A name the user never chose must not be what stops them signing up."""
        with patch(VERIFY_PATH, return_value=claims(email='negativeperson@example.com')), \
                patch(CLASSIFIER_PATH, return_value=False):
            response = self.client.post(
                self.url,
                data={'id_token': FAKE_ID_TOKEN, 'remember_me': false, 'accepted_policies': true},
                content_type='application/json',
            )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()[Fields.username].startswith('friend'))

    def test_classifier_failure_does_not_block_the_sign_in(self):
        with patch(VERIFY_PATH, return_value=claims()), \
                patch(CLASSIFIER_PATH, side_effect=RuntimeError('classifier is down')):
            response = self.client.post(
                self.url,
                data={'id_token': FAKE_ID_TOKEN, 'remember_me': false, 'accepted_policies': true},
                content_type='application/json',
            )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()[Fields.username].startswith('friend'))

    # =========================================================================
    # Consent to the privacy policy and terms
    # =========================================================================

    def test_creating_an_account_without_accepting_the_policies_is_refused(self):
        """The login screens' Google buttons reach here with no consent step,
        so the server — not each client — is what stops a silent sign-up."""
        response = self._sign_in(accepted_policies=None, expect_status=403)

        self.assertEqual(response.json()['error'], POLICY_ACCEPTANCE_REQUIRED)
        self.assertNotIn(Fields.session_management_token, response.json())
        # Nothing is written before consent: no account, no reserved number.
        self.assertFalse(get_user_model().objects.filter(google_sub='google-sub-1').exists())
        self.assertFalse(get_user_model().objects.filter(email='hopefulperson@example.com').exists())

    def test_an_explicit_false_is_refused_like_an_omitted_flag(self):
        response = self._sign_in(accepted_policies=false, expect_status=403)
        self.assertEqual(response.json()['error'], POLICY_ACCEPTANCE_REQUIRED)
        self.assertFalse(get_user_model().objects.filter(google_sub='google-sub-1').exists())

    def test_a_null_flag_is_refused_like_an_omitted_one(self):
        with patch(VERIFY_PATH, return_value=claims()):
            response = self.client.post(
                self.url,
                data={'id_token': FAKE_ID_TOKEN, 'accepted_policies': None},
                content_type='application/json',
            )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()['error'], POLICY_ACCEPTANCE_REQUIRED)

    def test_an_unparseable_flag_is_a_validation_error(self):
        """A consent flag is the last place to guess what a malformed value meant."""
        with patch(VERIFY_PATH, return_value=claims()) as verify:
            response = self.client.post(
                self.url,
                data={'id_token': FAKE_ID_TOKEN, 'accepted_policies': 'perhaps'},
                content_type='application/json',
            )
        self.assertEqual(response.status_code, 400)
        self.assertIn('ACCEPTED_POLICIES', response.json()['error'])
        verify.assert_not_called()

    def test_retrying_with_the_flag_creates_the_account_and_records_consent(self):
        """The client's retry after showing the policies: same token, plus the flag."""
        self._sign_in(accepted_policies=None, expect_status=403)

        body = self._sign_in(accepted_policies=true).json()

        self.assertTrue(body[Fields.created_account])
        user = get_user_model().objects.get(id=body[Fields.user_id])
        self.assertIsNotNone(user.policies_accepted_time)
        self.assertEqual(user.policies_accepted_version, POLICY_VERSION)

    def test_the_version_recorded_is_the_one_the_client_showed(self):
        """An app build from before a policy change shows the older text, and
        its users agreed to that — not to whatever the server holds now."""
        body = self._sign_in(policy_version='2026-01-01').json()

        user = get_user_model().objects.get(id=body[Fields.user_id])
        self.assertEqual(user.policies_accepted_version, '2026-01-01')
        self.assertIsNotNone(user.policies_accepted_time)

    def test_consent_without_a_version_records_the_time_but_no_version(self):
        body = self._sign_in(policy_version=None).json()

        user = get_user_model().objects.get(id=body[Fields.user_id])
        self.assertIsNotNone(user.policies_accepted_time)
        self.assertIsNone(user.policies_accepted_version)

    def test_a_malformed_policy_version_is_a_validation_error(self):
        for bad in ['latest', '2026-08-13\n', 20260813, '2026-02-30', '2026-99-99', '0000-08-13']:
            with self.subTest(policy_version=bad):
                response = self._sign_in(policy_version=bad, expect_status=400)
                self.assertIn('POLICY_VERSION', response.json()['error'])
        self.assertFalse(get_user_model().objects.filter(google_sub='google-sub-1').exists())

    def test_the_string_true_is_accepted_like_remember_me(self):
        body = self._sign_in(accepted_policies='true').json()
        self.assertTrue(body[Fields.created_account])

    def test_signing_back_in_needs_no_consent(self):
        """Only creating an account asks; an existing member just signs in."""
        first = self._sign_in().json()
        accepted_at = get_user_model().objects.get(id=first[Fields.user_id]).policies_accepted_time

        second = self._sign_in(accepted_policies=None).json()

        self.assertEqual(first[Fields.user_id], second[Fields.user_id])
        self.assertFalse(second[Fields.created_account])
        # Signing in again does not re-stamp when the policies were agreed to.
        user = get_user_model().objects.get(id=first[Fields.user_id])
        self.assertEqual(user.policies_accepted_time, accepted_at)

    def test_linking_to_an_existing_account_needs_no_consent(self):
        """The account already exists — this is a sign-in, not a sign-up."""
        registered = self._register_user(
            self._get_unique_username('linkme'), 'sharedaddress@example.com', f'Password_{self.prefix}123-'
        )

        body = self._sign_in(claims(email='sharedaddress@example.com'), accepted_policies=None).json()

        self.assertEqual(body[Fields.user_id], registered[Fields.user_id])
        self.assertFalse(body[Fields.created_account])

    def test_two_factor_account_gets_its_challenge_without_consent(self):
        body = self._sign_in().json()
        get_user_model().objects.filter(id=body[Fields.user_id]).update(
            totp_enabled=True, totp_secret='ABCDEFGHIJKLMNOP',
        )
        second = self._sign_in(accepted_policies=None).json()
        self.assertTrue(second[Fields.two_factor_required])

    def test_unverified_email_is_refused_before_consent_is_asked_for(self):
        """No point asking someone to agree to the policies for an account we
        would refuse to create anyway."""
        response = self._sign_in(claims(email_verified=False), accepted_policies=None, expect_status=403)
        self.assertEqual(response.json()['error'], GOOGLE_EMAIL_UNVERIFIED)

    def test_ambiguous_email_is_refused_before_consent_is_asked_for(self):
        password = f'Password_{self.prefix}123-'
        self._register_user(self._get_unique_username('dupea'), 'duplicate@example.com', password)
        self._register_user(self._get_unique_username('dupeb'), 'Duplicate@example.com', password)

        response = self._sign_in(claims(email='duplicate@example.com'), accepted_policies=None, expect_status=409)
        self.assertEqual(response.json()['error'], GOOGLE_EMAIL_AMBIGUOUS)

    # =========================================================================
    # Signing back in
    # =========================================================================

    def test_second_sign_in_reuses_the_same_account(self):
        first = self._sign_in().json()
        second = self._sign_in().json()

        self.assertEqual(first[Fields.user_id], second[Fields.user_id])
        self.assertFalse(second[Fields.created_account])
        self.assertNotIn(Fields.membership_number, second)
        self.assertNotEqual(first[Fields.session_management_token], second[Fields.session_management_token])
        self.assertEqual(get_user_model().objects.filter(google_sub='google-sub-1').count(), 1)

    def test_a_changed_email_still_finds_the_account_by_its_google_sub(self):
        """`sub` is the join key precisely because an address can change."""
        first = self._sign_in().json()
        second = self._sign_in(claims(email='renamedmailbox@example.com')).json()
        self.assertEqual(first[Fields.user_id], second[Fields.user_id])

    def test_remember_me_returns_cookie_tokens(self):
        body = self._sign_in(remember_me=true).json()
        self.assertIn(Fields.series_identifier, body)
        self.assertIn(Fields.login_cookie_token, body)

    def test_session_response_is_not_cached(self):
        response = self._sign_in()
        self.assertEqual(response['Cache-Control'], 'no-store')

    # =========================================================================
    # Linking to an existing password account
    # =========================================================================

    def test_matching_verified_email_links_to_the_existing_account(self):
        registered = self._register_user(
            self._get_unique_username('linkme'), 'sharedaddress@example.com', f'Password_{self.prefix}123-'
        )

        body = self._sign_in(claims(email='sharedaddress@example.com')).json()

        self.assertEqual(body[Fields.user_id], registered[Fields.user_id])
        self.assertFalse(body[Fields.created_account])
        user = get_user_model().objects.get(id=registered[Fields.user_id])
        self.assertEqual(user.google_sub, 'google-sub-1')
        # Linking must not create a second account for the same person.
        self.assertEqual(get_user_model().objects.filter(email__iexact='sharedaddress@example.com').count(), 1)

    def test_linking_matches_the_email_case_insensitively(self):
        registered = self._register_user(
            self._get_unique_username('linkcase'), 'MixedCase@Example.com', f'Password_{self.prefix}123-'
        )

        body = self._sign_in(claims(email='mixedcase@example.com')).json()
        self.assertEqual(body[Fields.user_id], registered[Fields.user_id])

    def test_linking_verifies_an_account_still_waiting_on_its_email_link(self):
        registered = self._register_user(
            self._get_unique_username('unverified'), 'notyetclicked@example.com',
            f'Password_{self.prefix}123-', verify_email=False,
        )
        unverified = get_user_model().objects.get(id=registered[Fields.user_id])
        self.assertFalse(unverified.email_verified)

        self._sign_in(claims(email='notyetclicked@example.com'))

        unverified.refresh_from_db()
        self.assertTrue(unverified.email_verified)
        self.assertIsNone(unverified.email_verification_token)

    def test_password_still_works_after_linking(self):
        """Linking adds a way in; it never takes the original one away."""
        password = f'Password_{self.prefix}123-'
        username = self._get_unique_username('bothways')
        self._register_user(username, 'bothways@example.com', password)

        self._sign_in(claims(email='bothways@example.com'))

        self._login_user(username, password)

    def test_a_concurrent_link_is_adopted_rather_than_erroring(self):
        """google_sub is unique, so linking can lose a race too.

        Another request can attach this same Google identity to a different row
        between our lookup and our write; the insert-side fix has a twin here.
        Exercised against the helper for the same reason: the winner's row has to
        be committed outside the atomic block the save runs in.
        """
        user_model = get_user_model()
        winner = user_model.objects.create(
            username='linkracewin', email='somewhereelse@example.com', google_sub='google-sub-1',
        )
        registered = self._register_user(
            self._get_unique_username('linkloser'), 'shared@example.com', f'Password_{self.prefix}123-'
        )
        target = user_model.objects.get(id=registered[Fields.user_id])

        with patch.object(
            user_model, 'save',
            side_effect=IntegrityError('duplicate key value violates unique constraint "google_sub"'),
        ):
            # Linking is only ever reached through the account holding the
            # address on the token, and re-checks that under its lock (#594).
            linked = views._link_google_identity(target, claims(email='shared@example.com'))

        self.assertEqual(linked, winner)

    def test_linking_writes_only_the_columns_it_owns(self):
        """A whole-row save would clobber a concurrent edit to anything else."""
        user_model = get_user_model()
        registered = self._register_user(
            self._get_unique_username('narrowsave'), 'narrow@example.com', f'Password_{self.prefix}123-'
        )
        target = user_model.objects.get(id=registered[Fields.user_id])

        with patch.object(user_model, 'save') as save:
            views._link_google_identity(target, claims(email='narrow@example.com'))

        self.assertEqual(
            sorted(save.call_args.kwargs['update_fields']),
            ['email_verification_token', 'email_verification_token_expires',
             'email_verified', 'google_sub'],
        )

    def test_ambiguous_email_is_refused_rather_than_linked_arbitrarily(self):
        """Nothing enforces email uniqueness, so two rows can hold one address."""
        password = f'Password_{self.prefix}123-'
        self._register_user(self._get_unique_username('dupea'), 'duplicate@example.com', password)
        self._register_user(self._get_unique_username('dupeb'), 'Duplicate@example.com', password)

        response = self._sign_in(claims(email='duplicate@example.com'), expect_status=409)

        # A stable code, not prose, so clients supply their own copy.
        self.assertEqual(response.json()['error'], GOOGLE_EMAIL_AMBIGUOUS)
        self.assertFalse(get_user_model().objects.filter(google_sub='google-sub-1').exists())

    # =========================================================================
    # Refusals
    # =========================================================================

    def test_banned_account_is_refused(self):
        body = self._sign_in().json()
        user = get_user_model().objects.get(id=body[Fields.user_id])
        UserBan.objects.create(user=user, ban_type=BAN_TYPE_OUTRIGHT, reason='Testing')

        response = self._sign_in(expect_status=403)
        self.assertEqual(response.json()['error'], ACCOUNT_BANNED)

    def test_two_factor_enrolled_account_gets_a_challenge_not_a_session(self):
        """Holding the Google account is a first factor, not a bypass of the second."""
        body = self._sign_in().json()
        get_user_model().objects.filter(id=body[Fields.user_id]).update(
            totp_enabled=True, totp_secret='ABCDEFGHIJKLMNOP',
        )

        second = self._sign_in().json()
        self.assertTrue(second[Fields.two_factor_required])
        self.assertNotIn(Fields.session_management_token, second)
        self.assertTrue(is_valid_pattern(second[Fields.challenge_token], Patterns.hex_token))

    def test_unverified_google_email_is_refused(self):
        response = self._sign_in(claims(email_verified=False), expect_status=403)
        self.assertEqual(response.json()['error'], GOOGLE_EMAIL_UNVERIFIED)
        self.assertFalse(get_user_model().objects.filter(google_sub='google-sub-1').exists())

    def test_unverifiable_token_is_refused(self):
        with patch(VERIFY_PATH, side_effect=GoogleTokenError('bad signature')):
            response = self.client.post(
                self.url,
                data={'id_token': FAKE_ID_TOKEN, 'remember_me': false},
                content_type='application/json',
            )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()['error'], INVALID_GOOGLE_TOKEN)

    def test_malformed_token_is_rejected_before_google_is_asked(self):
        with patch(VERIFY_PATH) as verify:
            response = self.client.post(
                self.url,
                data={'id_token': 'not-a-jwt', 'remember_me': false},
                content_type='application/json',
            )
        self.assertEqual(response.status_code, 400)
        verify.assert_not_called()

    def test_missing_token_is_rejected(self):
        response = self.client.post(self.url, data={'remember_me': false}, content_type='application/json')
        self.assertEqual(response.status_code, 400)

    def test_invalid_remember_me_is_rejected(self):
        response = self.client.post(
            self.url,
            data={'id_token': FAKE_ID_TOKEN, 'remember_me': 'perhaps'},
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 400)

    def test_null_remember_me_is_treated_as_omitted(self):
        """Same rule as login and register: no value means don't remember me."""
        with patch(VERIFY_PATH, return_value=claims()), patch(CLASSIFIER_PATH, return_value=True):
            response = self.client.post(
                self.url,
                data={'id_token': FAKE_ID_TOKEN, 'remember_me': None, 'accepted_policies': true},
                content_type='application/json',
            )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(Fields.login_cookie_token, response.json())

    def test_non_string_remember_me_is_rejected(self):
        """A JSON number is neither a bool nor a parseable string."""
        with patch(VERIFY_PATH, return_value=claims()), patch(CLASSIFIER_PATH, return_value=True):
            response = self.client.post(
                self.url,
                data={'id_token': FAKE_ID_TOKEN, 'remember_me': 1},
                content_type='application/json',
            )
        self.assertEqual(response.status_code, 400)

    def test_omitted_remember_me_defaults_to_not_remembering(self):
        with patch(VERIFY_PATH, return_value=claims()), patch(CLASSIFIER_PATH, return_value=True):
            response = self.client.post(
                self.url, data={'id_token': FAKE_ID_TOKEN, 'accepted_policies': true},
                content_type='application/json',
            )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(Fields.login_cookie_token, response.json())

    def test_invalid_json_is_rejected(self):
        response = self.client.post(self.url, data='{oops', content_type='application/json')
        self.assertEqual(response.status_code, 400)

    def test_get_is_not_allowed(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)


@override_settings(GOOGLE_OAUTH_CLIENT_IDS=[])
class GoogleLoginNotConfiguredTests(PositiveOnlySocialTestCase):
    """With no OAuth client IDs there is no audience to trust, so the door is shut."""

    def test_endpoint_reports_that_google_sign_in_is_unavailable(self):
        with patch(VERIFY_PATH) as verify:
            response = self.client.post(
                reverse('login_user_google'),
                data={'id_token': FAKE_ID_TOKEN, 'remember_me': false},
                content_type='application/json',
            )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()['error'], GOOGLE_SIGN_IN_UNAVAILABLE)
        verify.assert_not_called()
