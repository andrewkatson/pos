"""Uncompressed post images (issue #651)."""
import hashlib
import io
import os
import socket
import threading
import time
from unittest.mock import MagicMock, patch

from botocore.config import Config
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from PIL import Image

from .test_parent_case import PositiveOnlySocialTestCase
from .test_strip_image_metadata import exif_of, make_jpeg, pixels
from ..classifiers.classifier_constants import POSITIVE_IMAGE_FILENAME, POSITIVE_TEXT
from ..classifiers.classifier_utils import _image_to_base64_png
from ..classifiers.image_classifier import MAX_IMAGE_DIMENSION, load_image_from_url
from ..constants import (
    DEFAULT_UNCOMPRESSED_IMAGE_LIMIT, Fields, HIDDEN_REASON_CLASSIFIER, HIDDEN_REASON_CLASSIFIER_FINAL,
    MAX_COMPRESSED_IMAGE_BYTES, MAX_UNCOMPRESSED_IMAGE_BYTES,
)
from ..image_metadata import canonicalize_jpeg
from ..models import Post
from ..uncompressed_images import (
    _REQUEST_S3_CONFIG, _REQUEST_S3_SECONDS, UncompressedImageError, _server_only_key, store_compressed_upload,
)
from ..views import get_user_with_username

SERVER_ONLY_KEY = 'user_system.uncompressed_images._server_only_key'
S3_CLIENT = 'user_system.uncompressed_images._s3_client'


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def s3_holding(data, size=None):
    client = MagicMock()
    size = len(data) if size is None else size
    client.get_object.side_effect = lambda **_: {'ContentLength': size, 'Body': io.BytesIO(data)}
    return client


