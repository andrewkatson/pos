import os
from unittest.mock import patch

from django.urls import reverse

from .test_parent_case import PositiveOnlySocialTestCase
from ..constants import Fields, MOOD_PRESETS
from ..models import PositiveOnlySocialUser
from ..views import get_user_with_username


def _set_mood(user, mood):
    PositiveOnlySocialUser.objects.filter(pk=user.pk).update(mood=mood)


@patch.dict(os.environ, {"TESTING": "True"}, clear=True)
class AuthorMoodSerializationTests(PositiveOnlySocialTestCase):
    """The author's mood (issue #628) rides along with author_username on every
    post and comment payload, so the clients can show it beside the name."""

    def test_profile_grid_includes_author_mood(self):
        self.make_post_and_login_user()
        author = get_user_with_username(self.local_username)
        _set_mood(author, MOOD_PRESETS[0])

        header = {'HTTP_AUTHORIZATION': f'Bearer {self.session_management_token}'}
        url = reverse('get_posts_for_user', kwargs={'username': author.username, 'batch': 0})
        data = self.client.get(url, **header).json()

        row = next(r for r in data if r[Fields.author_username] == author.username)
        self.assertEqual(row[Fields.author_mood], MOOD_PRESETS[0])

    def test_post_details_includes_author_mood(self):
        self.make_post_and_login_user()
        author = get_user_with_username(self.local_username)
        _set_mood(author, '🌈 Bright')

        header = {'HTTP_AUTHORIZATION': f'Bearer {self.session_management_token}'}
        url = reverse('get_post_details', kwargs={'post_identifier': str(self.post_identifier)})
        data = self.client.get(url, **header).json()

        self.assertEqual(data[Fields.author_mood], '🌈 Bright')

    def test_public_post_details_includes_author_mood(self):
        self.make_post_and_login_user()
        author = get_user_with_username(self.local_username)
        _set_mood(author, MOOD_PRESETS[3])

        url = reverse('get_public_post_details', kwargs={'post_identifier': str(self.post_identifier)})
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()[Fields.author_mood], MOOD_PRESETS[3])

    def test_comment_includes_author_mood(self):
        self.comment_on_post_with_users(num=3)
        commenter = get_user_with_username(self.commenter_local_username)
        _set_mood(commenter, MOOD_PRESETS[2])

        header = {'HTTP_AUTHORIZATION': f'Bearer {self.commenter_session_management_token}'}
        url = reverse('get_comments_for_thread',
                      kwargs={'comment_thread_identifier': str(self.comment_thread_identifier), 'batch': 0})
        data = self.client.get(url, **header).json()

        row = next(r for r in data if r[Fields.author_username] == commenter.username)
        self.assertEqual(row[Fields.author_mood], MOOD_PRESETS[2])

    def test_author_without_a_mood_serializes_empty_string(self):
        self.make_post_and_login_user()

        header = {'HTTP_AUTHORIZATION': f'Bearer {self.session_management_token}'}
        url = reverse('get_post_details', kwargs={'post_identifier': str(self.post_identifier)})
        data = self.client.get(url, **header).json()

        self.assertEqual(data[Fields.author_mood], '')
