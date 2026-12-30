"""Swapping an existing post's photo for the uncompressed original (issue #651)."""
import io
from datetime import timedelta
from unittest.mock import MagicMock, patch

from django.core.management import call_command
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from .. import s3, tasks
from ..classifiers.classifier_constants import REASON_PHRASES
from ..classifiers.classifier_utils import API_CLAUDE, ClassificationResult
from ..constants import (
    CLASSIFICATION_MAX_ATTEMPTS, Fields, HIDDEN_REASON_CLASSIFIER, HIDDEN_REASON_CLASSIFIER_FINAL,
    HIDDEN_REASON_PENDING_CLASSIFICATION,
    IMAGE_REPLACEMENT_DIFFERENT, IMAGE_REPLACEMENT_FAILED, IMAGE_REPLACEMENT_PENDING, IMAGE_REPLACEMENT_REJECTED,
    REVIEW_STATUS_CLEARED, REVIEW_STATUS_DISMISSED, REVIEW_STATUS_ESCALATED, REVIEW_STATUS_HIDDEN,
    REVIEW_STATUS_PENDING,
)
from ..image_metadata import canonicalize_jpeg
from ..models import ModerationReview, Post, PostImageReplacement
from ..uncompressed_images import uncompressed_images_used
from ..views import get_user_with_username
from .test_parent_case import PositiveOnlySocialTestCase
from .test_photo_similarity import encode, scene
from .test_uncompressed_images import S3_CLIENT, SERVER_ONLY_KEY, sha256

BUCKET = 'https://test-bucket.s3.amazonaws.com/'
IS_IMAGE_POSITIVE = 'user_system.tasks.image_classifier_class.is_image_positive'
ALLOWED = ClassificationResult(allowed=True)


class FakeS3:
    """One bucket, in memory."""

    def __init__(self, objects):
        self.objects = dict(objects)

    def get_object(self, Bucket, Key):
        data = self.objects[Key]
        return {'ContentLength': len(data), 'Body': io.BytesIO(data)}

    def put_object(self, Bucket, Key, Body, ContentType):
        self.objects[Key] = Body


