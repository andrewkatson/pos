from unittest.mock import patch, MagicMock
import os
from io import BytesIO
from PIL import Image
from ..classifiers.text_classifier import is_text_positive
from ..classifiers.image_classifier import is_image_positive
from ..classifiers.classifier_constants import (
    POSITIVE_TEXT, POSITIVE_IMAGE_URL, TEXT_CLASSIFIER_PROMPT, IMAGE_CLASSIFIER_PROMPT,
    classifier_prompt,
)
from ..classifiers.classifier_constants import GENERIC_REASON_CODE, REASON_PHRASES
from ..classifiers.classifier_utils import (
    API_GEMMA, API_MISTRAL, API_OPENAI, API_CLAUDE, CASCADE_ORDER,
    get_available_apis, model_for, parse_probability, parse_probability_and_rule,
    call_text_openrouter, call_text_openrouter_raw, call_image_openrouter, call_image_openrouter_raw,
)
from .test_parent_case import PositiveOnlySocialTestCase

# Every classifier call now routes through OpenRouter, so availability is a
# single key rather than one per provider.
_OPENROUTER_KEY = {"OPENROUTER_API_KEY": "fake_openrouter"}
_AWS_KEYS = {
    "AWS_ACCESS_KEY_ID": "fake_aws_key",
    "AWS_SECRET_ACCESS_KEY": "fake_aws_secret",
    "AWS_STORAGE_BUCKET_NAME": "fake_bucket",
}
_AWS_KEYS_NO_BUCKET = {
    "AWS_ACCESS_KEY_ID": "fake_aws_key",
    "AWS_SECRET_ACCESS_KEY": "fake_aws_secret",
}

_TEXT_DISPATCH = "user_system.classifiers.classifier_utils.TEXT_API_DISPATCH"
_IMAGE_DISPATCH = "user_system.classifiers.classifier_utils.IMAGE_API_DISPATCH"
# The cascade order comes from get_available_apis(); patch it (in the module
# that imported it) to control which tiers run and in what order — no need to
# juggle per-provider keys, and the order is deterministic now (no shuffle).
_TEXT_AVAILABLE = "user_system.classifiers.text_classifier.get_available_apis"
_IMAGE_AVAILABLE = "user_system.classifiers.image_classifier.get_available_apis"

# Representative scores for each probability zone.
ALLOW_SCORE = 0.9
MIDDLE_SCORE = 0.5
REJECT_SCORE = 0.1


def _make_fake_image_bytes():
    img = Image.new('RGB', (10, 10), color='red')
    buf = BytesIO()
    img.save(buf, format='PNG')
    return buf.getvalue()


