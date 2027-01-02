"""Row-lock ordering between edits, reports and moderation, on PostgreSQL.

Caption/comment edits, reports and every review transition take the content
row lock first and the review row second (moderation.lock_reviewed_content,
issue #462). SQLite ignores select_for_update, so the SQLite suites can only
pin the order of the calls; these tests run each pair of operations on two
threads — two real database connections — and check that one really waits
for the other, that neither deadlocks, and that the one that waited re-checks
what the first committed. They are skipped unless the database is PostgreSQL
(the backend workflow's PostgreSQL job runs them).
"""
from datetime import timedelta
from itertools import chain, repeat
from unittest import skipUnless
from unittest.mock import patch
import hashlib
import os
import threading
import time

from django.core import mail
from django.db import connection, transaction
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import timezone

from .software_authenticator import RP_ID, WEBSITE_ORIGIN, SoftwareAuthenticator
from .test_constants import false
from .test_parent_case import PositiveOnlySocialTransactionTestCase
from .. import moderation, tasks
from ..classifiers.classifier_utils import ClassificationResult
from ..classifiers.classifier_constants import POSITIVE_IMAGE_FILENAME, POSITIVE_TEXT
from ..constants import Fields, HIDDEN_REASON_REPORTS, INVALID_PASSKEY, REVIEW_STATUS_HIDDEN, REVIEW_STATUS_PENDING
from ..models import Comment, DeviceToken, LoginCookie, ModerationReview, Post, PostImageReplacement, Session
from ..sessions import EARLIER_LOGINS_IDENTIFIER
from ..uncompressed_images import has_free_slot

# Generous: a timeout here means a lock was never released, not a slow runner.
TIMEOUT = 15

POST_ROW_LOCK = ('FROM "user_system_post"', 'FOR NO KEY UPDATE')
COMMENT_ROW_LOCK = ('FROM "user_system_comment"', 'FOR NO KEY UPDATE')
USER_ROW_LOCK = ('FROM "user_system_positiveonlysocialuser"', 'FOR NO KEY UPDATE')
USER_ROW_FULL_LOCK = ('FROM "user_system_positiveonlysocialuser"', 'FOR UPDATE')
PASSKEY_CHALLENGE_DELETE = ('DELETE FROM "user_system_passkeychallenge"',)
SESSION_INSERT = ('INSERT INTO "user_system_session"',)
POST_UPDATE = ('UPDATE "user_system_post"',)
COMMENT_UPDATE = ('UPDATE "user_system_comment"',)
LOGIN_COOKIE_INSERT = ('INSERT INTO "user_system_logincookie"',)

edited_text = 'positive and edited #sunny'


class Actor(threading.Thread):
    """Runs `work` on its own thread, and so on its own database connection.

    With `pause_after`, the thread stops right after the first SQL statement
    containing every one of those strings has run — still inside its
    transaction, so any row lock it took stays held — until release()."""

    def __init__(self, work, pause_after=None):
        super().__init__(daemon=True)
        self.work = work
        self.pause_after = pause_after
        self.paused = threading.Event()
        self._resume = threading.Event()
        self.result = None
        self.error = None

    def _pause_hook(self, execute, sql, params, many, context):
        result = execute(sql, params, many, context)
        if self.pause_after and not self.paused.is_set() and all(s in sql for s in self.pause_after):
            self.paused.set()
            self._resume.wait(TIMEOUT)
        return result

    def run(self):
        try:
            with connection.execute_wrapper(self._pause_hook):
                self.result = self.work()
        except BaseException as e:  # surfaced by finish()
            self.error = e
        finally:
            self.paused.set()
            connection.close()

    def release(self):
        self._resume.set()

    def finish(self):
        self.release()
        self.join(TIMEOUT)
        if self.is_alive():
            raise AssertionError("actor never finished")
        if self.error is not None:
            raise self.error
        return self.result