class UncompressedImageTests(PositiveOnlySocialTestCase):

    def setUp(self):
        super().setUp()
        self.register_user_and_setup_local_fields()
        self.user = get_user_with_username(self.local_username)
        self.header = {'HTTP_AUTHORIZATION': f'Bearer {self.session_management_token}'}
        self.image_url = f'https://test-bucket.s3.amazonaws.com/{self.user.id}/{POSITIVE_IMAGE_FILENAME}'
        self.photo = canonicalize_jpeg(make_jpeg())
        # The test classifier judges an image by its file name.
        self.stored_key = f'{self.user.id}/stored-{POSITIVE_IMAGE_FILENAME}'
        patcher = patch(SERVER_ONLY_KEY, return_value=self.stored_key)
        patcher.start()
        self.addCleanup(patcher.stop)

    def share(self, s3, **fields):
        data = {'image_url': self.image_url, 'caption': POSITIVE_TEXT, **fields}
        with patch(S3_CLIENT, return_value=s3):
            return self.client.post(reverse('make_post'), data=data, content_type='application/json', **self.header)

    def hold_slots(self, count, **fields):
        for _ in range(count):
            self.user.post_set.create(caption='x', image_url=self.image_url, is_uncompressed=True, **fields)

    def quota(self):
        return self.client.get(reverse('get_uncompressed_quota'), **self.header).json()

    def assertRefused(self, response, text, status=400):
        self.assertEqual(response.status_code, status)
        self.assertIn(text, response.json()['error'])
        self.assertFalse(Post.objects.filter(caption=POSITIVE_TEXT).exists())

    # --- posting ---------------------------------------------------------

    def test_uncompressed_post_is_marked_and_hashed(self):
        s3 = s3_holding(self.photo)
        response = self.share(s3, uncompressed=True, image_sha256=sha256(self.photo))
        self.assertEqual(response.status_code, 201)
        post = Post.objects.get(pk=response.json()[Fields.post_identifier])
        self.assertTrue(post.is_uncompressed)
        self.assertEqual(post.image_sha256, sha256(self.photo))
        # The post uses a copy the author holds no upload URL for.
        self.assertEqual(post.image_url, f'https://test-bucket.s3.amazonaws.com/{self.stored_key}')
        self.assertEqual(s3.put_object.call_args.kwargs['Key'], self.stored_key)
        self.assertEqual(s3.put_object.call_args.kwargs['Body'], self.photo)

        details = self.client.get(reverse('get_post_details', args=[post.pk]), **self.header).json()
        self.assertIs(details[Fields.is_uncompressed], True)
        self.assertNotIn(Fields.image_sha256, details)

    def test_leftover_metadata_is_stripped_and_the_clean_file_is_hashed(self):
        dirty = make_jpeg(orientation=6, make='SpyCam', trailer=b'location')
        s3 = s3_holding(dirty)
        response = self.share(s3, uncompressed=True, image_sha256=sha256(dirty))
        self.assertEqual(response.status_code, 201)
        stored = s3.put_object.call_args.kwargs['Body']
        self.assertEqual(dict(exif_of(stored)), {0x0112: 6})
        self.assertNotIn(b'location', stored)
        self.assertEqual(pixels(stored), pixels(dirty))
        self.assertEqual(Post.objects.get(pk=response.json()[Fields.post_identifier]).image_sha256, sha256(stored))

    def test_photo_that_cannot_be_stored_refuses_the_post(self):
        s3 = s3_holding(self.photo)
        s3.put_object.side_effect = RuntimeError('denied')
        self.assertRefused(self.share(s3, uncompressed=True), 'try again', status=503)

    def test_hash_mismatch_is_refused(self):
        self.assertRefused(self.share(s3_holding(self.photo), uncompressed=True, image_sha256='0' * 64),
                           'did not upload correctly')

    def test_oversized_original_is_refused_without_reading_it(self):
        body = MagicMock()
        s3 = MagicMock()
        s3.get_object.return_value = {'ContentLength': MAX_UNCOMPRESSED_IMAGE_BYTES + 1, 'Body': body}
        self.assertRefused(self.share(s3, uncompressed=True), '25 MB')
        body.read.assert_not_called()

    def test_too_many_pixels_is_refused(self):
        with patch('user_system.uncompressed_images.MAX_UNCOMPRESSED_IMAGE_PIXELS', 31):
            self.assertRefused(self.share(s3_holding(self.photo), uncompressed=True), 'megapixels')

    def test_non_jpeg_is_refused(self):
        self.assertRefused(self.share(s3_holding(b'not a jpeg'), uncompressed=True), 'not a valid JPEG')

    def test_damaged_pixel_data_is_refused(self):
        """The header is fine, so only decoding the photo finds this."""
        photo = canonicalize_jpeg(make_jpeg())
        # Point the first component at a quantization table that isn't there.
        frame = photo.index(b'\xff\xc0')
        damaged = photo[:frame + 12] + b'\x03' + photo[frame + 13:]
        self.assertEqual(Image.open(io.BytesIO(damaged)).size, Image.open(io.BytesIO(photo)).size)
        self.assertRefused(self.share(s3_holding(damaged), uncompressed=True), 'damaged')
        self.assertEqual(self.share(s3_holding(photo), uncompressed=True).status_code, 201)

    def test_unreachable_storage_refuses_an_uncompressed_post(self):
        self.assertRefused(self.share(None, uncompressed=True), 'try again', status=503)

    def test_invalid_fields(self):
        for fields in ({'uncompressed': 'yes'}, {'image_sha256': 'ABC'}, {'image_sha256': 5},
                       {'image_sha256': sha256(b'') + '\n'},
                       {'uncompressed': True, 'image_url': None},
                       {'image_sha256': sha256(b''), 'image_url': None}):
            with self.subTest(fields=fields):
                self.assertRefused(self.share(s3_holding(self.photo), **fields), 'Invalid fields')

    # --- ordinary posts --------------------------------------------------

    def test_ordinary_post_keeps_the_claimed_hash(self):
        response = self.share(s3_holding(self.photo), image_sha256='a' * 64)
        post = Post.objects.get(pk=response.json()[Fields.post_identifier])
        self.assertFalse(post.is_uncompressed)
        self.assertEqual(post.image_sha256, 'a' * 64)

    def test_ordinary_post_from_an_older_client_has_no_hash(self):
        response = self.share(s3_holding(self.photo))
        self.assertEqual(response.status_code, 201)
        self.assertIsNone(Post.objects.get(pk=response.json()[Fields.post_identifier]).image_sha256)

    def test_original_cannot_be_sent_as_an_ordinary_post(self):
        self.assertEqual(self.share(s3_holding(self.photo, size=MAX_COMPRESSED_IMAGE_BYTES)).status_code, 201)
        Post.objects.all().delete()
        self.assertRefused(self.share(s3_holding(self.photo, size=MAX_COMPRESSED_IMAGE_BYTES + 1)), 'too large')

    def test_ordinary_post_uses_a_copy_its_author_cannot_replace(self):
        s3 = s3_holding(self.photo)
        response = self.share(s3)
        self.assertEqual(response.status_code, 201)
        post = Post.objects.get(pk=response.json()[Fields.post_identifier])
        self.assertEqual(post.image_url, f'https://test-bucket.s3.amazonaws.com/{self.stored_key}')
        # Read once, so the bytes checked are the bytes stored.
        s3.get_object.assert_called_once()
        stored = s3.put_object.call_args.kwargs
        self.assertEqual((stored['Key'], stored['Body']), (self.stored_key, self.photo))

    def test_ordinary_post_loses_leftover_metadata(self):
        dirty = make_jpeg(orientation=6, make='SpyCam', trailer=b'location')
        s3 = s3_holding(dirty)
        self.assertEqual(self.share(s3).status_code, 201)
        stored = s3.put_object.call_args.kwargs['Body']
        self.assertEqual(stored, canonicalize_jpeg(dirty))
        self.assertNotIn(b'SpyCam', stored)

    def test_ordinary_post_that_cannot_be_stripped_is_refused(self):
        s3 = s3_holding(b'not a jpeg')
        self.assertRefused(self.share(s3), 'not a valid JPEG')
        s3.put_object.assert_not_called()

    def test_ordinary_post_is_refused_if_its_image_cannot_be_copied(self):
        for call in ('get_object', 'put_object'):
            with self.subTest(call=call):
                s3 = s3_holding(self.photo)
                getattr(s3, call).side_effect = RuntimeError('down')
                self.assertRefused(self.share(s3), 'try again', status=503)

    # --- slots -----------------------------------------------------------

    def test_quota_defaults(self):
        self.assertEqual(self.quota(), {
            Fields.uncompressed_images_used: 0,
            Fields.uncompressed_image_limit: DEFAULT_UNCOMPRESSED_IMAGE_LIMIT,
            Fields.max_uncompressed_image_bytes: MAX_UNCOMPRESSED_IMAGE_BYTES,
        })

    def test_full_account_is_refused_until_a_post_is_deleted(self):
        self.hold_slots(DEFAULT_UNCOMPRESSED_IMAGE_LIMIT)
        s3 = s3_holding(self.photo)
        self.assertRefused(self.share(s3, uncompressed=True), 'all 25')
        s3.get_object.assert_not_called()
        # Ordinary posts are unaffected.
        self.assertEqual(self.share(s3).status_code, 201)

        held = self.user.post_set.filter(is_uncompressed=True).first()
        self.client.post(reverse('delete_post', args=[held.pk]), **self.header)
        self.assertEqual(self.share(s3_holding(self.photo), uncompressed=True).status_code, 201)
        self.assertEqual(self.quota()[Fields.uncompressed_images_used], DEFAULT_UNCOMPRESSED_IMAGE_LIMIT)

    def test_limit_is_per_account(self):
        self.user.uncompressed_image_limit = 0
        self.user.save()
        self.assertRefused(self.share(s3_holding(self.photo), uncompressed=True), 'all 0')

    def test_slot_taken_while_the_photo_was_being_checked(self):
        """The limit is re-read once the author's row is locked."""
        self.user.uncompressed_image_limit = 1
        self.user.save()
        with patch('user_system.views.store_verified_upload',
                   side_effect=lambda url, _: self.hold_slots(1) or (url, 'a' * 64)):
            self.assertRefused(self.share(s3_holding(self.photo), uncompressed=True), 'all 1')

    def test_only_posts_that_still_have_their_image_hold_a_slot(self):
        self.hold_slots(1, hidden=True, hidden_reason=HIDDEN_REASON_CLASSIFIER)
        self.hold_slots(1, hidden=True, hidden_reason=HIDDEN_REASON_CLASSIFIER_FINAL)
        self.assertEqual(self.quota()[Fields.uncompressed_images_used], 1)


