"""Push notifications for @username mentions (issue #635)."""
from datetime import timedelta
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings
from django.utils import timezone

from .. import notifications, push, tasks
from ..classifiers.classifier_utils import ClassificationResult
from ..constants import (
    BAN_TYPE_SHADOW, FOLLOW_CATEGORY_FRIEND, HIDDEN_REASON_PENDING_CLASSIFICATION,
    MAX_MENTIONS_PER_TEXT, POST_AUDIENCE_FAMILY, POST_AUDIENCE_FRIENDS, PUSH_TYPE_NEW_MENTION,
)
from ..mentions import extract_mention_names
from ..models import NotificationPreference, UserBan, UserBlock, UserFollow, UsernameHold
from .test_activity_push import ALLOWED, SEND_PUSH, ActivityPushTestCase, _sent


class ExtractMentionNamesTests(SimpleTestCase):

    def test_finds_names_in_order_without_duplicates(self):
        self.assertEqual(extract_mention_names('@sam_1, hi (@Zoë)! @sam_1'), ['sam_1', 'Zoë'])

    def test_case_is_kept(self):
        self.assertEqual(extract_mention_names('@Sam @sam'), ['Sam', 'sam'])

    def test_emails_urls_and_bare_ats_are_not_mentions(self):
        self.assertEqual(extract_mention_names('a@example.com https://x.com/@sam @ @@sam'), [])

    def test_emails_with_punctuation_before_the_at_are_not_mentions(self):
        for text in ('sam-@example.com', 'sam+@example.co.uk', '-sam.@example.com', 'mail sam-@example.com.'):
            self.assertEqual(extract_mention_names(text), [], text)

    def test_every_character_an_email_may_have_before_the_at(self):
        for char in "!#$%&'*+-/=?^_`{|}~.":
            for text in (f'sam{char}@example.com', f'(sam.b{char}{char}@example.com)'):
                self.assertEqual(extract_mention_names(text), [], text)

    def test_punctuation_between_a_word_and_a_mention(self):
        self.assertEqual(extract_mention_names('Thanks!@sam. a=@bo, @zoe!@kim/@lee'), ['sam', 'bo', 'zoe', 'kim'])

    def test_punctuation_alone_before_the_at_is_still_a_mention(self):
        self.assertEqual(extract_mention_names('-@sam. Thanks...@zoe!'), ['sam', 'zoe'])

    def test_handles_on_other_sites_are_not_mentions(self):
        self.assertEqual(extract_mention_names('@sam@example.com @zoe'), ['zoe'])

    def test_long_punctuation_runs_around_names(self):
        run = '%' * 10000
        self.assertEqual(extract_mention_names(f'{run} a{run} a@{run} {run}@sam'), ['sam'])

    def test_empty(self):
        self.assertEqual(extract_mention_names(None), [])
        self.assertEqual(extract_mention_names(''), [])

    def test_overlong_names_are_skipped(self):
        self.assertEqual(extract_mention_names('@' + 'a' * 151 + ' @sam'), ['sam'])

    def test_capped(self):
        text = ' '.join(f'@user{i}' for i in range(MAX_MENTIONS_PER_TEXT + 5))
        self.assertEqual(len(extract_mention_names(text)), MAX_MENTIONS_PER_TEXT)


class MentionPushTestCase(ActivityPushTestCase):
    def setUp(self):
        super().setUp()
        self.tagged = self._user('tagged')
        self._set_caption('Sunny day with @tagged')

    def _set_caption(self, caption):
        self.post.caption = caption
        self.post.save()

    def _push_post(self, previous_names=()):
        notifications.push_post_mentions(str(self.post.post_identifier), previous_names)

    def _push_comment(self, comment):
        notifications.push_new_comment(str(comment.comment_identifier))

    def _turn_off_mentions(self, user):
        NotificationPreference.objects.create(
            user=user, notification_type=PUSH_TYPE_NEW_MENTION, enabled=False)


class MentionPushTypeTests(SimpleTestCase):
    def test_uses_the_activity_channel(self):
        self.assertEqual(push.android_channel_for({'type': PUSH_TYPE_NEW_MENTION}), push.ANDROID_CHANNEL_ACTIVITY)