@skipUnless(connection.vendor == 'postgresql', 'row locks are only real on PostgreSQL')
class RowLockOrderTests(PositiveOnlySocialTransactionTestCase):
    # Keeps the interest categories migration 0029 seeds across the flushes.
    serialized_rollback = True

    def setUp(self):
        # The classifiers run in TESTING mode for the whole test, on every
        # thread (so not a decorator, which would end with setUp), and opened
        # reviews stay pending: the automated re-review would otherwise race
        # the assertions from the reporting thread.
        for p in (patch.dict(os.environ, {"TESTING": "True"}, clear=True),
                  patch.object(tasks, 'enqueue_report_review')):
            p.start()
            self.addCleanup(p.stop)
        super().setUp()
        self.post, self.post_identifier = super().make_post_and_login_user()
        self.author_header = {'HTTP_AUTHORIZATION': f'Bearer {self.session_management_token}'}
        created = self._comment_on_post(self.session_management_token, self.post_identifier)
        self.thread_identifier = created[Fields.comment_thread_identifier]
        self.comment = Comment.objects.get(comment_identifier=created[Fields.comment_identifier])
        reporter = self.make_user_with_prefix(prefix='reporter')
        self.reporter_header = {'HTTP_AUTHORIZATION': f'Bearer {reporter[Fields.session_management_token]}'}
        self.post.refresh_from_db()
        self.assertFalse(self.post.hidden)

    # -- the operations, each on a fresh client --------------------------------

    def _edit_post(self, caption=edited_text):
        return Client().post(
            reverse('edit_post', kwargs={'post_identifier': str(self.post_identifier)}),
            data={Fields.caption: caption}, content_type='application/json', **self.author_header)

    def _report_post(self):
        return Client().post(
            reverse('report_post', kwargs={'post_identifier': str(self.post_identifier)}),
            data={'reason': 'not nice'}, content_type='application/json', **self.reporter_header)

    def _comment_kwargs(self):
        return {
            'post_identifier': str(self.post_identifier),
            'comment_thread_identifier': str(self.thread_identifier),
            'comment_identifier': str(self.comment.comment_identifier),
        }

    def _edit_comment(self):
        return Client().post(
            reverse('edit_comment', kwargs=self._comment_kwargs()),
            data={Fields.comment_text: edited_text}, content_type='application/json', **self.author_header)

    def _report_comment(self):
        return Client().post(
            reverse('report_comment', kwargs=self._comment_kwargs()),
            data={'reason': 'not nice'}, content_type='application/json', **self.reporter_header)

    def _open_post_review(self):
        self.assertEqual(self._report_post().status_code, 200)
        return ModerationReview.objects.get(post=self.post, status=REVIEW_STATUS_PENDING)

    # -- orchestration ---------------------------------------------------------

    def _wait_until_blocked(self, actor):
        """Wait until some connection is waiting on a lock — `actor`'s, since
        it is the only other one working."""
        deadline = time.monotonic() + TIMEOUT
        with connection.cursor() as cursor:
            while time.monotonic() < deadline:
                cursor.execute(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE datname = current_database() AND wait_event_type = 'Lock'")
                if cursor.fetchone()[0]:
                    return
                if not actor.is_alive():
                    actor.finish()
                    self.fail("the second operation finished without waiting for the first one's lock")
                time.sleep(0.02)
        self.fail("the second operation never waited on a row lock")

    def _run_second_while_first_holds_lock(self, first, pause_after, second):
        """Start `first`, hold it just after it takes the lock `pause_after`
        matches, run `second` until it is waiting on that lock, then let both
        finish. Returns both results; a deadlock surfaces as an error."""
        holder = Actor(first, pause_after)
        holder.start()
        self.assertTrue(holder.paused.wait(TIMEOUT), "first operation never took its lock")
        waiter = Actor(second)
        waiter.start()
        # Both threads are joined however this goes, so a failure never leaves
        # one querying through teardown and patch cleanup.
        try:
            try:
                self._wait_until_blocked(waiter)
            finally:
                first_result = holder.finish()
        finally:
            second_result = waiter.finish()
        return first_result, second_result

    # -- edits vs reports ------------------------------------------------------

    def test_report_waits_for_an_edit_in_flight_then_reviews_the_new_caption(self):
        edited, reported = self._run_second_while_first_holds_lock(
            self._edit_post, POST_ROW_LOCK, self._report_post)

        self.assertEqual(edited.status_code, 200)
        self.assertEqual(reported.status_code, 200)
        self.post.refresh_from_db()
        self.assertEqual(self.post.caption, edited_text)
        self.assertTrue(ModerationReview.objects.filter(post=self.post, status=REVIEW_STATUS_PENDING).exists())

    def test_edit_waits_for_a_report_in_flight_then_is_refused(self):
        original = self.post.caption

        reported, edited = self._run_second_while_first_holds_lock(
            self._report_post, POST_ROW_LOCK, self._edit_post)

        self.assertEqual(reported.status_code, 200)
        self.assertEqual(edited.status_code, 409)
        self.post.refresh_from_db()
        self.assertEqual(self.post.caption, original)
        self.assertIsNone(self.post.edited_time)

    def test_comment_edit_waits_for_a_report_in_flight_then_is_refused(self):
        original = self.comment.body

        reported, edited = self._run_second_while_first_holds_lock(
            self._report_comment, COMMENT_ROW_LOCK, self._edit_comment)

        self.assertEqual(reported.status_code, 200)
        self.assertEqual(edited.status_code, 409)
        self.comment.refresh_from_db()
        self.assertEqual(self.comment.body, original)
        self.assertTrue(ModerationReview.objects.filter(comment=self.comment, status=REVIEW_STATUS_PENDING).exists())

    def test_edit_waiting_on_a_hide_rechecks_the_committed_row(self):
        # Whatever hides the post holds its row until it commits; the edit's
        # locked `hidden=False` read then re-evaluates against the hidden row
        # and finds nothing, rather than writing over hidden content.
        def hide():
            with transaction.atomic():
                Post.objects.select_for_update(no_key=True).get(pk=self.post.pk)
                Post.objects.filter(pk=self.post.pk).update(hidden=True, hidden_reason=HIDDEN_REASON_REPORTS)

        _, edited = self._run_second_while_first_holds_lock(hide, POST_UPDATE, self._edit_post)

        self.assertEqual(edited.status_code, 409)
        self.post.refresh_from_db()
        self.assertTrue(self.post.hidden)
        self.assertNotEqual(self.post.caption, edited_text)

    def test_comment_edit_waiting_on_a_hide_rechecks_the_committed_row(self):
        # Only the comment's row is held, so the edit gets past the post and
        # author locks and waits on the comment row itself; its locked
        # `hidden=False` read then finds the hidden comment and refuses.
        def hide():
            with transaction.atomic():
                Comment.objects.select_for_update(no_key=True).get(pk=self.comment.pk)
                Comment.objects.filter(pk=self.comment.pk).update(hidden=True, hidden_reason=HIDDEN_REASON_REPORTS)

        _, edited = self._run_second_while_first_holds_lock(hide, COMMENT_UPDATE, self._edit_comment)

        self.assertEqual(edited.status_code, 409)
        self.comment.refresh_from_db()
        self.assertTrue(self.comment.hidden)
        self.assertNotEqual(self.comment.body, edited_text)

    def test_stale_categorization_waits_for_the_edit_then_discards_its_buckets(self):
        Post.objects.filter(pk=self.post.pk).update(caption='nature')

        # categorize_post reads 'nature' while the edit holds the row
        # uncommitted, then waits on its own locked `caption='nature'` read,
        # which matches nothing once the edit commits.
        edited, _ = self._run_second_while_first_holds_lock(
            lambda: self._edit_post('just some ordinary words'), POST_ROW_LOCK,
            lambda: tasks.categorize_post(str(self.post_identifier)))

        self.assertEqual(edited.status_code, 200)
        self.assertEqual(list(self.post.interest_categories.all()), [])

    # -- moderator decisions vs the automated re-review ------------------------

    def test_moderator_decision_waits_for_the_rereview_without_deadlocking(self):
        review = self._open_post_review()

        self._run_second_while_first_holds_lock(
            lambda: tasks.review_reported_content(str(review.review_identifier)), POST_ROW_LOCK,
            lambda: moderation.hide_reviewed_content(ModerationReview.objects.get(pk=review.pk)))

        review.refresh_from_db()
        self.post.refresh_from_db()
        self.assertEqual(review.status, REVIEW_STATUS_HIDDEN)
        self.assertTrue(self.post.hidden)

    def test_rereview_waits_for_the_moderator_decision_without_deadlocking(self):
        review = self._open_post_review()

        self._run_second_while_first_holds_lock(
            lambda: moderation.hide_reviewed_content(ModerationReview.objects.get(pk=review.pk)), POST_ROW_LOCK,
            lambda: tasks.review_reported_content(str(review.review_identifier)))

        # The re-review found the review already decided and left it alone.
        review.refresh_from_db()
        self.post.refresh_from_db()
        self.assertEqual(review.status, REVIEW_STATUS_HIDDEN)
        self.assertTrue(self.post.hidden)

    def test_two_posts_cannot_both_take_the_last_uncompressed_slot(self):
        """Issue #651: the second post waits for the first and then counts it."""
        author = self.post.author
        author.uncompressed_image_limit = 1
        author.save()
        image_url = f'https://test-bucket.s3.amazonaws.com/{author.pk}/{POSITIVE_IMAGE_FILENAME}'

        def share():
            return Client().post(
                reverse('make_post'),
                data={Fields.image_url: image_url, Fields.caption: POSITIVE_TEXT, Fields.uncompressed: True},
                content_type='application/json', **self.author_header)

        with patch('user_system.views.store_verified_upload', return_value=(image_url, 'a' * 64)):
            first, second = self._run_second_while_first_holds_lock(share, USER_ROW_LOCK, share)
        self.assertEqual((first.status_code, second.status_code), (201, 400))
        self.assertEqual(author.post_set.filter(is_uncompressed=True).count(), 1)

    def test_photo_swap_and_new_post_cannot_both_take_the_last_uncompressed_slot(self):
        """Issue #651: a swap waiting to be checked holds the slot already."""
        author = self.post.author
        author.uncompressed_image_limit = 1
        author.save()
        image_url = f'https://test-bucket.s3.amazonaws.com/{author.pk}/{POSITIVE_IMAGE_FILENAME}'

        def send(url_name, *args, **fields):
            return Client().post(reverse(url_name, args=args), data={Fields.image_url: image_url, **fields},
                                 content_type='application/json', **self.author_header)

        with patch('user_system.views.store_verified_upload', return_value=(image_url, 'a' * 64)), \
                patch('user_system.tasks.enqueue_image_replacement'):
            first, second = self._run_second_while_first_holds_lock(
                lambda: send('replace_post_image', self.post.pk), USER_ROW_LOCK,
                lambda: send('make_post', **{Fields.caption: POSITIVE_TEXT, Fields.uncompressed: True}))
        self.assertEqual((first.status_code, second.status_code), (202, 400))

    def test_new_post_waits_for_a_swap_to_move_its_slot(self):
        """Issue #651: the slot goes from the pending swap to the post. Counting
        halfway through must not find it in neither."""
        author = self.post.author
        author.uncompressed_image_limit = 1
        author.save()
        image_url = f'https://test-bucket.s3.amazonaws.com/{author.pk}/{POSITIVE_IMAGE_FILENAME}'
        Post.objects.filter(pk=self.post.pk).update(image_url=image_url, image_sha256='a' * 64)
        PostImageReplacement.objects.create(post=self.post, image_url=image_url + '.jpeg', image_sha256='a' * 64)

        def share():
            return Client().post(
                reverse('make_post'), content_type='application/json', **self.author_header,
                data={Fields.image_url: image_url, Fields.caption: POSITIVE_TEXT, Fields.uncompressed: True})

        # The first check is made without a lock and could see any moment; the one
        # that decides comes after it.
        with patch('user_system.views.store_verified_upload', return_value=(image_url, 'a' * 64)), \
                patch('user_system.views.has_free_slot', side_effect=chain([True], map(has_free_slot, repeat(author)))), \
                patch('user_system.tasks.image_classifier_class.is_image_positive',
                      return_value=ClassificationResult(allowed=True)), \
                patch('user_system.tasks.compute_blurhash', return_value=None), \
                patch('user_system.tasks.delete_image'):
            _, second = self._run_second_while_first_holds_lock(
                lambda: tasks.classify_image_replacement(self.post.pk), USER_ROW_LOCK, share)
        self.assertEqual(second.status_code, 400)
        self.assertEqual(author.post_set.filter(is_uncompressed=True).count(), 1)

    def _delete_during_swap(self, url_name, **kwargs):
        """Issue #651: run a delete that arrives as a swap is being saved. The
        cascade reaches the replacement before the post, the swap the reverse."""
        image_url = f'https://test-bucket.s3.amazonaws.com/{self.post.author.pk}/{POSITIVE_IMAGE_FILENAME}'
        Post.objects.filter(pk=self.post.pk).update(image_url=image_url, image_sha256='a' * 64)
        PostImageReplacement.objects.create(post=self.post, image_url=image_url + '.jpeg', image_sha256='a' * 64)
        with patch('user_system.views.delete_image') as deleted, \
                patch('user_system.tasks.image_classifier_class.is_image_positive',
                      return_value=ClassificationResult(allowed=True)), \
                patch('user_system.tasks.compute_blurhash', return_value=None):
            _, response = self._run_second_while_first_holds_lock(
                lambda: tasks.classify_image_replacement(self.post.pk), POST_ROW_LOCK,
                lambda: Client().post(reverse(url_name, kwargs=kwargs), **self.author_header))
        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(Post.objects.filter(pk=self.post.pk).exists())
        return [call.args[0] for call in deleted.call_args_list], image_url + '.jpeg'

    def test_post_delete_waits_for_a_swap_without_deadlocking(self):
        deleted, new_url = self._delete_during_swap('delete_post', post_identifier=self.post.pk)
        self.assertEqual(deleted, [new_url], "The photo just swapped in is the one to delete")

    def test_account_delete_waits_for_a_swap_without_deadlocking(self):
        self._delete_during_swap('delete_user')

    def _delete_account_during(self, url_name):
        """Likes and saves lock the author, then need the post; the delete needs
        both."""
        interacted, deleted = self._run_second_while_first_holds_lock(
            lambda: Client().post(reverse(url_name, args=[self.post.pk]), **self.reporter_header),
            USER_ROW_LOCK, lambda: Client().post(reverse('delete_user'), **self.author_header))
        self.assertEqual((interacted.status_code, deleted.status_code), (200, 200), deleted.content)
        self.assertFalse(Post.objects.filter(pk=self.post.pk).exists())

    def test_account_delete_waits_for_a_like_without_deadlocking(self):
        self._delete_account_during('like_post')

    def test_account_delete_waits_for_a_save_without_deadlocking(self):
        self._delete_account_during('save_post')

    # -- signing a device out vs its remember-me refresh (issue #699) ----------

    def _remembered_login(self):
        return self._login_user(self.local_username, self.local_password, remember_me='true')

    def _refresh(self, login):
        return Client().post(reverse('login_user_with_remember_me'), data={
            field: login[field] for field in (
                Fields.session_management_token, Fields.series_identifier, Fields.login_cookie_token)
        }, content_type='application/json')

    def _sign_out(self, login):
        identifier = Session.objects.get(
            management_token=login[Fields.session_management_token]).login_identifier
        return Client().post(reverse('sign_out_device', args=[identifier]), **self.author_header)

    def _assert_login_ended(self, login, identifier):
        self.assertFalse(Session.objects.filter(login_identifier=identifier).exists())
        self.assertFalse(LoginCookie.objects.filter(
            series_identifier=login[Fields.series_identifier]).exists())

    def test_sign_out_waits_for_a_refresh_and_ends_its_new_session_too(self):
        login = self._remembered_login()
        identifier = LoginCookie.objects.get(series_identifier=login[Fields.series_identifier]).login_identifier

        refreshed, signed_out = self._run_second_while_first_holds_lock(
            lambda: self._refresh(login), USER_ROW_LOCK, lambda: self._sign_out(login))

        self.assertEqual((refreshed.status_code, signed_out.status_code), (200, 200))
        self._assert_login_ended(login, identifier)

    def test_signing_others_out_waits_for_a_login_and_ends_all_of_it(self):
        # Without the wait it took the new cookie but not the session after it.
        logged_in, signed_out = self._run_second_while_first_holds_lock(
            self._remembered_login, LOGIN_COOKIE_INSERT,
            lambda: Client().post(reverse('sign_out_other_devices'), **self.author_header))

        self.assertEqual(signed_out.status_code, 200)
        self.assertFalse(LoginCookie.objects.filter(
            series_identifier=logged_in[Fields.series_identifier]).exists())
        self.assertFalse(Session.objects.filter(
            management_token=logged_in[Fields.session_management_token]).exists())

    def _request(self, method, view, login, data=None):
        return getattr(Client(), method)(
            reverse(view), data=data, content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {login[Fields.session_management_token]}')

    def test_push_registration_waiting_on_a_sign_out_is_refused(self):
        login = self._remembered_login()

        signed_out, registered = self._run_second_while_first_holds_lock(
            lambda: self._sign_out(login), USER_ROW_LOCK,
            lambda: self._request('post', 'register_device', login, {
                Fields.platform: 'ios', Fields.token: 'token'}))

        self.assertEqual((signed_out.status_code, registered.status_code), (200, 401))
        self.assertFalse(DeviceToken.objects.exists())

    def test_using_an_older_session_waits_for_a_sign_out_of_those_and_is_refused(self):
        login = self._remembered_login()
        Session.objects.filter(management_token=login[Fields.session_management_token]).update(
            login_identifier=None)

        signed_out, used = self._run_second_while_first_holds_lock(
            lambda: Client().post(
                reverse('sign_out_device', args=[EARLIER_LOGINS_IDENTIFIER]), **self.author_header),
            USER_ROW_LOCK, lambda: self._request('get', 'get_current_user', login))

        self.assertEqual((signed_out.status_code, used.status_code), (200, 401))
        self.assertFalse(Session.objects.filter(
            management_token=login[Fields.session_management_token]).exists())

    def test_refresh_waiting_on_a_sign_out_is_refused(self):
        login = self._remembered_login()
        identifier = LoginCookie.objects.get(series_identifier=login[Fields.series_identifier]).login_identifier

        signed_out, refreshed = self._run_second_while_first_holds_lock(
            lambda: self._sign_out(login), USER_ROW_LOCK, lambda: self._refresh(login))

        self.assertEqual((signed_out.status_code, refreshed.status_code), (200, 400))
        self._assert_login_ended(login, identifier)

    # -- passkeys vs password resets and changes (issue #694) -------------------

    def _post_json(self, view, data, **headers):
        return Client().post(reverse(view), data=data, content_type='application/json', **headers)

    def _new_passkey(self, device):
        """A passkey the author's password has approved, ready to be added."""
        options = self._post_json('passkey_registration_options', {Fields.password: self.local_password},
                                  **self.author_header)
        credential = device.create(options.json()[Fields.public_key])
        return lambda: self._post_json('register_passkey', {Fields.credential: credential}, **self.author_header)

    def _change_password(self):
        return self._post_json('change_password', {
            Fields.password: self.local_password, Fields.new_password: 'NewPassword1-'}, **self.author_header)

    def _passkey_login_and_reset(self):
        """A passkey sign-in ready to send, and a password reset for its account."""
        author, device, post = self.post.author, SoftwareAuthenticator(), self._post_json
        added = self._new_passkey(device)()
        self.assertEqual(added.status_code, 201, added.content)
        credential = device.sign_in(post('passkey_login_options', {}).json()[Fields.public_key])
        reset_token = 'a' * 64
        type(author).objects.filter(pk=author.pk).update(
            reset_token=hashlib.sha256(reset_token.encode()).hexdigest(),
            reset_token_expires=timezone.now() + timedelta(hours=1))
        return (
            lambda: post('login_user_passkey', {Fields.credential: credential, Fields.remember_me: 'true'}),
            lambda: post('reset_password', {
                Fields.username: author.username, Fields.email: author.email,
                Fields.password: 'NewPassword1-', Fields.reset_token: reset_token}),
        )

    def _assert_nothing_outlived_the_reset(self):
        author = self.post.author
        self.assertFalse(author.passkeys.exists())
        self.assertFalse(Session.objects.filter(management_user=author).exists())
        self.assertFalse(LoginCookie.objects.filter(cookie_user=author).exists())

    @override_settings(PASSKEY_RP_ID=RP_ID, PASSKEY_ORIGINS=[WEBSITE_ORIGIN], RATELIMIT_ENABLE=False)
    def test_password_reset_waits_for_a_passkey_login_then_ends_its_session(self):
        login, reset = self._passkey_login_and_reset()

        logged_in, was_reset = self._run_second_while_first_holds_lock(login, SESSION_INSERT, reset)

        self.assertEqual((logged_in.status_code, was_reset.status_code), (200, 200), logged_in.content)
        self._assert_nothing_outlived_the_reset()

    @override_settings(PASSKEY_RP_ID=RP_ID, PASSKEY_ORIGINS=[WEBSITE_ORIGIN], RATELIMIT_ENABLE=False)
    def test_passkey_login_waiting_on_a_password_reset_is_refused(self):
        login, reset = self._passkey_login_and_reset()

        was_reset, logged_in = self._run_second_while_first_holds_lock(reset, USER_ROW_FULL_LOCK, login)

        self.assertEqual(was_reset.status_code, 200, was_reset.content)
        self.assertEqual((logged_in.status_code, logged_in.json()), (400, {'error': INVALID_PASSKEY}))
        self._assert_nothing_outlived_the_reset()

    @override_settings(PASSKEY_RP_ID=RP_ID, PASSKEY_ORIGINS=[WEBSITE_ORIGIN], RATELIMIT_ENABLE=False)
    def test_password_change_waits_for_a_passkey_being_added(self):
        added, changed = self._run_second_while_first_holds_lock(
            self._new_passkey(SoftwareAuthenticator()), PASSKEY_CHALLENGE_DELETE, self._change_password)

        # The passkey was there first, and a change keeps the finished ones.
        self.assertEqual((added.status_code, changed.status_code), (201, 200), added.content)
        self.assertEqual(self.post.author.passkeys.count(), 1)

    @override_settings(PASSKEY_RP_ID=RP_ID, PASSKEY_ORIGINS=[WEBSITE_ORIGIN], RATELIMIT_ENABLE=False)
    def test_passkey_approved_with_the_old_password_is_refused_after_a_change(self):
        add = self._new_passkey(SoftwareAuthenticator())

        changed, added = self._run_second_while_first_holds_lock(self._change_password, USER_ROW_FULL_LOCK, add)

        self.assertEqual(changed.status_code, 200, changed.content)
        self.assertEqual((added.status_code, added.json()), (400, {'error': INVALID_PASSKEY}))
        self.assertFalse(self.post.author.passkeys.exists())

    # -- new-device alerts -----------------------------------------------------

    def _log_in_twice_at_once(self, known_user_agents):
        """Log in from one phone on two app versions at once; the emails sent."""
        user = self.post.author
        user.known_devices.all().delete()
        for user_agent in known_user_agents:
            user.known_devices.create(ip='127.0.0.1', user_agent=user_agent)
        mail.outbox.clear()

        def log_in(app_version):
            return lambda: Client().post(
                reverse('login_user'),
                data={'username_or_email': self.local_username, 'password': self.local_password,
                      'remember_me': false},
                content_type='application/json',
                HTTP_USER_AGENT=f'Vibes-Android/{app_version} (Android 14; Pixel 7)')

        for response in self._run_second_while_first_holds_lock(log_in('1.0'), USER_ROW_LOCK, log_in('1.1')):
            self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(user.known_devices.count(), 1)
        return mail.outbox

    def test_two_logins_at_once_from_a_new_device_send_one_email(self):
        self.assertEqual(len(self._log_in_twice_at_once([])), 1)

    def test_two_logins_at_once_take_over_an_old_record_without_an_email(self):
        self.assertEqual(len(self._log_in_twice_at_once(['okhttp/4.12.0'])), 0)