class StalledStorageTests(SimpleTestCase):

    @patch.dict(os.environ, {'AWS_ACCESS_KEY_ID': 'k', 'AWS_SECRET_ACCESS_KEY': 's'})
    def test_storage_that_never_answers_gives_up_without_retrying(self):
        with socket.create_server(('127.0.0.1', 0)) as server:
            server.settimeout(5)
            endpoint = f'http://127.0.0.1:{server.getsockname()[1]}'
            impatient = _REQUEST_S3_CONFIG.merge(Config(read_timeout=0.2))
            with patch.dict(os.environ, {'AWS_ENDPOINT_URL_S3': endpoint}), \
                    patch('user_system.uncompressed_images._REQUEST_S3_CONFIG', impatient), \
                    override_settings(AWS_STORAGE_BUCKET_NAME='test-bucket'), \
                    self.assertRaises(UncompressedImageError) as raised:
                store_compressed_upload('https://test-bucket.s3.amazonaws.com/u/a.jpeg')
            self.assertEqual(raised.exception.status, 503)
            server.accept()[0].close()
            server.settimeout(0.5)
            with self.assertRaises(TimeoutError):
                server.accept()  # no second attempt

    @patch.dict(os.environ, {'AWS_ACCESS_KEY_ID': 'k', 'AWS_SECRET_ACCESS_KEY': 's'})
    def test_download_that_keeps_trickling_is_given_up_on(self):
        """Each byte comes well within the read timeout, so only the deadline ends it."""
        stop = threading.Event()

        def trickle(server):
            connection = server.accept()[0]
            with connection:
                connection.recv(65536)
                connection.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 100000\r\n\r\n')
                while not stop.wait(0.05):
                    connection.sendall(b'x')

        with socket.create_server(('127.0.0.1', 0)) as server:
            server.settimeout(5)
            sender = threading.Thread(target=trickle, args=(server,), daemon=True)
            sender.start()
            started = time.monotonic()
            try:
                with patch.dict(os.environ, {'AWS_ENDPOINT_URL_S3': f'http://127.0.0.1:{server.getsockname()[1]}'}), \
                        patch('user_system.uncompressed_images._REQUEST_S3_SECONDS', 1), \
                        override_settings(AWS_STORAGE_BUCKET_NAME='test-bucket'), \
                        self.assertRaises(UncompressedImageError) as raised:
                    store_compressed_upload('https://test-bucket.s3.amazonaws.com/u/a.jpeg')
                elapsed = time.monotonic() - started
                self.assertTrue(sender.is_alive())  # it was still sending
            finally:
                stop.set()
                sender.join(5)
        self.assertEqual(raised.exception.status, 503)
        self.assertLess(elapsed, 5)

    def test_fetching_and_storing_share_one_deadline(self):
        s3 = s3_holding(make_jpeg())
        release = threading.Event()
        self.addCleanup(release.set)
        s3.put_object.side_effect = lambda **_: release.wait(10)
        with patch(S3_CLIENT, return_value=s3), \
                patch('user_system.uncompressed_images._REQUEST_S3_SECONDS', 0.5), \
                self.assertRaises(UncompressedImageError) as raised:
            store_compressed_upload('https://test-bucket.s3.amazonaws.com/u/a.jpeg')
        self.assertEqual(raised.exception.status, 503)

    def test_nothing_is_stored_once_the_deadline_has_passed(self):
        s3 = s3_holding(make_jpeg())

        def slow_check(data, key):
            time.sleep(0.6)
            return data

        with patch(S3_CLIENT, return_value=s3), \
                patch('user_system.uncompressed_images._REQUEST_S3_SECONDS', 0.5), \
                patch('user_system.uncompressed_images._without_metadata', slow_check), \
                self.assertRaises(UncompressedImageError):
            store_compressed_upload('https://test-bucket.s3.amazonaws.com/u/a.jpeg')
        s3.put_object.assert_not_called()

    def test_deadline_fits_the_worker_timeout(self):
        self.assertLessEqual(_REQUEST_S3_SECONDS, 25)