@override_settings(FRONTEND_BASE_URL='https://smiling.social')
@patch(SEND_PUSH)
class PostMentionPushTests(MentionPushTestCase):

    def test_tagged_user_is_told(self, send_push):
        self._push_post()
        sent = _sent(send_push)
        self.assertEqual(set(sent), {('tagged', 'new_mention_other')})
        payload = sent[('tagged', 'new_mention_other')]
        post_id = str(self.post.post_identifier)
        self.assertEqual(payload['title'], 'author mentioned you in a post')
        self.assertEqual(payload['body'], 'Sunny day with @tagged')
        self.assertEqual(payload['data'], {
            'type': 'new_mention', 'post_identifier': post_id,
            'deep_link': f'https://smiling.social/post/{post_id}',
        })

    def test_source_is_the_recipients_label(self, send_push):
        self._follow(self.tagged, self.author, FOLLOW_CATEGORY_FRIEND)
        self._push_post()
        self.assertEqual(set(_sent(send_push)), {('tagged', 'new_mention_friend')})

    def test_unknown_names_other_case_and_self_are_ignored(self, send_push):
        self._set_caption('@nobody_here @TAGGED @author')
        self._push_post()
        send_push.assert_not_called()

    def test_recently_renamed_user_is_still_reached(self, send_push):
        UsernameHold.objects.create(
            username='old_name', user=self.tagged, expires=timezone.now() + timedelta(days=1))
        self._set_caption('@old_name and @tagged')
        self._push_post()
        self.assertEqual(send_push.call_count, 1)

    def test_expired_hold_is_ignored(self, send_push):
        UsernameHold.objects.create(
            username='old_name', user=self.tagged, expires=timezone.now() - timedelta(days=1))
        self._set_caption('@old_name')
        self._push_post()
        send_push.assert_not_called()

    def test_hidden_post_is_silent(self, send_push):
        self.post.hidden = True
        self.post.save()
        self._push_post()
        send_push.assert_not_called()

    def test_audience_excluding_the_tagged_user_is_silent(self, send_push):
        self.post.audience = POST_AUDIENCE_FRIENDS
        self.post.save()
        self._push_post()
        send_push.assert_not_called()

    def test_private_author_reaches_only_followers(self, send_push):
        self.author.is_private = True
        self.author.save()
        self._push_post()
        send_push.assert_not_called()
        self._follow(self.tagged, self.author)
        self._push_post()
        self.assertEqual(send_push.call_count, 1)

    def test_blocks_in_either_direction_are_silent(self, send_push):
        for blocker, blocked in ((self.tagged, self.author), (self.author, self.tagged)):
            block = UserBlock.objects.create(user_blocker=blocker, user_blocked=blocked)
            self._push_post()
            send_push.assert_not_called()
            block.delete()

    def test_shadow_banned_author_is_silent(self, send_push):
        UserBan.objects.create(user=self.author, ban_type=BAN_TYPE_SHADOW, reason='x')
        self._push_post()
        send_push.assert_not_called()

    def test_cross_age_band_is_silent(self, send_push):
        self.tagged.identity_is_verified = True
        self.tagged.is_adult = False
        self.tagged.save()
        self._push_post()
        send_push.assert_not_called()

    def test_told_once_per_post(self, send_push):
        self._push_post()
        self._push_post()
        self.assertEqual(send_push.call_count, 1)

    def test_names_from_before_an_edit_are_skipped(self, send_push):
        self._user('newcomer')
        self._set_caption('@tagged @newcomer')
        self._push_post(['tagged'])
        self.assertEqual({user for user, _ in _sent(send_push)}, {'newcomer'})

    def test_edit_from_former_to_current_username_is_silent(self, send_push):
        UsernameHold.objects.create(
            username='old_name', user=self.tagged, expires=timezone.now() + timedelta(days=1))
        self._push_post(['old_name'])
        send_push.assert_not_called()

    def test_mentions_turned_off_is_silent(self, send_push):
        self._turn_off_mentions(self.tagged)
        self._push_post()
        send_push.assert_not_called()

    def test_tagged_follower_gets_the_mention_instead_of_the_new_post(self, send_push):
        self._follow(self.tagged, self.author)
        self._follow(self._user('fan'), self.author)
        notifications.push_new_post(str(self.post.post_identifier))
        self._push_post()
        self.assertEqual(set(_sent(send_push)), {('fan', 'new_post_following'), ('tagged', 'new_mention_following')})

    def test_tag_removed_before_the_fan_out_does_not_add_a_new_post_push(self, send_push):
        self._follow(self.tagged, self.author)
        self._push_post()
        self._set_caption('Sunny day')
        notifications.push_new_post(str(self.post.post_identifier))
        self.assertEqual(set(_sent(send_push)), {('tagged', 'new_mention_following')})
        self.assertEqual(send_push.call_count, 1)

    def test_tagged_follower_with_mentions_off_gets_the_new_post(self, send_push):
        self._follow(self.tagged, self.author)
        self._turn_off_mentions(self.tagged)
        notifications.push_new_post(str(self.post.post_identifier))
        self._push_post()
        self.assertEqual(set(_sent(send_push)), {('tagged', 'new_post_following')})


