"""Changing who may see an existing post or comment (issue #650)."""
import json

from django.urls import reverse

from .test_comment_audience import CommentAudienceTestBase
from ..constants import (
    Fields,
    FOLLOW_CATEGORY_FAMILY,
    FOLLOW_CATEGORY_FOLLOWING,
    FOLLOW_CATEGORY_FRIEND,
    POST_AUDIENCES,
    POST_AUDIENCE_FAMILY,
    POST_AUDIENCE_FOLLOWING,
    POST_AUDIENCE_FRIENDS,
    POST_AUDIENCE_PUBLIC,
)
from ..visibility import audience_admits, can_view_post, visible_comments, visible_posts
from ..models import Comment, Post

# Every way a payload can fail to name an audience. None of these may fall back
# to public, which is what creating a post or comment does.
BAD_PAYLOADS = [{}, {Fields.audience: None}, {Fields.audience: ''}, {Fields.audience: 'everyone'},
                {Fields.audience: ['public']}, {Fields.audience: {}}, ['public'], 'public', None]
UNKNOWN_ID = '3f2b8c1e-5d4a-4e6f-9a7b-1c2d3e4f5a6b'


class SetAudienceTestBase(CommentAudienceTestBase):

    def _set(self, url, payload, header=None):
        return self.client.post(url, data=json.dumps(payload), content_type='application/json',
                                **(header or self.author_header))


class SetPostAudienceTests(SetAudienceTestBase):

    def setUp(self):
        super().setUp()
        self.url = self._url(self.post.post_identifier)

    def _url(self, post_identifier):
        return reverse('set_post_audience', kwargs={'post_identifier': str(post_identifier)})

    def _viewer_sees_post(self):
        self.post.refresh_from_db()
        listed = visible_posts(Post.objects.all(), self.viewer).filter(pk=self.post.pk).exists()
        self.assertEqual(listed, can_view_post(self.post, self.viewer))
        return listed

    def test_requires_a_session(self):
        response = self._set(self.url, {Fields.audience: POST_AUDIENCE_FAMILY},
                             {'HTTP_AUTHORIZATION': 'Bearer notarealtoken'})
        self.assertEqual(response.status_code, 401)

    def test_every_audience_can_be_set(self):
        for audience in sorted(POST_AUDIENCES):
            with self.subTest(audience=audience):
                response = self._set(self.url, {Fields.audience: audience})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), {Fields.audience: audience})
                self.post.refresh_from_db()
                self.assertEqual(self.post.audience, audience)

    def test_missing_or_unknown_audience_changes_nothing(self):
        Post.objects.filter(pk=self.post.pk).update(audience=POST_AUDIENCE_FAMILY)
        for payload in BAD_PAYLOADS:
            with self.subTest(payload=payload):
                self.assertEqual(self._set(self.url, payload).status_code, 400)
                self.post.refresh_from_db()
                self.assertEqual(self.post.audience, POST_AUDIENCE_FAMILY)

    def test_someone_elses_post_answers_like_a_missing_one(self):
        payload = {Fields.audience: POST_AUDIENCE_FAMILY}
        theirs = self._set(self.url, payload, self.viewer_header)
        missing = self._set(self._url(UNKNOWN_ID), payload, self.viewer_header)

        self.assertEqual(theirs.status_code, 400)
        self.assertEqual((theirs.status_code, theirs.content), (missing.status_code, missing.content))
        self.post.refresh_from_db()
        self.assertEqual(self.post.audience, POST_AUDIENCE_PUBLIC)

    def test_narrowing_and_widening_take_effect_at_once(self):
        self._label(self.author, self.viewer, FOLLOW_CATEGORY_FRIEND)
        for audience, seen in ((POST_AUDIENCE_FAMILY, False), (POST_AUDIENCE_FRIENDS, True),
                               (POST_AUDIENCE_FAMILY, False), (POST_AUDIENCE_PUBLIC, True)):
            self._set(self.url, {Fields.audience: audience})
            self.assertEqual(self._viewer_sees_post(), seen, audience)

    def test_public_share_link_stops_working_once_narrowed(self):
        share_url = reverse('get_public_post_details', kwargs={'post_identifier': str(self.post.post_identifier)})
        self.assertEqual(self.client.get(share_url).status_code, 200)
        self._set(self.url, {Fields.audience: POST_AUDIENCE_FOLLOWING})
        self.assertNotEqual(self.client.get(share_url).status_code, 200)

    def test_hidden_post_stays_hidden_when_made_public(self):
        Post.objects.filter(pk=self.post.pk).update(hidden=True, audience=POST_AUDIENCE_FAMILY)
        self.assertEqual(self._set(self.url, {Fields.audience: POST_AUDIENCE_PUBLIC}).status_code, 200)
        self.assertFalse(self._viewer_sees_post())

    def test_content_is_not_marked_edited(self):
        self._set(self.url, {Fields.audience: POST_AUDIENCE_FAMILY})
        before = (self.post.caption, self.post.edited_time, self.post.hidden)
        self.post.refresh_from_db()
        self.assertEqual((self.post.caption, self.post.edited_time, self.post.hidden), before)