class ServerOnlyKeyTests(SimpleTestCase):

    def test_key_is_new_each_time_and_stays_with_the_author(self):
        first, second = _server_only_key('u1/a.jpeg'), _server_only_key('u1/a.jpeg')
        self.assertRegex(first, r'^u1/[0-9a-f-]{36}\.jpeg$')
        self.assertEqual(len({first, second, 'u1/a.jpeg'}), 3)


class UncompressedModerationTests(PositiveOnlySocialTestCase):

    @patch.dict(os.environ, {'AWS_ACCESS_KEY_ID': 'k', 'AWS_SECRET_ACCESS_KEY': 's',
                             'AWS_STORAGE_BUCKET_NAME': 'test-bucket'})
    def test_cmyk_photo_can_be_sent_to_the_model(self):
        buffer = io.BytesIO()
        Image.new('CMYK', (8, 4)).save(buffer, format='JPEG')
        with patch('user_system.classifiers.image_classifier.boto3.client',
                   return_value=s3_holding(buffer.getvalue())):
            image = load_image_from_url('https://test-bucket.s3.amazonaws.com/u/a.jpeg')
        self.assertEqual(image.mode, 'RGB')
        self.assertTrue(_image_to_base64_png(image))

    @patch.dict(os.environ, {'AWS_ACCESS_KEY_ID': 'k', 'AWS_SECRET_ACCESS_KEY': 's',
                             'AWS_STORAGE_BUCKET_NAME': 'test-bucket'})
    def test_classifier_sees_the_photo_upright(self):
        with patch('user_system.classifiers.image_classifier.boto3.client',
                   return_value=s3_holding(make_jpeg(orientation=6))):
            image = load_image_from_url('https://test-bucket.s3.amazonaws.com/u/a.jpeg')
        self.assertEqual(image.size, (4, 8))

    @patch.dict(os.environ, {'AWS_ACCESS_KEY_ID': 'k', 'AWS_SECRET_ACCESS_KEY': 's',
                             'AWS_STORAGE_BUCKET_NAME': 'test-bucket'})
    def test_huge_photo_is_scaled_down_and_still_turned_upright(self):
        exif = Image.Exif()
        exif[0x0112] = 6
        buffer = io.BytesIO()
        Image.new('RGB', (MAX_IMAGE_DIMENSION + 1000, 100)).save(buffer, format='JPEG', exif=exif)
        with patch('user_system.classifiers.image_classifier.boto3.client',
                   return_value=s3_holding(buffer.getvalue())):
            image = load_image_from_url('https://test-bucket.s3.amazonaws.com/u/a.jpeg')
        self.assertEqual(image.height, MAX_IMAGE_DIMENSION)
        self.assertLess(image.width, 100)