@patch(SEND_PUSH)
class CommentMentionPushTests(MentionPushTestCase):

    def test_tagged_user_and_post_author_are_told(self, send_push):
        self._push_comment(self._comment(self._user('commenter'), body='Look @tagged'))
        sent = _sent(send_push)
        self.assertEqual(set(sent), {('tagged', 'new_mention_other'), ('author', 'new_comment_other')})
        self.assertEqual(sent[('tagged', 'new_mention_other')]['title'], 'commenter mentioned you in a comment')

    def test_mention_replaces_the_comment_and_reply_pushes(self, send_push):
        first = self._comment(self.tagged)
        self._push_comment(self._comment(
            self._user('replier'), thread=first.comment_thread, body='@tagged @author'))
        self.assertEqual(sorted(call.args[2] for call in send_push.call_args_list),
                         ['new_mention_other', 'new_mention_other'])

    def test_edit_job_running_first_still_replaces_the_comment_push(self, send_push):
        comment = self._comment(self._user('commenter'), body='hi @author')
        notifications.push_comment_mentions(str(comment.comment_identifier))
        self._push_comment(comment)
        self.assertEqual([call.args[2] for call in send_push.call_args_list], ['new_mention_other'])

    def test_tag_removed_before_the_comment_job_does_not_add_a_comment_push(self, send_push):
        comment = self._comment(self._user('commenter'), body='hi @author')
        notifications.push_comment_mentions(str(comment.comment_identifier))
        comment.body = 'hi'
        comment.save()
        self._push_comment(comment)
        self.assertEqual([call.args[2] for call in send_push.call_args_list], ['new_mention_other'])

    def test_mentions_off_still_gets_the_comment_push(self, send_push):
        self._turn_off_mentions(self.author)
        self._push_comment(self._comment(self._user('commenter'), body='@author'))
        self.assertEqual(set(_sent(send_push)), {('author', 'new_comment_other')})

    def test_hidden_comment_is_silent(self, send_push):
        self._push_comment(self._comment(self._user('commenter'), body='@tagged', hidden=True))
        send_push.assert_not_called()

    def test_comment_audience_excluding_the_tagged_user_is_silent(self, send_push):
        self._push_comment(self._comment(
            self._user('commenter'), body='@tagged', audience=POST_AUDIENCE_FAMILY))
        send_push.assert_not_called()

    def test_post_the_tagged_user_cannot_see_is_silent(self, send_push):
        self.author.is_private = True
        self.author.save()
        self._push_comment(self._comment(self._user('commenter'), body='@tagged'))
        self.assertEqual({user for user, _ in _sent(send_push)}, {'author'})

    def test_block_with_the_post_author_is_silent(self, send_push):
        UserBlock.objects.create(user_blocker=self.tagged, user_blocked=self.author)
        self._push_comment(self._comment(self._user('commenter'), body='@tagged'))
        self.assertEqual({user for user, _ in _sent(send_push)}, {'author'})


@patch(SEND_PUSH)
class MentionWiringTests(MentionPushTestCase):
    """Approval and edits announce mentions; rejection does not."""

    def _classify(self, text_result):
        pending = self.author.post_set.create(
            caption='hi @tagged', hidden=True, hidden_reason=HIDDEN_REASON_PENDING_CLASSIFICATION)
        with patch('user_system.tasks.text_classifier_class.is_text_positive', return_value=text_result):
            tasks.classify_post(str(pending.post_identifier))

    def test_approval_tells_the_tagged_user(self, send_push):
        self._classify(ALLOWED)
        self.assertEqual(set(_sent(send_push)), {('tagged', 'new_mention_other')})

    def test_rejection_does_not(self, send_push):
        self._classify(ClassificationResult(allowed=False, appealable=True))
        self.assertEqual({user for user, _ in _sent(send_push)}, {'author'})

    def test_edited_comment_tells_only_the_newly_tagged(self, send_push):
        self._user('newcomer')
        comment = self._comment(self._user('commenter'), body='@tagged @newcomer')
        notifications.notify_edited_comment_mentions(comment, previous_text='@tagged')
        self.assertEqual({user for user, _ in _sent(send_push)}, {'newcomer'})

    def test_edit_tagging_nobody_new_queues_nothing(self, _send_push):
        with patch.object(notifications, '_enqueue') as enqueue:
            notifications.notify_post_mentions(self.post, previous_text='@tagged hello')
        enqueue.assert_not_called()