class ReplacePostImageTests(PositiveOnlySocialTestCase):

    def setUp(self):
        super().setUp()
        self.register_user_and_setup_local_fields()
        self.user = get_user_with_username(self.local_username)
        self.header = {'HTTP_AUTHORIZATION': f'Bearer {self.session_management_token}'}
        self.original = canonicalize_jpeg(encode(scene(), 97))
        self.old_key = f'{self.user.id}/old.jpeg'
        self.upload_key = f'{self.user.id}/upload.jpeg'
        self.stored_key = f'{self.user.id}/stored.jpeg'
        self.s3 = FakeS3({self.old_key: encode(scene().resize((400, 300)), 60), self.upload_key: self.original})
        self.post = self.make_post_row(image_sha256=sha256(self.original))
        self.delete_image = self.start(patch('user_system.tasks.delete_image'))
        self.start(patch(SERVER_ONLY_KEY, return_value=self.stored_key))
        self.start(patch(S3_CLIENT, side_effect=lambda *_: self.s3))
        self.start(patch('user_system.tasks.compute_blurhash', return_value='newblur'))
        self.start(patch(IS_IMAGE_POSITIVE, return_value=ALLOWED))

    def start(self, patcher):
        mock = patcher.start()
        self.addCleanup(patcher.stop)
        return mock

    def make_post_row(self, **fields):
        return self.user.post_set.create(**{
            'caption': 'hello', 'image_url': BUCKET + self.old_key, 'image_blurhash': 'oldblur', **fields})

    def replace(self, post=None, header=None, **fields):
        data = {Fields.image_url: BUCKET + self.upload_key, **fields}
        return self.client.post(reverse('replace_post_image', args=[(post or self.post).pk]), data=data,
                                content_type='application/json', **(header or self.header))

    def details(self, header=None):
        return self.client.get(reverse('get_post_details', args=[self.post.pk]), **(header or self.header)).json()

    def assertRefused(self, response, text, status=400):
        self.assertEqual(response.status_code, status, response.content)
        self.assertIn(text, response.json()['error'])
        self.assertUnchanged()

    def assertUnchanged(self):
        self.post.refresh_from_db()
        self.assertEqual((self.post.image_url, self.post.is_uncompressed, self.post.image_blurhash, self.post.hidden),
                         (BUCKET + self.old_key, False, 'oldblur', False))

    def assertDropped(self, status):
        """The post is as it was, the new photo is gone and its slot is free."""
        self.assertUnchanged()
        replacement = PostImageReplacement.objects.get(post=self.post)
        self.assertEqual((replacement.status, replacement.image_url), (status, None))
        self.delete_image.assert_called_once_with(BUCKET + self.stored_key)
        self.assertEqual(uncompressed_images_used(self.user), 0)
        self.assertEqual(self.details()[Fields.image_replacement][Fields.status], status)

    # --- a swap that goes through ----------------------------------------

    def test_original_takes_the_place_of_the_compressed_photo(self):
        self.post.postlike_set.create(user=self.user)
        response = self.replace(image_sha256=sha256(self.original))
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json(), {Fields.image_replacement: None})

        self.post.refresh_from_db()
        self.assertEqual(self.post.image_url, BUCKET + self.stored_key)
        self.assertEqual(self.s3.objects[self.stored_key], self.original)
        self.assertTrue(self.post.is_uncompressed)
        self.assertEqual(self.post.image_sha256, sha256(self.original))
        self.assertEqual(self.post.image_blurhash, 'newblur')
        self.assertIsNone(self.post.edited_time)
        self.assertEqual(self.post.postlike_set.count(), 1)
        self.delete_image.assert_not_called()
        self.assertEqual(uncompressed_images_used(self.user), 1)
        self.assertFalse(PostImageReplacement.objects.exists())

    def test_post_without_a_matching_hash_is_compared_by_eye(self):
        for stored_hash in (None, 'b' * 64):
            with self.subTest(stored_hash=stored_hash):
                Post.objects.filter(pk=self.post.pk).update(
                    image_sha256=stored_hash, image_url=BUCKET + self.old_key, is_uncompressed=False)
                self.assertEqual(self.replace().status_code, 202)
                self.post.refresh_from_db()
                self.assertTrue(self.post.is_uncompressed)

    def test_blurhash_is_kept_if_a_new_one_cannot_be_made(self):
        with patch('user_system.tasks.compute_blurhash', return_value=None):
            self.replace()
        self.post.refresh_from_db()
        self.assertTrue(self.post.is_uncompressed)
        self.assertEqual(self.post.image_blurhash, 'oldblur')

    # --- a swap that doesn't ----------------------------------------------

    def test_different_photo_is_dropped_before_any_model_sees_it(self):
        Post.objects.filter(pk=self.post.pk).update(image_sha256=None)
        self.s3.objects[self.upload_key] = encode(scene(2))
        with patch(IS_IMAGE_POSITIVE) as classifier:
            self.assertEqual(self.replace().status_code, 202)
        classifier.assert_not_called()
        self.assertDropped(IMAGE_REPLACEMENT_DIFFERENT)

    def test_matching_hash_is_still_moderated(self):
        rejection = ClassificationResult(allowed=False, reason_code='gore')
        with patch(IS_IMAGE_POSITIVE, return_value=rejection) as classifier:
            self.replace(image_sha256=sha256(self.original))
        self.assertEqual(classifier.call_args.args, (BUCKET + self.stored_key,))
        self.assertDropped(IMAGE_REPLACEMENT_REJECTED)
        self.assertIn(REASON_PHRASES['gore'], self.details()[Fields.image_replacement][Fields.message])

    def test_author_can_try_again_after_a_failure(self):
        with patch(IS_IMAGE_POSITIVE, return_value=ClassificationResult(allowed=False)):
            self.replace()
        self.replace()
        self.post.refresh_from_db()
        self.assertTrue(self.post.is_uncompressed)
        self.assertIsNone(self.details()[Fields.image_replacement])

    # --- while it is being checked -----------------------------------------

    def leave_pending(self):
        outage = ClassificationResult(allowed=False, provider_failure=True, consulted=[API_CLAUDE])
        with patch(IS_IMAGE_POSITIVE, return_value=outage):
            response = self.replace()
        self.delete_image.assert_not_called()
        return response

    def test_outage_leaves_it_pending_and_the_post_as_it_was(self):
        response = self.leave_pending()
        self.assertEqual(response.json()[Fields.image_replacement][Fields.status], IMAGE_REPLACEMENT_PENDING)
        self.assertUnchanged()
        self.assertEqual(self.post.classification_models_tried, [API_CLAUDE])
        self.assertEqual(uncompressed_images_used(self.user), 1)
        self.assertRefused(self.replace(), 'already being checked', status=409)

        tasks.classify_image_replacement(self.post.pk)
        self.post.refresh_from_db()
        self.assertTrue(self.post.is_uncompressed)

    def test_storage_outage_raises_so_the_job_is_retried(self):
        self.leave_pending()
        Post.objects.filter(pk=self.post.pk).update(image_sha256=None)
        self.s3 = None
        with self.assertRaises(ValueError):
            tasks.classify_image_replacement(self.post.pk)
        self.assertEqual(PostImageReplacement.objects.get().status, IMAGE_REPLACEMENT_PENDING)

    def test_running_out_of_attempts_gives_up(self):
        self.leave_pending()
        PostImageReplacement.objects.update(attempts=CLASSIFICATION_MAX_ATTEMPTS)
        with patch(IS_IMAGE_POSITIVE) as classifier:
            tasks.classify_image_replacement(self.post.pk)
        classifier.assert_not_called()
        self.assertDropped(IMAGE_REPLACEMENT_FAILED)

    def test_only_the_author_sees_the_state(self):
        self.leave_pending()
        self.assertIsNotNone(self.details()[Fields.image_replacement])
        other = self.make_user_with_prefix('viewer')
        seen = self.details({'HTTP_AUTHORIZATION': f'Bearer {other[Fields.session_management_token]}'})
        self.assertEqual(seen[Fields.post_identifier], str(self.post.pk))
        self.assertNotIn(Fields.image_replacement, seen)

    def run_while_classifying(self, action):
        """Do `action` after the checks have started but before the swap."""
        actions = [action]

        def classify(*_, **__):
            if actions:
                actions.pop()()
            return ALLOWED

        with patch(IS_IMAGE_POSITIVE, side_effect=classify):
            return self.replace()

    def test_details_never_show_the_old_photo_with_nothing_pending(self):
        """Clients take that to mean the check is over and stop asking."""
        self.leave_pending()

        def swap_after_the_post_is_read(post, viewer):
            tasks.classify_image_replacement(self.post.pk)
            return True

        with patch('user_system.views.can_view_post', side_effect=swap_after_the_post_is_read):
            details = self.details()
        self.post.refresh_from_db()
        self.assertTrue(self.post.is_uncompressed)
        self.assertFalse(details[Fields.is_uncompressed])
        self.assertEqual(details[Fields.image_replacement][Fields.status], IMAGE_REPLACEMENT_PENDING)
        details = self.details()
        self.assertTrue(details[Fields.is_uncompressed])
        self.assertIsNone(details[Fields.image_replacement])

    def test_post_hidden_during_the_check_keeps_its_photo(self):
        self.run_while_classifying(lambda: Post.objects.filter(pk=self.post.pk).update(
            hidden=True, hidden_reason=HIDDEN_REASON_CLASSIFIER))
        self.post.refresh_from_db()
        self.assertEqual((self.post.hidden, self.post.is_uncompressed), (True, False))
        self.assertEqual(PostImageReplacement.objects.get().status, IMAGE_REPLACEMENT_FAILED)
        self.delete_image.assert_called_once_with(BUCKET + self.stored_key)

    def test_post_reported_during_the_check_keeps_its_photo(self):
        self.run_while_classifying(
            lambda: ModerationReview.objects.create(post=self.post, status=REVIEW_STATUS_PENDING))
        self.assertDropped(IMAGE_REPLACEMENT_FAILED)

    def test_post_deleted_during_the_check(self):
        with patch('user_system.views.delete_image') as deleted:
            self.run_while_classifying(
                lambda: self.client.post(reverse('delete_post', args=[self.post.pk]), **self.header))
        self.assertFalse(Post.objects.filter(pk=self.post.pk).exists())
        self.assertCountEqual([call.args[0] for call in deleted.call_args_list],
                              [BUCKET + self.old_key, BUCKET + self.stored_key])

    def test_duplicate_delivery_changes_nothing(self):
        self.run_while_classifying(lambda: tasks.classify_image_replacement(self.post.pk))
        self.post.refresh_from_db()
        self.assertTrue(self.post.is_uncompressed)
        self.delete_image.assert_not_called()
        tasks.classify_image_replacement(self.post.pk)
        self.delete_image.assert_not_called()

    def test_duplicate_of_the_last_attempt_leaves_it_running(self):
        """The duplicate must not take the spent attempts as a reason to give up."""
        self.leave_pending()
        PostImageReplacement.objects.update(attempts=CLASSIFICATION_MAX_ATTEMPTS - 1)

        def duplicate(*args, **kwargs):
            with patch(IS_IMAGE_POSITIVE) as classifier:
                tasks.classify_image_replacement(self.post.pk)
            classifier.assert_not_called()
            return ALLOWED

        with patch(IS_IMAGE_POSITIVE, side_effect=duplicate):
            tasks.classify_image_replacement(self.post.pk)
        self.post.refresh_from_db()
        self.assertTrue(self.post.is_uncompressed)
        self.delete_image.assert_not_called()

    def test_claim_of_a_dead_worker_runs_out(self):
        self.leave_pending()
        now = timezone.now()
        for claimed_until, swapped in ((now + timedelta(minutes=1), False), (now - timedelta(seconds=1), True)):
            PostImageReplacement.objects.update(claimed_until=claimed_until)
            tasks.classify_image_replacement(self.post.pk)
            self.post.refresh_from_db()
            self.assertIs(self.post.is_uncompressed, swapped)

    # --- requests that are refused -----------------------------------------

    def test_someone_elses_post(self):
        other = self.make_user_with_prefix('viewer')
        user = get_user_with_username(other['username'])
        response = self.replace(header={'HTTP_AUTHORIZATION': f'Bearer {other[Fields.session_management_token]}'},
                                image_url=f'{BUCKET}{user.id}/upload.jpeg')
        self.assertRefused(response, 'by that user')

    def test_invalid_fields(self):
        for fields in ({'image_url': None}, {'image_url': 5}, {'image_url': '?x'},
                       {'image_url': BUCKET + 'someone-else/a.jpeg'},
                       {'image_url': f'https://evil.s3.amazonaws.com/{self.upload_key}'},
                       {'image_sha256': 'ABC'}, {'image_sha256': 5}):
            with self.subTest(fields=fields):
                self.assertRefused(self.replace(**fields), 'Invalid fields')

    def test_upload_that_does_not_match_its_hash(self):
        self.assertRefused(self.replace(image_sha256='c' * 64), 'did not upload correctly')

    def test_posts_that_cannot_be_swapped(self):
        for fields, text, status in (
                ({'image_url': None}, 'no photo', 400),
                ({'is_uncompressed': True}, 'already uncompressed', 400),
                ({'hidden': True, 'hidden_reason': HIDDEN_REASON_PENDING_CLASSIFICATION}, "can't be changed", 409)):
            with self.subTest(text):
                self.assertRefused(self.replace(self.make_post_row(**fields)), text, status)

    def test_reports_block_it_as_they_do_a_caption_edit(self):
        review = ModerationReview.objects.create(post=self.post)
        for status in (REVIEW_STATUS_PENDING, REVIEW_STATUS_ESCALATED, REVIEW_STATUS_HIDDEN, REVIEW_STATUS_DISMISSED):
            with self.subTest(status):
                ModerationReview.objects.filter(pk=review.pk).update(status=status)
                self.assertRefused(self.replace(), "can't be changed", 409)
        ModerationReview.objects.filter(pk=review.pk).update(status=REVIEW_STATUS_CLEARED)
        self.assertEqual(self.replace().status_code, 202)

    def test_slots_are_counted_in_one_query(self):
        """Two would miss a swap that finishes between them."""
        self.make_post_row(is_uncompressed=True)
        self.make_post_row(is_uncompressed=True, hidden=True, hidden_reason=HIDDEN_REASON_CLASSIFIER_FINAL)
        PostImageReplacement.objects.create(post=self.post, image_sha256='a' * 64)
        PostImageReplacement.objects.create(
            post=self.make_post_row(), image_sha256='a' * 64, status=IMAGE_REPLACEMENT_FAILED)
        with self.assertNumQueries(1):
            self.assertEqual(uncompressed_images_used(self.user), 2)

    def test_full_account_is_refused(self):
        self.user.uncompressed_image_limit = 1
        self.user.save()
        self.make_post_row(is_uncompressed=True)
        self.assertRefused(self.replace(), 'all 1')

    def test_pending_swap_counts_against_new_posts(self):
        self.user.uncompressed_image_limit = 1
        self.user.save()
        self.leave_pending()
        other = self.make_post_row()
        self.assertRefused(self.replace(other), 'all 1')

    # --- housekeeping -------------------------------------------------------

    def test_sweep_resumes_a_stuck_check_and_clears_old_failures(self):
        self.leave_pending()
        call_command('sweep_classifications', stdout=MagicMock())
        self.assertUnchanged()  # too recent to be stuck

        old = PostImageReplacement.objects.create(post=self.make_post_row(), status=IMAGE_REPLACEMENT_REJECTED,
                                                  image_sha256='a' * 64)
        PostImageReplacement.objects.update(updated_time=timezone.now() - timedelta(days=8))
        call_command('sweep_classifications', '--dry-run', stdout=MagicMock())
        self.assertUnchanged()
        self.assertTrue(PostImageReplacement.objects.filter(pk=old.pk).exists())
        call_command('sweep_classifications', stdout=MagicMock())
        self.post.refresh_from_db()
        self.assertTrue(self.post.is_uncompressed)
        self.assertFalse(PostImageReplacement.objects.exists())

    @override_settings(AWS_STORAGE_BUCKET_NAME='test-bucket', AWS_COMPRESSED_STORAGE_BUCKET_NAME='small-bucket')
    def cleaned_up(self):
        """The keys the orphan sweep deletes when every photo here is old."""
        stale = timezone.now() - timedelta(days=3)
        listing = [{'Key': key, 'LastModified': stale} for key in (self.stored_key, self.upload_key, self.old_key)]
        with patch('user_system.s3._s3_client', return_value=MagicMock()), \
                patch('user_system.s3.iter_bucket_objects', return_value=listing), \
                patch('user_system.s3.delete_key') as delete_key:
            call_command('cleanup_orphan_images', stdout=MagicMock())
        return [call.args[0] for call in delete_key.call_args_list]

    def test_orphan_cleanup_spares_a_pending_photo(self):
        self.leave_pending()
        self.assertEqual(self.cleaned_up(), [self.upload_key])

    def test_orphan_cleanup_spares_a_photo_swapped_in_while_it_reads(self):
        self.leave_pending()
        to_key = s3.image_url_to_key
        swapped = []

        # Called for each row of the first read, once that has fetched them all.
        def swap_after_first_read(url):
            if not swapped:
                swapped.append(True)
                tasks.classify_image_replacement(self.post.pk)
            return to_key(url)

        with patch('user_system.s3.image_url_to_key', side_effect=swap_after_first_read):
            deleted = self.cleaned_up()
        self.post.refresh_from_db()
        self.assertEqual(self.post.image_url, BUCKET + self.stored_key)
        self.assertNotIn(self.stored_key, deleted)

    def test_replaced_photo_is_only_cleaned_up_once_nothing_uses_it(self):
        """Older posts can share one upload with each other or with an avatar."""
        sharing = self.make_post_row()
        self.replace()
        self.post.refresh_from_db()
        self.assertTrue(self.post.is_uncompressed)
        self.assertEqual(self.cleaned_up(), [self.upload_key])
        sharing.delete()
        self.assertEqual(self.cleaned_up(), [self.upload_key, self.old_key])