class SetCommentAudienceTests(SetAudienceTestBase):

    def setUp(self):
        super().setUp()
        self.comment = self._make_comment(self.author)
        self.url = self._url(self.comment)

    def _url(self, comment, **overrides):
        return reverse('set_comment_audience', kwargs={
            'post_identifier': str(self.post.post_identifier),
            'comment_thread_identifier': str(self.thread.comment_thread_identifier),
            'comment_identifier': str(comment.comment_identifier),
            **overrides,
        })

    def _viewer_sees_comment(self):
        self.comment.refresh_from_db()
        listed = visible_comments(Comment.objects.all(), self.viewer).filter(pk=self.comment.pk).exists()
        self.assertEqual(listed, audience_admits(self.comment, self.viewer))
        return listed

    def test_requires_a_session(self):
        response = self._set(self.url, {Fields.audience: POST_AUDIENCE_FAMILY},
                             {'HTTP_AUTHORIZATION': 'Bearer notarealtoken'})
        self.assertEqual(response.status_code, 401)

    def test_every_audience_can_be_set_on_a_comment_and_a_reply(self):
        reply = self._make_comment(self.author)
        for comment in (self.comment, reply):
            for audience in sorted(POST_AUDIENCES):
                with self.subTest(audience=audience):
                    response = self._set(self._url(comment), {Fields.audience: audience})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json(), {Fields.audience: audience})
                    comment.refresh_from_db()
                    self.assertEqual(comment.audience, audience)
                    self.assertIsNone(comment.edited_time)

    def test_only_that_comment_changes(self):
        other = self._make_comment(self.author)
        self._set(self.url, {Fields.audience: POST_AUDIENCE_FAMILY})
        other.refresh_from_db()
        self.assertEqual(other.audience, POST_AUDIENCE_PUBLIC)

    def test_missing_or_unknown_audience_changes_nothing(self):
        Comment.objects.filter(pk=self.comment.pk).update(audience=POST_AUDIENCE_FAMILY)
        for payload in BAD_PAYLOADS:
            with self.subTest(payload=payload):
                self.assertEqual(self._set(self.url, payload).status_code, 400)
                self.comment.refresh_from_db()
                self.assertEqual(self.comment.audience, POST_AUDIENCE_FAMILY)

    def test_someone_elses_comment_answers_like_a_missing_one(self):
        # Even the post's author, who may delete this comment (issue #603).
        theirs = self._make_comment(self.viewer)
        payload = {Fields.audience: POST_AUDIENCE_FAMILY}
        response = self._set(self._url(theirs), payload)
        missing = self._set(self._url(theirs, comment_identifier=UNKNOWN_ID), payload)

        self.assertEqual(response.status_code, 400)
        self.assertEqual((response.status_code, response.content), (missing.status_code, missing.content))
        theirs.refresh_from_db()
        self.assertEqual(theirs.audience, POST_AUDIENCE_PUBLIC)

    def test_path_must_name_the_comments_own_thread_and_post(self):
        for field in ('post_identifier', 'comment_thread_identifier'):
            with self.subTest(field=field):
                response = self._set(self._url(self.comment, **{field: UNKNOWN_ID}),
                                     {Fields.audience: POST_AUDIENCE_FAMILY})
                self.assertEqual(response.status_code, 400)
        self.comment.refresh_from_db()
        self.assertEqual(self.comment.audience, POST_AUDIENCE_PUBLIC)

    def test_narrowing_and_widening_take_effect_at_once(self):
        self._label(self.author, self.viewer, FOLLOW_CATEGORY_FOLLOWING)
        for audience, seen in ((POST_AUDIENCE_FRIENDS, False), (POST_AUDIENCE_FOLLOWING, True),
                               (POST_AUDIENCE_FAMILY, False), (POST_AUDIENCE_PUBLIC, True)):
            self._set(self.url, {Fields.audience: audience})
            self.assertEqual(self._viewer_sees_comment(), seen, audience)
        self._set(self.url, {Fields.audience: POST_AUDIENCE_FAMILY})
        self.assertNotIn(str(self.comment.comment_identifier), self._thread_comment_ids(self.viewer_header))
        self.assertIn(str(self.comment.comment_identifier), self._thread_comment_ids(self.author_header))

    def test_allowed_when_commenting_is_off_or_the_post_is_out_of_reach(self):
        comment = self._make_comment(self.viewer)
        self._label(self.viewer, self.author, FOLLOW_CATEGORY_FAMILY)
        Post.objects.filter(pk=self.post.pk).update(comments_disabled=True, audience=POST_AUDIENCE_FAMILY)

        response = self._set(self._url(comment), {Fields.audience: POST_AUDIENCE_FAMILY}, self.viewer_header)

        self.assertEqual(response.status_code, 200)
        comment.refresh_from_db()
        self.assertEqual(comment.audience, POST_AUDIENCE_FAMILY)
