import os
from unittest.mock import patch

from django.urls import reverse

from .test_parent_case import PositiveOnlySocialTestCase
from ..constants import Fields, MAX_MOOD_LENGTH, MOOD_PRESETS
from ..models import ModerationReview, PositiveOnlySocialUser
from ..constants import REVIEW_STATUS_CLEARED, REVIEW_STATUS_DISMISSED
from ..classifiers.classifier_utils import ClassificationResult

CLASSIFIER = 'user_system.views.text_classifier_class.is_text_positive'


class SetMoodTests(PositiveOnlySocialTestCase):
    """Covers POST /profile/mood/ (issue #628). A mood is either one of
    MOOD_PRESETS — stored without a classifier call — or free text, which
    follows the rules for any user text: length cap, no semicolon, single line,
    and a synchronous positivity check. In TESTING mode the text classifier
    rejects anything containing "negative"."""

    def setUp(self):
        super().setUp()
        super().register_user_and_setup_local_fields()
        self.url = reverse('set_mood')
        self.valid_header = {'HTTP_AUTHORIZATION': f'Bearer {self.session_management_token}'}
        self.user = PositiveOnlySocialUser.objects.get(username=self.local_username)

    def _post(self, body, header=None):
        return self.client.post(
            self.url, data=body, content_type='application/json',
            **(header if header is not None else self.valid_header))

    def _reload(self):
        self.user.refresh_from_db()
        return self.user

    # -- auth / method / shape -------------------------------------------------

    def test_invalid_token_returns_401(self):
        response = self._post({Fields.mood: MOOD_PRESETS[0]}, header={'HTTP_AUTHORIZATION': 'Bearer ?'})
        self.assertEqual(response.status_code, 401)

    def test_get_not_allowed(self):
        self.assertEqual(self.client.get(self.url, **self.valid_header).status_code, 405)

    def test_invalid_json_returns_400(self):
        response = self.client.post(
            self.url, data="not json", content_type='application/json', **self.valid_header)
        self.assertEqual(response.status_code, 400)

    def test_missing_mood_field_returns_400(self):
        self.assertEqual(self._post({}).status_code, 400)

    def test_non_string_mood_returns_400(self):
        self.assertEqual(self._post({Fields.mood: ["😊"]}).status_code, 400)

    def test_non_object_json_returns_400(self):
        # Valid JSON that is not an object has no fields to read: a 400, not
        # a 500 from calling .get on a list.
        for body in ("[]", '"mood"', "3", "true", "null"):
            response = self.client.post(
                self.url, data=body, content_type='application/json', **self.valid_header)
            self.assertEqual(response.status_code, 400, body)

    # -- presets ---------------------------------------------------------------

    def test_every_preset_is_stored_without_classifying(self):
        with patch(CLASSIFIER) as classify:
            for preset in MOOD_PRESETS:
                response = self._post({Fields.mood: preset})
                self.assertEqual(response.status_code, 200, preset)
                self.assertEqual(response.json()[Fields.mood], preset)
                self.assertEqual(self._reload().mood, preset)
        classify.assert_not_called()

    def test_presets_fit_the_length_cap_and_have_no_semicolon(self):
        # A preset skips the free-text checks, so it must already pass them.
        for preset in MOOD_PRESETS:
            self.assertLessEqual(len(preset), MAX_MOOD_LENGTH)
            self.assertNotIn(';', preset)

    # -- free form ---------------------------------------------------------------

    @patch.dict(os.environ, {"TESTING": "True"}, clear=True)
    def test_positive_free_form_mood_is_stored(self):
        mood = "🌈 Bright"
        response = self._post({Fields.mood: mood})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()[Fields.mood], mood)
        self.assertEqual(self._reload().mood, mood)

    def test_free_form_mood_is_classified(self):
        from ..classifiers.classifier_utils import ClassificationResult
        with patch(CLASSIFIER, return_value=ClassificationResult(allowed=True)) as classify:
            self.assertEqual(self._post({Fields.mood: "☕ Cozy"}).status_code, 200)
        classify.assert_called_once_with("☕ Cozy")

    @patch.dict(os.environ, {"TESTING": "True"}, clear=True)
    def test_surrounding_whitespace_is_trimmed(self):
        self.assertEqual(self._post({Fields.mood: "  🌻 Blooming  "}).status_code, 200)
        self.assertEqual(self._reload().mood, "🌻 Blooming")

    @patch.dict(os.environ, {"TESTING": "True"}, clear=True)
    def test_padded_preset_is_still_a_preset(self):
        with patch(CLASSIFIER) as classify:
            self.assertEqual(self._post({Fields.mood: f" {MOOD_PRESETS[1]} "}).status_code, 200)
        classify.assert_not_called()
        self.assertEqual(self._reload().mood, MOOD_PRESETS[1])

    @patch.dict(os.environ, {"TESTING": "True"}, clear=True)
    def test_non_positive_mood_is_rejected_and_not_stored(self):
        response = self._post({Fields.mood: "😠 negative"})
        self.assertEqual(response.status_code, 400)
        data = response.json()
        self.assertIn(Fields.reason_code, data)
        self.assertFalse(data[Fields.appealable])
        self.assertIn("mood", data['error'])
        self.assertEqual(self._reload().mood, "")

    def test_provider_failure_is_a_retryable_503_not_a_rejection(self):
        failure = ClassificationResult(allowed=False, provider_failure=True)
        with patch(CLASSIFIER, return_value=failure):
            response = self._post({Fields.mood: "🌈 Bright"})
        self.assertEqual(response.status_code, 503)
        self.assertNotIn(Fields.reason_code, response.json())
        self.assertIn("try again", response.json()["error"])
        self.assertEqual(self._reload().mood, "")

    @patch.dict(os.environ, {"TESTING": "True"}, clear=True)
    def test_rejected_mood_does_not_overwrite_existing(self):
        self.assertEqual(self._post({Fields.mood: MOOD_PRESETS[0]}).status_code, 200)
        self.assertEqual(self._post({Fields.mood: "negative"}).status_code, 400)
        self.assertEqual(self._reload().mood, MOOD_PRESETS[0])

    @patch.dict(os.environ, {"TESTING": "True"}, clear=True)
    def test_mood_at_max_length_is_accepted(self):
        mood = "a" * MAX_MOOD_LENGTH
        self.assertEqual(self._post({Fields.mood: mood}).status_code, 200)
        self.assertEqual(self._reload().mood, mood)

    def test_mood_too_long_returns_400(self):
        with patch(CLASSIFIER) as classify:
            response = self._post({Fields.mood: "a" * (MAX_MOOD_LENGTH + 1)})
        self.assertEqual(response.status_code, 400)
        classify.assert_not_called()
        self.assertEqual(self._reload().mood, "")

    def test_length_counts_code_points_not_bytes(self):
        # Each emoji is one code point (four UTF-8 bytes); a cap counted in
        # bytes would reject this.
        from ..classifiers.classifier_utils import ClassificationResult
        with patch(CLASSIFIER, return_value=ClassificationResult(allowed=True)):
            self.assertEqual(self._post({Fields.mood: "😊" * MAX_MOOD_LENGTH}).status_code, 200)

    def test_mood_with_semicolon_returns_400(self):
        with patch(CLASSIFIER) as classify:
            response = self._post({Fields.mood: "Hi; there"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("semicolon", response.json()["error"].lower())
        classify.assert_not_called()

    def test_multi_line_mood_returns_400(self):
        with patch(CLASSIFIER) as classify:
            response = self._post({Fields.mood: "Hi\nthere"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("single line", response.json()["error"])
        classify.assert_not_called()

    def test_unicode_line_and_paragraph_separators_return_400(self):
        # U+2028/U+2029 break a line without being control characters.
        for mood in ("Hi there", "Hi there"):
            with patch(CLASSIFIER) as classify:
                response = self._post({Fields.mood: mood})
            self.assertEqual(response.status_code, 400, repr(mood))
            self.assertIn("single line", response.json()["error"])
            classify.assert_not_called()
        self.assertEqual(self._reload().mood, "")

    @patch.dict(os.environ, {"TESTING": "True"}, clear=True)
    def test_emoji_zwj_sequence_is_allowed(self):
        # A zero-width joiner is a format character, not a control character,
        # so composite emoji are fine in a free-form mood.
        mood = "👩‍💻 Coding"
        self.assertEqual(self._post({Fields.mood: mood}).status_code, 200)
        self.assertEqual(self._reload().mood, mood)

    # -- clearing ----------------------------------------------------------------

    def test_empty_mood_clears_existing_without_classifying(self):
        self.assertEqual(self._post({Fields.mood: MOOD_PRESETS[0]}).status_code, 200)
        with patch(CLASSIFIER) as classify:
            response = self._post({Fields.mood: "   "})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()[Fields.mood], "")
        self.assertEqual(self._reload().mood, "")
        classify.assert_not_called()

    # -- a changed mood is a changed profile (issue #602) ------------------------

    def test_setting_a_mood_releases_a_report_review_decision(self):
        review = ModerationReview.objects.create(account=self.user, status=REVIEW_STATUS_DISMISSED)
        self.assertEqual(self._post({Fields.mood: MOOD_PRESETS[2]}).status_code, 200)
        review.refresh_from_db()
        self.assertEqual(review.status, REVIEW_STATUS_CLEARED)

    def test_resaving_the_same_mood_leaves_a_report_review_alone(self):
        # Re-saving an unchanged mood is not a new profile: it must not reset
        # the review, or an owner could repeat it to stop reports adding up.
        self.assertEqual(self._post({Fields.mood: MOOD_PRESETS[2]}).status_code, 200)
        review = ModerationReview.objects.create(account=self.user, status=REVIEW_STATUS_DISMISSED)
        response = self._post({Fields.mood: f"  {MOOD_PRESETS[2]} "})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()[Fields.mood], MOOD_PRESETS[2])
        review.refresh_from_db()
        self.assertEqual(review.status, REVIEW_STATUS_DISMISSED)

    def test_clearing_an_already_empty_mood_leaves_a_report_review_alone(self):
        review = ModerationReview.objects.create(account=self.user, status=REVIEW_STATUS_DISMISSED)
        self.assertEqual(self._post({Fields.mood: ""}).status_code, 200)
        review.refresh_from_db()
        self.assertEqual(review.status, REVIEW_STATUS_DISMISSED)

    # -- visibility --------------------------------------------------------------

    def test_mood_appears_in_profile_details(self):
        self.assertEqual(self._post({Fields.mood: MOOD_PRESETS[3]}).status_code, 200)
        profile_url = reverse('get_profile_details', kwargs={'username': self.local_username})
        response = self.client.get(profile_url, **self.valid_header)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()[Fields.mood], MOOD_PRESETS[3])

    def test_unset_mood_is_an_empty_string_in_profile_details(self):
        profile_url = reverse('get_profile_details', kwargs={'username': self.local_username})
        response = self.client.get(profile_url, **self.valid_header)
        self.assertEqual(response.json()[Fields.mood], "")

    def test_mood_appears_on_the_shared_profile(self):
        self.assertEqual(self._post({Fields.mood: MOOD_PRESETS[4]}).status_code, 200)
        url = reverse('get_public_profile_details', kwargs={'username': self.local_username})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()[Fields.mood], MOOD_PRESETS[4])