class TestClassifiers(PositiveOnlySocialTestCase):

    # ------------------------------------------------------------------ #
    # Probability parsing                                                  #
    # ------------------------------------------------------------------ #

    def test_parse_probability_valid(self):
        self.assertEqual(parse_probability("0.85"), 0.85)
        self.assertEqual(parse_probability(" 1.00 "), 1.0)
        self.assertEqual(parse_probability("0"), 0.0)
        self.assertEqual(parse_probability("Probability: 0.4"), 0.4)
        self.assertEqual(parse_probability(".75"), 0.75)

    def test_parse_probability_ignores_echoed_range(self):
        # Models sometimes echo the prompt's "between 0.00 and 1.00" bounds
        # before answering; the answer (last in-range number) must win.
        self.assertEqual(parse_probability("On a scale between 0.00 and 1.00, I would say 0.85"), 0.85)
        self.assertEqual(parse_probability("between 0.00 and 1.00: 0.4"), 0.4)
        # Out-of-range numbers are ignored in favor of an in-range answer.
        self.assertEqual(parse_probability("I rate it 0.9 (not 100)"), 0.9)

    def test_parse_probability_invalid(self):
        self.assertIsNone(parse_probability("yes"))
        self.assertIsNone(parse_probability(""))
        self.assertIsNone(parse_probability("100"))
        self.assertIsNone(parse_probability("1.5"))

    def test_parse_probability_and_rule_pair_format(self):
        self.assertEqual(parse_probability_and_rule("0.15,3"), (0.15, 3))
        self.assertEqual(parse_probability_and_rule("0.15, 5"), (0.15, 5))
        # A cited rule of 0 means "no specific rule".
        self.assertEqual(parse_probability_and_rule("0.95,0"), (0.95, None))
        self.assertEqual(parse_probability_and_rule("1.00,0"), (1.0, None))

    def test_parse_probability_and_rule_takes_last_pair(self):
        # A response that echoes the prompt's example before answering must
        # parse the answer, not the echo.
        self.assertEqual(parse_probability_and_rule("For example: 0.95,0 ... my answer is 0.2,6"), (0.2, 6))

    def test_parse_probability_and_rule_falls_back_to_bare_score(self):
        # A model that ignores the rule instruction still yields a probability.
        self.assertEqual(parse_probability_and_rule("0.85"), (0.85, None))
        self.assertEqual(parse_probability_and_rule("Probability: 0.4"), (0.4, None))
        self.assertEqual(parse_probability_and_rule("yes"), (None, None))

    def test_parse_probability_and_rule_skips_out_of_range_pairs(self):
        # "10,3" is not a valid probability; the earlier valid pair wins.
        self.assertEqual(parse_probability_and_rule("0.3,2 then 10,3"), (0.3, 2))

    def test_parse_probability_and_rule_parses_multi_digit_rules(self):
        # Rule numbers are parsed as one-or-more digits so a future rule 10+
        # still surfaces its citation instead of being silently dropped. An
        # unknown rule number maps to no reason downstream (RULE_REASON_CODES),
        # so parsing it here is harmless.
        self.assertEqual(parse_probability_and_rule("0.10,10"), (0.10, 10))
        self.assertEqual(parse_probability_and_rule("0.5,42"), (0.5, 42))

    # ------------------------------------------------------------------ #
    # Provider selection / model routing (OpenRouter)                      #
    # ------------------------------------------------------------------ #

    @patch.dict(os.environ, {}, clear=True)
    def test_get_available_apis_empty_without_openrouter_key(self):
        self.assertEqual(get_available_apis(), [])

    @patch.dict(os.environ, _OPENROUTER_KEY, clear=True)
    def test_get_available_apis_is_full_priority_order_with_key(self):
        # Cheapest model first, priciest last (issues #393, #618).
        self.assertEqual(get_available_apis(), list(CASCADE_ORDER))
        self.assertEqual(get_available_apis(), [API_GEMMA, API_OPENAI, API_CLAUDE, API_MISTRAL])

    @patch.dict(os.environ, {}, clear=True)
    def test_model_for_uses_defaults(self):
        # The IDs themselves live in default_models.json, which the model bot
        # edits, so check the vendor rather than repeating them. The privacy
        # policy names these vendors: changing one means updating the policy.
        vendors = {API_GEMMA: 'google/gemma-', API_OPENAI: 'openai/',
                   API_CLAUDE: 'anthropic/claude-', API_MISTRAL: 'mistralai/'}
        self.assertEqual(set(vendors), set(CASCADE_ORDER))
        for api, vendor in vendors.items():
            self.assertTrue(model_for(api).startswith(vendor), model_for(api))

    @patch.dict(os.environ, {}, clear=True)
    def test_default_models_are_distinct_paid_slugs(self):
        # One model per tier: a repeated model would be a second vote from the
        # same judge. And no `:free` slugs — OpenRouter rate-limits and retires
        # those, which silently knocks a whole tier out of the cascade.
        models = [model_for(api) for api in CASCADE_ORDER]
        self.assertEqual(len(set(models)), len(models))
        for model in models:
            self.assertNotIn(':free', model)

    @patch.dict(os.environ, _OPENROUTER_KEY, clear=True)
    def test_every_openrouter_call_disables_reasoning_and_requests_zdr(self):
        # Reasoning tokens count against max_tokens, so a model that thinks by
        # default can spend our whole 16-token budget and return an empty
        # (unparseable) reply. Every call must ask OpenRouter for no reasoning.
        # Every call must also send the Zero Data Retention request flag
        # (issue #636), which OpenRouter's terms require. This checks only the
        # flag: it limits routing to ZDR endpoints, which still include Safety
        # Retention ones unless the account is set to strict "ZDR only".
        image = Image.open(BytesIO(_make_fake_image_bytes()))
        calls = (
            lambda: call_text_openrouter('hi', TEXT_CLASSIFIER_PROMPT, 'vendor/m'),
            lambda: call_text_openrouter_raw('prompt', 'vendor/m'),
            lambda: call_image_openrouter(image, IMAGE_CLASSIFIER_PROMPT, 'vendor/m'),
            lambda: call_image_openrouter_raw(image, 'prompt', 'vendor/m'),
        )
        for call in calls:
            with patch('user_system.classifiers.classifier_utils.openai_lib.OpenAI') as mock_openai:
                create = mock_openai.return_value.chat.completions.create
                create.return_value.choices = [MagicMock(message=MagicMock(content='0.9,0'))]
                call()
            create.assert_called_once()
            extra_body = create.call_args.kwargs['extra_body']
            self.assertEqual(extra_body['reasoning'], {'effort': 'none'})
            self.assertIs(extra_body['provider']['zdr'], True)
            self.assertEqual(create.call_args.kwargs['model'], 'vendor/m')

    @patch.dict(os.environ, {"OPENROUTER_MODEL_GEMMA": "vendor/some-other-model"}, clear=True)
    def test_model_for_env_override(self):
        # Swapping a model behind a tier is a config change, not a code change.
        self.assertEqual(model_for(API_GEMMA), 'vendor/some-other-model')
        self.assertTrue(model_for(API_MISTRAL).startswith('mistralai/'))

    # ------------------------------------------------------------------ #
    # Text classifier – testing mode                                       #
    # ------------------------------------------------------------------ #

    @patch.dict(os.environ, {"TESTING": "True"}, clear=True)
    def test_text_classifier_testing_mode(self):
        self.assertTrue(is_text_positive(POSITIVE_TEXT))
        self.assertFalse(is_text_positive("negative random text"))

    # ------------------------------------------------------------------ #
    # Text classifier – no OpenRouter key                                  #
    # ------------------------------------------------------------------ #

    @patch.dict(os.environ, {}, clear=True)
    def test_text_classifier_no_api_keys(self):
        result = is_text_positive("some text")
        self.assertFalse(result)
        self.assertFalse(result.appealable)
        # No provider could even be consulted — flagged so the async worker
        # (issue #282) retries instead of recording a real rejection.
        self.assertTrue(result.provider_failure)

    # ------------------------------------------------------------------ #
    # Text classifier – single tier                                        #
    # ------------------------------------------------------------------ #

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA])
    def test_text_classifier_single_allow_zone(self, _avail):
        mock_gemma = MagicMock(return_value=ALLOW_SCORE)
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: mock_gemma}):
            self.assertTrue(is_text_positive("I am happy"))
        mock_gemma.assert_called_once_with(
            "I am happy", classifier_prompt(TEXT_CLASSIFIER_PROMPT, 1))

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA])
    def test_text_classifier_single_reject_zone_not_appealable(self, _avail):
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: MagicMock(return_value=REJECT_SCORE)}):
            result = is_text_positive("I am sad")
        self.assertFalse(result)
        self.assertFalse(result.appealable)

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA])
    def test_text_classifier_single_middle_zone_rejected_but_appealable(self, _avail):
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: MagicMock(return_value=MIDDLE_SCORE)}):
            result = is_text_positive("ambiguous text")
        self.assertFalse(result)
        self.assertTrue(result.appealable)

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_CLAUDE])
    def test_text_classifier_single_claude_allow_zone(self, _avail):
        # Any single tier can settle a classification on its own.
        mock_claude = MagicMock(return_value=ALLOW_SCORE)
        with patch.dict(_TEXT_DISPATCH, {API_CLAUDE: mock_claude}):
            self.assertTrue(is_text_positive("Great day"))
        mock_claude.assert_called_once_with(
            "Great day", classifier_prompt(TEXT_CLASSIFIER_PROMPT, 1))

    # ------------------------------------------------------------------ #
    # Text classifier – zone boundaries                                    #
    # ------------------------------------------------------------------ #

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA])
    def test_text_classifier_boundary_scores(self, _avail):
        # Exactly 0.3 is the reject zone (not appealable).
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: MagicMock(return_value=0.3)}):
            result = is_text_positive("some text")
            self.assertFalse(result)
            self.assertFalse(result.appealable)
        # Exactly 0.7 is the allow zone.
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: MagicMock(return_value=0.7)}):
            self.assertTrue(is_text_positive("some text"))
        # Just inside the middle zone on either side: rejected but appealable.
        for score in (0.35, 0.65):
            with patch.dict(_TEXT_DISPATCH, {API_GEMMA: MagicMock(return_value=score)}):
                result = is_text_positive("some text")
                self.assertFalse(result)
                self.assertTrue(result.appealable)

    # ------------------------------------------------------------------ #
    # Text classifier – cascade between tiers (priority order)             #
    # ------------------------------------------------------------------ #

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA, API_MISTRAL, API_OPENAI])
    def test_text_cascade_first_allows_no_escalation(self, _avail):
        # The cheap/free tier settling it means the pricier tiers are never
        # called — the cost win of the priority order.
        mock_gemma = MagicMock(return_value=ALLOW_SCORE)
        mock_mistral = MagicMock(return_value=ALLOW_SCORE)
        mock_openai = MagicMock(return_value=ALLOW_SCORE)
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: mock_gemma, API_MISTRAL: mock_mistral, API_OPENAI: mock_openai}):
            self.assertTrue(is_text_positive("nice text"))
        mock_gemma.assert_called_once()
        mock_mistral.assert_not_called()
        mock_openai.assert_not_called()

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA, API_MISTRAL, API_OPENAI])
    def test_text_cascade_first_rejects_no_escalation_not_appealable(self, _avail):
        mock_gemma = MagicMock(return_value=REJECT_SCORE)
        mock_mistral = MagicMock(return_value=ALLOW_SCORE)
        mock_openai = MagicMock(return_value=ALLOW_SCORE)
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: mock_gemma, API_MISTRAL: mock_mistral, API_OPENAI: mock_openai}):
            result = is_text_positive("bad text")
        self.assertFalse(result)
        self.assertFalse(result.appealable)
        mock_mistral.assert_not_called()
        mock_openai.assert_not_called()

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA, API_MISTRAL, API_OPENAI])
    def test_text_cascade_middle_then_second_allows(self, _avail):
        mock_gemma = MagicMock(return_value=MIDDLE_SCORE)
        mock_mistral = MagicMock(return_value=ALLOW_SCORE)
        mock_openai = MagicMock(return_value=REJECT_SCORE)
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: mock_gemma, API_MISTRAL: mock_mistral, API_OPENAI: mock_openai}):
            self.assertTrue(is_text_positive("some text"))
        mock_openai.assert_not_called()

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA, API_MISTRAL, API_OPENAI])
    def test_text_cascade_middle_then_reject_then_third_allows(self, _avail):
        mock_gemma = MagicMock(return_value=MIDDLE_SCORE)
        mock_mistral = MagicMock(return_value=REJECT_SCORE)
        mock_openai = MagicMock(return_value=ALLOW_SCORE)
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: mock_gemma, API_MISTRAL: mock_mistral, API_OPENAI: mock_openai}):
            self.assertTrue(is_text_positive("some text"))
        mock_openai.assert_called_once()

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA, API_MISTRAL, API_OPENAI])
    def test_text_cascade_third_middle_rejected_but_appealable(self, _avail):
        mock_gemma = MagicMock(return_value=MIDDLE_SCORE)
        mock_mistral = MagicMock(return_value=MIDDLE_SCORE)
        mock_openai = MagicMock(return_value=MIDDLE_SCORE)
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: mock_gemma, API_MISTRAL: mock_mistral, API_OPENAI: mock_openai}):
            result = is_text_positive("some text")
        self.assertFalse(result)
        self.assertTrue(result.appealable)

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA, API_MISTRAL, API_OPENAI])
    def test_text_cascade_third_reject_not_appealable(self, _avail):
        mock_gemma = MagicMock(return_value=MIDDLE_SCORE)
        mock_mistral = MagicMock(return_value=REJECT_SCORE)
        mock_openai = MagicMock(return_value=REJECT_SCORE)
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: mock_gemma, API_MISTRAL: mock_mistral, API_OPENAI: mock_openai}):
            result = is_text_positive("some text")
        self.assertFalse(result)
        self.assertFalse(result.appealable)

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA, API_MISTRAL])
    def test_text_cascade_two_tiers_second_middle_no_third_rejected_appealable(self, _avail):
        mock_gemma = MagicMock(return_value=MIDDLE_SCORE)
        mock_mistral = MagicMock(return_value=MIDDLE_SCORE)
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: mock_gemma, API_MISTRAL: mock_mistral}):
            result = is_text_positive("some text")
        self.assertFalse(result)
        self.assertTrue(result.appealable)

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA, API_MISTRAL])
    def test_text_cascade_two_tiers_second_reject_no_third_rejected_not_appealable(self, _avail):
        mock_gemma = MagicMock(return_value=MIDDLE_SCORE)
        mock_mistral = MagicMock(return_value=REJECT_SCORE)
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: mock_gemma, API_MISTRAL: mock_mistral}):
            result = is_text_positive("some text")
        self.assertFalse(result)
        self.assertFalse(result.appealable)

    # ------------------------------------------------------------------ #
    # Rejection reasons                                                    #
    # ------------------------------------------------------------------ #

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA])
    def test_rejection_reason_from_single_ai(self, _avail):
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: MagicMock(return_value=(REJECT_SCORE, 5))}):
            result = is_text_positive("some text")
        self.assertFalse(result)
        self.assertEqual(result.reason_code, 'hate_speech')
        self.assertEqual(result.public_reason_code(), 'hate_speech')
        self.assertEqual(result.public_reason(), 'may contain hate speech')

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA])
    def test_rejection_without_cited_rule_uses_generic_reason(self, _avail):
        # A bare score (legacy mocks / models that ignore the rule instruction)
        # still rejects, with the generic reason.
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: MagicMock(return_value=REJECT_SCORE)}):
            result = is_text_positive("some text")
        self.assertFalse(result)
        self.assertIsNone(result.reason_code)
        self.assertEqual(result.public_reason_code(), GENERIC_REASON_CODE)
        self.assertEqual(result.public_reason(), REASON_PHRASES[GENERIC_REASON_CODE])

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA])
    def test_rejection_reason_for_depicting_a_minor(self, _avail):
        # Rule 9 (issue #336): content the AI flags as showing a baby/child is
        # rejected with the 'minors' reason. The reason-code plumbing is shared
        # by the text and image cascades, so the text path exercises it without
        # needing to mock the S3 fetch.
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: MagicMock(return_value=(REJECT_SCORE, 9))}):
            result = is_text_positive("some text")
        self.assertFalse(result)
        self.assertEqual(result.reason_code, 'minors')
        self.assertEqual(result.public_reason_code(), 'minors')
        self.assertEqual(result.public_reason(), REASON_PHRASES['minors'])

    def test_parser_recognizes_rule_9(self):
        # Rule 9 must survive the probability,rule parser (previously capped at 8).
        self.assertEqual(parse_probability_and_rule("0.10,9"), (0.10, 9))

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA])
    def test_allowed_result_has_no_reason(self, _avail):
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: MagicMock(return_value=(ALLOW_SCORE, 2))}):
            result = is_text_positive("some text")
        self.assertTrue(result)
        self.assertIsNone(result.reason_code)

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA, API_MISTRAL, API_OPENAI])
    def test_rejection_reason_majority_wins(self, _avail):
        mocks = {
            API_GEMMA: MagicMock(return_value=(MIDDLE_SCORE, 2)),
            API_MISTRAL: MagicMock(return_value=(REJECT_SCORE, 5)),
            API_OPENAI: MagicMock(return_value=(REJECT_SCORE, 5)),
        }
        with patch.dict(_TEXT_DISPATCH, mocks):
            result = is_text_positive("some text")
        self.assertFalse(result)
        self.assertEqual(result.reason_code, 'hate_speech')

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA, API_MISTRAL, API_OPENAI])
    def test_rejection_reason_tie_broken_by_decisive_ai(self, _avail):
        mocks = {
            API_GEMMA: MagicMock(return_value=(MIDDLE_SCORE, 2)),
            API_MISTRAL: MagicMock(return_value=(MIDDLE_SCORE, 6)),
            API_OPENAI: MagicMock(return_value=(MIDDLE_SCORE, 6)),
        }
        with patch.dict(_TEXT_DISPATCH, mocks):
            result = is_text_positive("some text")
        self.assertFalse(result)
        self.assertTrue(result.appealable)
        self.assertEqual(result.reason_code, 'harassment')

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA, API_MISTRAL, API_OPENAI])
    def test_rejection_reason_single_citation_wins(self, _avail):
        # When only one AI cites a rule, that rule is the reason even though
        # the others scored without citing anything.
        mocks = {
            API_GEMMA: MagicMock(return_value=(MIDDLE_SCORE, None)),
            API_MISTRAL: MagicMock(return_value=(MIDDLE_SCORE, 7)),
            API_OPENAI: MagicMock(return_value=(MIDDLE_SCORE, None)),
        }
        with patch.dict(_TEXT_DISPATCH, mocks):
            result = is_text_positive("some text")
        self.assertFalse(result)
        self.assertEqual(result.reason_code, 'bullying')

    @patch.dict(os.environ, {"TESTING": "True"}, clear=True)
    def test_testing_mode_rejection_has_generic_reason(self):
        result = is_text_positive("negative random text")
        self.assertFalse(result)
        self.assertEqual(result.public_reason_code(), GENERIC_REASON_CODE)

    # ------------------------------------------------------------------ #
    # Text classifier – API errors are skipped                             #
    # ------------------------------------------------------------------ #

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA, API_MISTRAL])
    def test_text_cascade_errored_api_is_skipped(self, _avail):
        mock_gemma = MagicMock(side_effect=Exception("boom"))
        mock_mistral = MagicMock(return_value=ALLOW_SCORE)
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: mock_gemma, API_MISTRAL: mock_mistral}):
            self.assertTrue(is_text_positive("some text"))
        mock_mistral.assert_called_once()

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA])
    def test_text_cascade_all_apis_error_rejected_not_appealable(self, _avail):
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: MagicMock(side_effect=Exception("boom"))}):
            result = is_text_positive("some text")
        self.assertFalse(result)
        self.assertFalse(result.appealable)
        # No usable score at all is infrastructure, not a verdict (issue #282).
        self.assertTrue(result.provider_failure)

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA])
    def test_genuine_rejection_is_not_a_provider_failure(self, _avail):
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: MagicMock(return_value=REJECT_SCORE)}):
            result = is_text_positive("I am sad")
        self.assertFalse(result)
        self.assertFalse(result.provider_failure)

    # ------------------------------------------------------------------ #
    # Which tiers were consulted and which one decided (issue #511)        #
    # ------------------------------------------------------------------ #

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA, API_MISTRAL])
    def test_result_names_the_deciding_tier(self, _avail):
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: MagicMock(return_value=ALLOW_SCORE)}):
            result = is_text_positive("I am happy")
        self.assertEqual(result.consulted, [API_GEMMA])
        self.assertEqual(result.decided_by, API_GEMMA)

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA, API_MISTRAL, API_OPENAI])
    def test_escalation_records_every_consulted_tier_and_the_last_as_decider(self, _avail):
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: MagicMock(return_value=MIDDLE_SCORE),
                                         API_MISTRAL: MagicMock(return_value=ALLOW_SCORE)}):
            result = is_text_positive("some text")
        self.assertEqual(result.consulted, [API_GEMMA, API_MISTRAL])
        self.assertEqual(result.decided_by, API_MISTRAL)

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA, API_MISTRAL])
    def test_an_errored_tier_counts_as_consulted_but_never_decides(self, _avail):
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: MagicMock(side_effect=Exception("boom")),
                                         API_MISTRAL: MagicMock(return_value=REJECT_SCORE)}):
            result = is_text_positive("some text")
        self.assertEqual(result.consulted, [API_GEMMA, API_MISTRAL])
        self.assertEqual(result.decided_by, API_MISTRAL)

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA, API_MISTRAL])
    def test_an_exhausted_cascade_is_decided_by_its_last_scorer(self, _avail):
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: MagicMock(return_value=MIDDLE_SCORE),
                                         API_MISTRAL: MagicMock(return_value=MIDDLE_SCORE)}):
            result = is_text_positive("some text")
        self.assertFalse(result)
        self.assertEqual(result.decided_by, API_MISTRAL)

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA, API_MISTRAL])
    def test_a_provider_failure_has_no_decider(self, _avail):
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: MagicMock(side_effect=Exception("boom")),
                                         API_MISTRAL: MagicMock(side_effect=Exception("boom"))}):
            result = is_text_positive("some text")
        self.assertTrue(result.provider_failure)
        self.assertEqual(result.consulted, [API_GEMMA, API_MISTRAL])
        self.assertIsNone(result.decided_by)

    @patch.dict(os.environ, {"TESTING": "True"}, clear=True)
    def test_testing_mode_involves_no_tier(self):
        result = is_text_positive(POSITIVE_TEXT)
        self.assertEqual(result.consulted, [])
        self.assertIsNone(result.decided_by)

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA, API_MISTRAL])
    def test_text_classifier_honors_a_caller_supplied_order(self, mock_avail):
        """A round of re-review passes its own order; the default order is
        not consulted at all, and the first tier in the given order leads."""
        mock_gemma = MagicMock(return_value=ALLOW_SCORE)
        mock_openai = MagicMock(return_value=ALLOW_SCORE)
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: mock_gemma, API_OPENAI: mock_openai}):
            result = is_text_positive("I am happy", available_apis=[API_OPENAI, API_GEMMA])
        self.assertTrue(result)
        self.assertEqual(result.decided_by, API_OPENAI)
        mock_openai.assert_called_once()
        mock_gemma.assert_not_called()
        mock_avail.assert_not_called()

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA])
    def test_text_classifier_empty_caller_order_is_a_provider_failure(self, _avail):
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: MagicMock(return_value=ALLOW_SCORE)}):
            result = is_text_positive("I am happy", available_apis=[])
        self.assertTrue(result.provider_failure)

    @patch.dict(os.environ, _AWS_KEYS, clear=True)
    @patch(_IMAGE_AVAILABLE, return_value=[API_GEMMA, API_MISTRAL])
    @patch('user_system.classifiers.image_classifier.boto3')
    def test_image_classifier_honors_a_caller_supplied_order(self, mock_boto3, mock_avail):
        mock_s3 = MagicMock()
        mock_s3.get_object.return_value = {'Body': BytesIO(_make_fake_image_bytes())}
        mock_boto3.client.return_value = mock_s3
        mock_gemma = MagicMock(return_value=ALLOW_SCORE)
        mock_mistral = MagicMock(return_value=ALLOW_SCORE)
        with patch.dict(_IMAGE_DISPATCH, {API_GEMMA: mock_gemma, API_MISTRAL: mock_mistral}):
            result = is_image_positive("https://fake_bucket.s3.amazonaws.com/image.png",
                                       available_apis=[API_MISTRAL, API_GEMMA])
        self.assertTrue(result)
        self.assertEqual(result.consulted, [API_MISTRAL])
        self.assertEqual(result.decided_by, API_MISTRAL)
        mock_gemma.assert_not_called()
        mock_avail.assert_not_called()

    # ------------------------------------------------------------------ #
    # Image classifier – testing mode                                      #
    # ------------------------------------------------------------------ #

    @patch.dict(os.environ, {"TESTING": "True"}, clear=True)
    def test_image_classifier_testing_mode(self):
        self.assertTrue(is_image_positive(POSITIVE_IMAGE_URL))
        self.assertFalse(is_image_positive("random_image.png"))

    # ------------------------------------------------------------------ #
    # Image classifier – no OpenRouter key                                 #
    # ------------------------------------------------------------------ #

    @patch.dict(os.environ, _AWS_KEYS, clear=True)
    def test_image_classifier_no_api_keys(self):
        result = is_image_positive("some_image.png")
        self.assertFalse(result)
        self.assertTrue(result.provider_failure)

    # ------------------------------------------------------------------ #
    # Image classifier – single tier                                       #
    # ------------------------------------------------------------------ #

    @patch.dict(os.environ, _AWS_KEYS, clear=True)
    @patch(_IMAGE_AVAILABLE, return_value=[API_GEMMA])
    @patch("user_system.classifiers.image_classifier.boto3")
    def test_image_classifier_single_allow_zone(self, mock_boto3, _avail):
        mock_s3 = MagicMock()
        mock_boto3.client.return_value = mock_s3
        mock_body = MagicMock()
        mock_body.read.return_value = _make_fake_image_bytes()
        mock_s3.get_object.return_value = {'Body': mock_body}

        mock_gemma = MagicMock(return_value=ALLOW_SCORE)
        with patch.dict(_IMAGE_DISPATCH, {API_GEMMA: mock_gemma}):
            self.assertTrue(is_image_positive("some_image.png"))
        mock_s3.get_object.assert_called_with(Bucket="fake_bucket", Key="some_image.png")
        mock_gemma.assert_called_once()

    @patch.dict(os.environ, _AWS_KEYS, clear=True)
    @patch(_IMAGE_AVAILABLE, return_value=[API_GEMMA])
    @patch("user_system.classifiers.image_classifier.boto3")
    def test_image_classifier_single_reject_zone(self, mock_boto3, _avail):
        mock_s3 = MagicMock()
        mock_boto3.client.return_value = mock_s3
        mock_body = MagicMock()
        mock_body.read.return_value = _make_fake_image_bytes()
        mock_s3.get_object.return_value = {'Body': mock_body}

        with patch.dict(_IMAGE_DISPATCH, {API_GEMMA: MagicMock(return_value=REJECT_SCORE)}):
            result = is_image_positive("some_image.png")
        self.assertFalse(result)
        self.assertFalse(result.appealable)

    @patch.dict(os.environ, _AWS_KEYS, clear=True)
    @patch(_IMAGE_AVAILABLE, return_value=[API_GEMMA])
    @patch("user_system.classifiers.image_classifier.boto3")
    def test_image_classifier_single_middle_zone_appealable(self, mock_boto3, _avail):
        mock_s3 = MagicMock()
        mock_boto3.client.return_value = mock_s3
        mock_body = MagicMock()
        mock_body.read.return_value = _make_fake_image_bytes()
        mock_s3.get_object.return_value = {'Body': mock_body}

        with patch.dict(_IMAGE_DISPATCH, {API_GEMMA: MagicMock(return_value=MIDDLE_SCORE)}):
            result = is_image_positive("some_image.png")
        self.assertFalse(result)
        self.assertTrue(result.appealable)

    @patch.dict(os.environ, _AWS_KEYS, clear=True)
    @patch(_IMAGE_AVAILABLE, return_value=[API_CLAUDE])
    @patch("user_system.classifiers.image_classifier.boto3")
    def test_image_classifier_single_claude_allow_zone(self, mock_boto3, _avail):
        mock_s3 = MagicMock()
        mock_boto3.client.return_value = mock_s3
        mock_body = MagicMock()
        mock_body.read.return_value = _make_fake_image_bytes()
        mock_s3.get_object.return_value = {'Body': mock_body}

        mock_claude = MagicMock(return_value=ALLOW_SCORE)
        with patch.dict(_IMAGE_DISPATCH, {API_CLAUDE: mock_claude}):
            self.assertTrue(is_image_positive("some_image.png"))
        mock_claude.assert_called_once()

    # ------------------------------------------------------------------ #
    # Image classifier – cascade                                           #
    # ------------------------------------------------------------------ #

    @patch.dict(os.environ, _AWS_KEYS, clear=True)
    @patch(_IMAGE_AVAILABLE, return_value=[API_GEMMA, API_MISTRAL, API_OPENAI])
    @patch("user_system.classifiers.image_classifier.boto3")
    def test_image_cascade_first_allows_no_escalation(self, mock_boto3, _avail):
        mock_s3 = MagicMock()
        mock_boto3.client.return_value = mock_s3
        mock_body = MagicMock()
        mock_body.read.return_value = _make_fake_image_bytes()
        mock_s3.get_object.return_value = {'Body': mock_body}

        mock_gemma = MagicMock(return_value=ALLOW_SCORE)
        mock_mistral = MagicMock(return_value=ALLOW_SCORE)
        mock_openai = MagicMock(return_value=ALLOW_SCORE)
        with patch.dict(_IMAGE_DISPATCH, {API_GEMMA: mock_gemma, API_MISTRAL: mock_mistral, API_OPENAI: mock_openai}):
            self.assertTrue(is_image_positive("img.png"))
        mock_gemma.assert_called_once()
        mock_mistral.assert_not_called()
        mock_openai.assert_not_called()

    @patch.dict(os.environ, _AWS_KEYS, clear=True)
    @patch(_IMAGE_AVAILABLE, return_value=[API_GEMMA, API_MISTRAL, API_OPENAI])
    @patch("user_system.classifiers.image_classifier.boto3")
    def test_image_cascade_middle_then_reject_then_reject_not_appealable(self, mock_boto3, _avail):
        mock_s3 = MagicMock()
        mock_boto3.client.return_value = mock_s3
        mock_body = MagicMock()
        mock_body.read.return_value = _make_fake_image_bytes()
        mock_s3.get_object.return_value = {'Body': mock_body}

        mock_gemma = MagicMock(return_value=MIDDLE_SCORE)
        mock_mistral = MagicMock(return_value=REJECT_SCORE)
        mock_openai = MagicMock(return_value=REJECT_SCORE)
        with patch.dict(_IMAGE_DISPATCH, {API_GEMMA: mock_gemma, API_MISTRAL: mock_mistral, API_OPENAI: mock_openai}):
            result = is_image_positive("img.png")
        self.assertFalse(result)
        self.assertFalse(result.appealable)
        mock_openai.assert_called_once()

    # ------------------------------------------------------------------ #
    # Image classifier – S3 URL parsing                                    #
    # ------------------------------------------------------------------ #

    def _make_mock_s3(self, mock_boto3):
        mock_s3 = MagicMock()
        mock_boto3.client.return_value = mock_s3
        mock_body = MagicMock()
        mock_body.read.return_value = _make_fake_image_bytes()
        mock_s3.get_object.return_value = {'Body': mock_body}
        return mock_s3

    @patch.dict(os.environ, _AWS_KEYS, clear=True)
    @patch(_IMAGE_AVAILABLE, return_value=[API_GEMMA])
    @patch("user_system.classifiers.image_classifier.boto3")
    def test_url_parsing_virtual_hosted_with_bucket_env_var(self, mock_boto3, _avail):
        """When AWS_STORAGE_BUCKET_NAME is set, virtual-hosted URL key is still extracted from path."""
        mock_s3 = self._make_mock_s3(mock_boto3)
        url = "https://goodvibesonly-images.s3.us-east-2.amazonaws.com/folder/image.jpg"
        with patch.dict(_IMAGE_DISPATCH, {API_GEMMA: MagicMock(return_value=ALLOW_SCORE)}):
            is_image_positive(url)
        mock_s3.get_object.assert_called_with(Bucket="fake_bucket", Key="folder/image.jpg")

    @patch.dict(os.environ, _AWS_KEYS_NO_BUCKET, clear=True)
    @patch(_IMAGE_AVAILABLE, return_value=[API_GEMMA])
    @patch("user_system.classifiers.image_classifier.boto3")
    def test_url_parsing_virtual_hosted_without_bucket_env_var(self, mock_boto3, _avail):
        """When AWS_STORAGE_BUCKET_NAME is unset, bucket is derived from virtual-hosted URL hostname."""
        mock_s3 = self._make_mock_s3(mock_boto3)
        url = "https://goodvibesonly-images.s3.us-east-2.amazonaws.com/folder/image.jpg"
        with patch.dict(_IMAGE_DISPATCH, {API_GEMMA: MagicMock(return_value=ALLOW_SCORE)}):
            is_image_positive(url)
        mock_s3.get_object.assert_called_with(Bucket="goodvibesonly-images", Key="folder/image.jpg")

    @patch.dict(os.environ, _AWS_KEYS_NO_BUCKET, clear=True)
    @patch(_IMAGE_AVAILABLE, return_value=[API_GEMMA])
    @patch("user_system.classifiers.image_classifier.boto3")
    def test_url_parsing_path_style(self, mock_boto3, _avail):
        """Path-style URL (s3.amazonaws.com/bucket/key) correctly splits bucket and key."""
        mock_s3 = self._make_mock_s3(mock_boto3)
        url = "https://s3.amazonaws.com/mybucket/path/to/image.jpg"
        with patch.dict(_IMAGE_DISPATCH, {API_GEMMA: MagicMock(return_value=ALLOW_SCORE)}):
            is_image_positive(url)
        mock_s3.get_object.assert_called_with(Bucket="mybucket", Key="path/to/image.jpg")

    @patch.dict(os.environ, _AWS_KEYS_NO_BUCKET, clear=True)
    @patch(_IMAGE_AVAILABLE, return_value=[API_GEMMA])
    @patch("user_system.classifiers.image_classifier.boto3")
    def test_url_parsing_path_style_dashed_region(self, mock_boto3, _avail):
        """Dashed-region path-style URL (s3-region.amazonaws.com/bucket/key) is not misread as virtual-hosted."""
        mock_s3 = self._make_mock_s3(mock_boto3)
        url = "https://s3-us-west-2.amazonaws.com/mybucket/path/to/image.jpg"
        with patch.dict(_IMAGE_DISPATCH, {API_GEMMA: MagicMock(return_value=ALLOW_SCORE)}):
            is_image_positive(url)
        mock_s3.get_object.assert_called_with(Bucket="mybucket", Key="path/to/image.jpg")

    @patch.dict(os.environ, _AWS_KEYS_NO_BUCKET, clear=True)
    @patch(_IMAGE_AVAILABLE, return_value=[API_GEMMA])
    @patch("user_system.classifiers.image_classifier.boto3")
    def test_url_parsing_virtual_hosted_s3_dash_bucket(self, mock_boto3, _avail):
        """A virtual-hosted bucket whose name starts with 's3-' is not misread as path-style."""
        mock_s3 = self._make_mock_s3(mock_boto3)
        url = "https://s3-my-bucket.s3.amazonaws.com/123/abc.jpeg"
        with patch.dict(_IMAGE_DISPATCH, {API_GEMMA: MagicMock(return_value=ALLOW_SCORE)}):
            is_image_positive(url)
        mock_s3.get_object.assert_called_with(Bucket="s3-my-bucket", Key="123/abc.jpeg")

    @patch.dict(os.environ, _AWS_KEYS_NO_BUCKET, clear=True)
    @patch(_IMAGE_AVAILABLE, return_value=[API_GEMMA])
    @patch("user_system.classifiers.image_classifier.boto3")
    def test_url_parsing_virtual_hosted_s3_dash_bucket_with_region(self, mock_boto3, _avail):
        """An 's3-' virtual-hosted bucket with a region is still parsed as virtual-hosted."""
        mock_s3 = self._make_mock_s3(mock_boto3)
        url = "https://s3-my-bucket.s3.us-east-2.amazonaws.com/123/abc.jpeg"
        with patch.dict(_IMAGE_DISPATCH, {API_GEMMA: MagicMock(return_value=ALLOW_SCORE)}):
            is_image_positive(url)
        mock_s3.get_object.assert_called_with(Bucket="s3-my-bucket", Key="123/abc.jpeg")

    @patch.dict(os.environ, _AWS_KEYS_NO_BUCKET, clear=True)
    @patch(_IMAGE_AVAILABLE, return_value=[API_GEMMA])
    @patch("user_system.classifiers.image_classifier.boto3")
    def test_url_parsing_virtual_hosted_s3_dash_bucket_accelerate(self, mock_boto3, _avail):
        """An 's3-' virtual-hosted bucket on a non-literal-'s3' endpoint label is still virtual-hosted."""
        mock_s3 = self._make_mock_s3(mock_boto3)
        url = "https://s3-my-bucket.s3-accelerate.amazonaws.com/123/abc.jpeg"
        with patch.dict(_IMAGE_DISPATCH, {API_GEMMA: MagicMock(return_value=ALLOW_SCORE)}):
            is_image_positive(url)
        mock_s3.get_object.assert_called_with(Bucket="s3-my-bucket", Key="123/abc.jpeg")

    # ------------------------------------------------------------------ #
    # Prompt content                                                       #
    # ------------------------------------------------------------------ #

    def test_text_classifier_prompt_content(self):
        for phrase in [
            "neutral",
            "sexually suggestive content",
            "misinformation",
            "babies, children, or anyone under 18",
            "begins sad but ends on a happy or hopeful note",
            "between 0.00 and 1.00",
            "separated by a comma",
            "or 0 if none",
        ]:
            self.assertIn(phrase, TEXT_CLASSIFIER_PROMPT, msg=f"Missing in TEXT_CLASSIFIER_PROMPT: {phrase!r}")

    def test_image_classifier_prompt_content(self):
        for phrase in [
            "neutral",
            "sexually suggestive content",
            "misinformation",
            "babies, children, or anyone under 18",
            "begins sad but ends on a happy or hopeful note",
            "between 0.00 and 1.00",
            "separated by a comma",
            "or 0 if none",
        ]:
            self.assertIn(phrase, IMAGE_CLASSIFIER_PROMPT, msg=f"Missing in IMAGE_CLASSIFIER_PROMPT: {phrase!r}")

    # ------------------------------------------------------------------ #
    # Line-of-defense stage context (issue #491)                           #
    # ------------------------------------------------------------------ #

    def test_stage_context_is_prepended_to_the_base_prompt(self):
        for stage in (1, 2, 3):
            prompt = classifier_prompt(TEXT_CLASSIFIER_PROMPT, stage)
            self.assertTrue(prompt.endswith(TEXT_CLASSIFIER_PROMPT),
                            msg=f"Stage {stage} must keep the base prompt intact at the end")
            self.assertNotEqual(prompt, TEXT_CLASSIFIER_PROMPT,
                                msg=f"Stage {stage} must add context")

    def test_each_stage_gets_different_context(self):
        prompts = {stage: classifier_prompt(TEXT_CLASSIFIER_PROMPT, stage) for stage in (1, 2, 3)}
        self.assertEqual(len(set(prompts.values())), 3)

    def test_first_stage_is_told_it_may_abstain(self):
        # The point of stage 1's context: an overconfident cheap model must know
        # that a middle score escalates rather than being a non-answer, because
        # a spurious low score here is a non-appealable rejection.
        prompt = classifier_prompt(TEXT_CLASSIFIER_PROMPT, 1)
        self.assertIn("first", prompt.lower())
        self.assertIn("middle of the range", prompt)

    def test_final_stage_is_told_nobody_follows_it(self):
        # The mirror image of stage 1: at stage 3 a middle score defers nothing,
        # so the model is told not to retreat there to avoid deciding. It gets
        # no successor to escalate to, hedged or otherwise.
        prompt = classifier_prompt(TEXT_CLASSIFIER_PROMPT, 3)
        self.assertIn("final reviewer", prompt.lower())
        self.assertIn("no one reviews it after you", prompt.lower())
        self.assertNotIn("any further reviewer", prompt)

    def test_stage_context_never_reveals_earlier_scores(self):
        # Passing a predecessor's score would anchor later stages toward the
        # middle and defeat the point of asking again. Stage 2 is the only stage
        # that knows a predecessor existed, and only that it was unsure.
        prompt = classifier_prompt(TEXT_CLASSIFIER_PROMPT, 2)
        self.assertIn("not told their answer", prompt)

    def test_unknown_stage_returns_the_base_prompt_unchanged(self):
        # The cascade never consults a 4th reviewer, but an unexpected stage
        # should degrade to the plain prompt rather than raise.
        self.assertEqual(classifier_prompt(TEXT_CLASSIFIER_PROMPT, 4), TEXT_CLASSIFIER_PROMPT)
        self.assertEqual(classifier_prompt(TEXT_CLASSIFIER_PROMPT, 0), TEXT_CLASSIFIER_PROMPT)

    def test_stage_context_leaves_the_text_placeholder_formattable(self):
        # call_text_openrouter formats the prompt afterwards; stage context must
        # not introduce braces of its own or that .format() call blows up.
        formatted = classifier_prompt(TEXT_CLASSIFIER_PROMPT, 1).format(text="hello")
        self.assertIn('"hello"', formatted)

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA, API_MISTRAL, API_OPENAI])
    def test_each_text_tier_is_told_which_line_of_defense_it_is(self, _avail):
        mocks = {api: MagicMock(return_value=MIDDLE_SCORE)
                 for api in (API_GEMMA, API_MISTRAL, API_OPENAI)}
        with patch.dict(_TEXT_DISPATCH, mocks):
            is_text_positive("ambiguous text")
        for stage, api in enumerate((API_GEMMA, API_MISTRAL, API_OPENAI), start=1):
            mocks[api].assert_called_once_with(
                "ambiguous text", classifier_prompt(TEXT_CLASSIFIER_PROMPT, stage))

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA, API_MISTRAL])
    def test_a_skipped_tier_does_not_consume_a_stage(self, _avail):
        # Stage is the reviewer's position among the scores that *counted*, not
        # its index in the cascade order: the decision rules key on that same
        # number, so a tier that errors must leave the next one as stage 1.
        mock_mistral = MagicMock(return_value=ALLOW_SCORE)
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: MagicMock(side_effect=Exception("boom")),
                                         API_MISTRAL: mock_mistral}):
            self.assertTrue(is_text_positive("I am happy"))
        mock_mistral.assert_called_once_with(
            "I am happy", classifier_prompt(TEXT_CLASSIFIER_PROMPT, 1))

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA, API_MISTRAL, API_OPENAI])
    def test_an_unparseable_tier_does_not_consume_a_stage(self, _avail):
        # Same rule for a tier that answers but unusably (None score): the next
        # tier inherits the stage it failed to fill.
        mock_openai = MagicMock(return_value=ALLOW_SCORE)
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: MagicMock(return_value=MIDDLE_SCORE),
                                         API_MISTRAL: MagicMock(return_value=None),
                                         API_OPENAI: mock_openai}):
            self.assertTrue(is_text_positive("ambiguous text"))
        mock_openai.assert_called_once_with(
            "ambiguous text", classifier_prompt(TEXT_CLASSIFIER_PROMPT, 2))

    @patch.dict(os.environ, _AWS_KEYS, clear=True)
    @patch(_IMAGE_AVAILABLE, return_value=[API_GEMMA, API_MISTRAL])
    @patch("user_system.classifiers.image_classifier.boto3")
    def test_each_image_tier_is_told_which_line_of_defense_it_is(self, mock_boto3, _avail):
        mock_s3 = MagicMock()
        mock_boto3.client.return_value = mock_s3
        mock_body = MagicMock()
        mock_body.read.return_value = _make_fake_image_bytes()
        mock_s3.get_object.return_value = {'Body': mock_body}

        mocks = {api: MagicMock(return_value=MIDDLE_SCORE) for api in (API_GEMMA, API_MISTRAL)}
        with patch.dict(_IMAGE_DISPATCH, mocks):
            is_image_positive("some_image.png")
        for stage, api in enumerate((API_GEMMA, API_MISTRAL), start=1):
            self.assertEqual(mocks[api].call_args[0][1],
                             classifier_prompt(IMAGE_CLASSIFIER_PROMPT, stage))

    def test_stage_context_cannot_hijack_the_answer_parser(self):
        # parse_probability_and_rule takes the LAST "score,rule" pair in a
        # reply, so a model that echoes its prompt before answering still
        # parses correctly. That only holds while the stage context itself
        # contains no such pair — otherwise an echoing model could have the
        # preamble read back as its verdict.
        for stage in (1, 2, 3):
            context = classifier_prompt("", stage)
            self.assertIsNone(parse_probability_and_rule(context)[0],
                              msg=f"Stage {stage} context parses as a score")

    def test_stage_context_never_promises_a_stronger_next_reviewer(self):
        # Cheapest-first ordering only holds for a first look. A later round is
        # reordered to put fresh tiers first, and once every tier has decided it
        # is rotated from a random start (model_chain.round_order), so stage 2
        # can be a *cheaper* tier than stage 1. Promising a better successor
        # would be false there and would bias stage 1 toward abstaining on it.
        for stage in (1, 2, 3):
            context = classifier_prompt("", stage).lower()
            for claim in ("more capable", "stronger", "better reviewer", "smarter"):
                self.assertNotIn(claim, context,
                                 msg=f"Stage {stage} context claims a better next reviewer: {claim!r}")

    def test_stage_context_never_asserts_that_a_next_reviewer_exists(self):
        # A middle score is not always an escalation: with a short cascade it is
        # the last word (an appealable rejection), and even with a full cascade
        # every remaining tier might error and leave the score standing. Whether
        # a later tier returns a usable score is unknowable when the prompt is
        # built, so stages 1 and 2 hedge ("any further reviewer") rather than
        # promising a successor they cannot guarantee.
        for stage in (1, 2):
            context = classifier_prompt("", stage)
            self.assertIn("any further reviewer", context,
                          msg=f"Stage {stage} should hedge about the next reviewer")
            for claim in ("will then look", "passes it to a final reviewer",
                          "another reviewer will"):
                self.assertNotIn(claim, context,
                                 msg=f"Stage {stage} asserts a successor exists: {claim!r}")

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA])
    def test_a_lone_tier_is_still_addressed_as_the_first_reviewer(self, _avail):
        # The lone tier really is stage 1 — its middle score ends the cascade as
        # an appealable rejection, with no second reviewer despite the prompt's
        # "up to three". The hedged wording above is what keeps that honest.
        mock_gemma = MagicMock(return_value=MIDDLE_SCORE)
        with patch.dict(_TEXT_DISPATCH, {API_GEMMA: mock_gemma}):
            result = is_text_positive("ambiguous text")
        mock_gemma.assert_called_once_with(
            "ambiguous text", classifier_prompt(TEXT_CLASSIFIER_PROMPT, 1))
        self.assertFalse(result)
        self.assertTrue(result.appealable)

    def test_final_stage_does_not_equate_hedging_with_a_confident_rejection(self):
        # A middle score at stage 3 is an APPEALABLE rejection; a reject-zone
        # score is a final one (see the cascade test below). Telling the last
        # reviewer the two come to the same thing would push genuine
        # uncertainty into false confidence and strip the author's appeal, so
        # the prompt says outright that they differ.
        prompt = classifier_prompt(TEXT_CLASSIFIER_PROMPT, 3)
        self.assertIn("not treated the same as a confident rejection", prompt)
        for claim in ("just as a confident rejection would", "rejects it just as"):
            self.assertNotIn(claim, prompt,
                             msg=f"Stage 3 flattens the appealability distinction: {claim!r}")

    @patch.dict(os.environ, {}, clear=True)
    @patch(_TEXT_AVAILABLE, return_value=[API_GEMMA, API_MISTRAL, API_OPENAI])
    def test_stage_three_middle_is_appealable_but_reject_zone_is_not(self, _avail):
        # The behaviour the stage-3 wording has to stay honest about.
        for third_score, expected_appealable in ((MIDDLE_SCORE, True), (REJECT_SCORE, False)):
            with self.subTest(third_score=third_score):
                with patch.dict(_TEXT_DISPATCH, {
                    API_GEMMA: MagicMock(return_value=MIDDLE_SCORE),
                    API_MISTRAL: MagicMock(return_value=MIDDLE_SCORE),
                    API_OPENAI: MagicMock(return_value=third_score),
                }):
                    result = is_text_positive("borderline text")
                self.assertFalse(result)
                self.assertEqual(result.appealable, expected_appealable)
