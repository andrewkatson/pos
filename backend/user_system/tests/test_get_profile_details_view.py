from django.contrib.auth import get_user_model
from django.urls import reverse
from .test_parent_case import PositiveOnlySocialTestCase
from ..constants import BAN_TYPE_SHADOW, Fields
from ..models import PositiveOnlySocialUser, UserBan  # Import model for setup

# Constants for this test case
invalid_session_management_token = '?'
invalid_username = '??!!'  # A malformed username
other_username = 'Barbara123'
non_existent_username = 'Charlie222'
PROFILE_BLURHASH = 'LEHV6nWB2yk8pyo0adR*.7kCMdnj'


class GetProfileDetailsTests(PositiveOnlySocialTestCase):

    def setUp(self):
        super().setUp()

        # 1. Login the main user (the one making the request)
        # This sets self.local_username and self.session_management_token
        super().register_user_and_setup_local_fields()  # Assumes login_user_setup is now just login_user

        self.valid_header = {'HTTP_AUTHORIZATION': f'Bearer {self.session_management_token}'}
        self.requesting_user = PositiveOnlySocialUser.objects.get(username=self.local_username)

        # 2. Register a second user (the one whose profile we will view)
        self.profile_username = other_username
        super().make_user(self.profile_username)
        self.profile_user = PositiveOnlySocialUser.objects.get(username=self.profile_username)

    def test_invalid_session_management_token_returns_bad_response(self):
        """
        Tests that @api_login_required rejects an invalid token.
        """
        url = reverse('get_profile_details', kwargs={'username': self.profile_username})
        invalid_header = {'HTTP_AUTHORIZATION': f'Bearer {invalid_session_management_token}'}

        response = self.client.get(url, **invalid_header)

        self.assertEqual(response.status_code, 401)  # 401 Unauthorized

    def test_invalid_username_pattern_returns_bad_response(self):
        """
        Tests that a malformed username in the URL is rejected.
        """
        url = reverse('get_profile_details', kwargs={'username': invalid_username})

        response = self.client.get(url, **self.valid_header)

        self.assertEqual(response.status_code, 400)  # 400 Bad Request

    def test_username_longer_than_column_is_rejected_as_invalid(self):
        """
        No stored username can exceed the column's 150 characters, so a longer
        one is a malformed request, not a lookup that misses.
        """
        url = reverse('get_profile_details', kwargs={'username': 'a' * 151})

        response = self.client.get(url, **self.valid_header)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['error'], "Invalid username")

    def test_non_existent_username_returns_bad_response(self):
        """
        Tests that a validly formatted but non-existent username fails.
        """
        url = reverse('get_profile_details', kwargs={'username': non_existent_username})

        response = self.client.get(url, **self.valid_header)

        self.assertEqual(response.status_code, 400)  # 400 Bad Request

    def test_valid_request_for_own_profile_returns_correct_details(self):
        """
        Tests that a user can successfully request their own profile.
        """
        url = reverse('get_profile_details', kwargs={'username': self.local_username})

        response = self.client.get(url, **self.valid_header)

        self.assertEqual(response.status_code, 200)

        data = response.json()

        # Check that all default values are correct
        self.assertEqual(data[Fields.username], self.local_username)
        self.assertEqual(data[Fields.post_count], 0)
        self.assertEqual(data[Fields.follower_count], 0)
        self.assertEqual(data[Fields.following_count], 0)
        self.assertEqual(data[Fields.is_following], False)  # Can't follow self
        self.assertFalse(data[Fields.identity_is_verified])
        self.assertFalse(data[Fields.is_adult])
        self.assertEqual(data[Fields.bio], "")  # No bio set yet

    def test_valid_request_for_other_user_returns_correct_default_details(self):
        """
        Tests the "happy path" for default values (not following).
        """
        url = reverse('get_profile_details', kwargs={'username': self.profile_username})

        response = self.client.get(url, **self.valid_header)

        self.assertEqual(response.status_code, 200)

        data = response.json()

        # Check that all default values are correct for the *other user*
        self.assertEqual(data[Fields.username], self.profile_username)
        self.assertEqual(data[Fields.post_count], 0)
        self.assertEqual(data[Fields.follower_count], 0)
        self.assertEqual(data[Fields.following_count], 0)
        self.assertEqual(data[Fields.is_following], False)  # Not followed yet

    def test_is_following_is_true_when_following(self):
        """
        Tests that the 'is_following' flag is correctly set to True.
        """
        # 1. Create the follow relationship
        self.requesting_user.following.add(self.profile_user)

        url = reverse('get_profile_details', kwargs={'username': self.profile_username})

        # 2. Make the request
        response = self.client.get(url, **self.valid_header)

        # 3. Check the response
        self.assertEqual(response.status_code, 200)
        data = response.json()

        # 4. Verify the 'is_following' flag is now true
        self.assertEqual(data[Fields.username], self.profile_username)
        self.assertEqual(data[Fields.follower_count], 1)  # The profile user now has 1 follower
        self.assertEqual(data[Fields.is_following], True)

    def test_follower_count_excludes_shadow_banned_and_cross_band(self):
        """The follower count must agree with the filtered follower list (issue
        #398): a shadow-banned or cross-age-band follower is hidden from the list,
        so it must not inflate the count either. Viewing own profile here, so the
        requester's age band is the filter — matching get_followers."""
        normal = PositiveOnlySocialUser.objects.get(
            username=self.make_user_with_prefix('normie')[Fields.username])
        shadow = PositiveOnlySocialUser.objects.get(
            username=self.make_user_with_prefix('shady')[Fields.username])
        minor = PositiveOnlySocialUser.objects.get(
            username=self.make_user_with_prefix('minorx')[Fields.username])
        for follower in (normal, shadow, minor):
            follower.following.add(self.requesting_user)
        # Hide two of the three: one shadow-banned, one in the other age band.
        UserBan.objects.create(user=shadow, ban_type=BAN_TYPE_SHADOW)
        get_user_model().objects.filter(pk=minor.pk).update(
            identity_is_verified=True, is_adult=False)

        url = reverse('get_profile_details', kwargs={'username': self.local_username})
        response = self.client.get(url, **self.valid_header)

        self.assertEqual(response.status_code, 200)
        # Only the normal, same-band follower is counted — not 3.
        self.assertEqual(response.json()[Fields.follower_count], 1)

    def test_is_blocked_is_true_when_blocked(self):
        """
        Tests that the 'is_blocked' flag is correctly set to True when a user is blocked.
        """
        # 1. Block the profile user
        self.requesting_user.blocked.add(self.profile_user)

        # 2. Get profile
        url = reverse('get_profile_details', kwargs={'username': self.profile_username})
        response = self.client.get(url, **self.valid_header)

        # 3. Verify 'is_blocked' is true
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data['is_blocked'])

    def test_profile_details_hidden_when_blocked_by(self):
        """
        Tests that the details of a profile are hidden when a user is blocked by other user.
        """
        # 1. Profile user blocks requesting user (and has a bio set)
        self.profile_user.bio = "Hello from the blocker"
        self.profile_user.mood = "Sunny"
        self.profile_user.save(update_fields=['bio', 'mood'])
        self.profile_user.blocked.add(self.requesting_user)

        # 2. Get profile
        url = reverse('get_profile_details', kwargs={'username': self.profile_username})
        response = self.client.get(url, **self.valid_header)

        # 3. Verify stats and bio are hidden (0 / empty)
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data[Fields.post_count], 0)
        self.assertEqual(data[Fields.follower_count], 0)
        self.assertEqual(data[Fields.following_count], 0)
        # A blocked requester cannot read the blocker's bio either (#380).
        self.assertEqual(data[Fields.bio], "")
        # ...nor their mood (#628).
        self.assertEqual(data[Fields.mood], "")

    def test_profile_details_include_avatar_blurhash(self):
        """The header avatar's BlurHash (issue #460) is served with its URLs so
        the clients can blur it in while the photo loads."""
        avatar = f'https://test-bucket.s3.amazonaws.com/{self.profile_user.id}/avatar.jpeg'
        PositiveOnlySocialUser.objects.filter(pk=self.profile_user.pk).update(
            profile_image_url=avatar, profile_image_blurhash=PROFILE_BLURHASH)

        url = reverse('get_profile_details', kwargs={'username': self.profile_username})
        data = self.client.get(url, **self.valid_header).json()

        self.assertEqual(data[Fields.profile_image_blurhash], PROFILE_BLURHASH)

    def test_avatar_blurhash_hidden_when_blocked_by(self):
        """A requester the profile has blocked gets no hash either — a blurred
        preview of the avatar they were denied would leak it back."""
        avatar = f'https://test-bucket.s3.amazonaws.com/{self.profile_user.id}/avatar.jpeg'
        PositiveOnlySocialUser.objects.filter(pk=self.profile_user.pk).update(
            profile_image_url=avatar, profile_image_blurhash=PROFILE_BLURHASH)
        self.profile_user.blocked.add(self.requesting_user)

        url = reverse('get_profile_details', kwargs={'username': self.profile_username})
        data = self.client.get(url, **self.valid_header).json()

        self.assertIsNone(data[Fields.profile_image_url])
        self.assertIsNone(data[Fields.profile_image_blurhash])

    def test_avatar_blurhash_is_null_without_a_photo(self):
        url = reverse('get_profile_details', kwargs={'username': self.profile_username})
        data = self.client.get(url, **self.valid_header).json()

        self.assertIsNone(data[Fields.profile_image_blurhash])
