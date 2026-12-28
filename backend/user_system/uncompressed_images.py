"""Uncompressed post images (issue #651).

A member may keep a limited number of posts whose source image is the photo
exactly as it left the camera (minus its metadata) instead of the re-encoded
JPEG every other post stores. A slot is held for as long as the post is, and
comes back when it goes, so what one account can cost us in storage is bounded.

The hash every new image post records (`Post.image_sha256`) is taken over that
same metadata-free file. For an uncompressed post it is computed here from the
stored bytes. For any other post the server never sees the file, so it is only
the client's word: good enough to recognize the photo later, never a reason to
skip moderating it.
"""
import hashlib
import io
import logging
import re
import threading
import time
import uuid
from concurrent.futures import Future

from botocore.config import Config
from django.conf import settings
from django.db.models import Q
from PIL import Image

from .constants import (
    HIDDEN_REASON_CLASSIFIER_FINAL, IMAGE_REPLACEMENT_PENDING, MAX_COMPRESSED_IMAGE_BYTES,
    MAX_UNCOMPRESSED_IMAGE_BYTES, MAX_UNCOMPRESSED_IMAGE_PIXELS,
    REVIEW_STATUS_ESCALATED, REVIEW_STATUS_PENDING, TERMINAL_REVIEW_STATUSES,
)
from .image_metadata import canonicalize_jpeg
from .photo_similarity import is_same_photo
from .s3 import UPLOAD_CONTENT_TYPE, _s3_client, image_url_to_key

logger = logging.getLogger(__name__)

_SHA256_PATTERN = re.compile(r'[0-9a-f]{64}')
_MB = 1024 * 1024
# These calls run inside a request, and gunicorn kills a worker (one of three)
# after 30 seconds. The timeouts below only catch an S3 that goes quiet, not one
# that keeps trickling, so the request as a whole has a deadline too.
_REQUEST_S3_SECONDS = 20
_REQUEST_S3_CONFIG = Config(connect_timeout=2, read_timeout=6, retries={'total_max_attempts': 1})
_WORKER_S3_CONFIG = Config(connect_timeout=5, read_timeout=10, retries={'max_attempts': 2})
_NOT_A_JPEG = "The uploaded photo is not a valid JPEG."
_TRY_AGAIN = "Could not check the uploaded photo. Please try again."


class UncompressedImageError(Exception):
    """The upload can't be used. `str(error)` is safe to show the author."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def is_valid_sha256(value):
    """Whether `value` is a SHA-256 digest in lowercase hex."""
    return isinstance(value, str) and _SHA256_PATTERN.fullmatch(value) is not None


def uncompressed_images_used(user):
    """How many slots `user` is holding. A finally rejected post keeps its row
    as a tombstone but its image is deleted, so it holds none. An original
    waiting to replace a post's photo holds one already.

    One query, so a swap finishing meanwhile, which moves its slot from the
    replacement to the post, can't be counted as neither."""
    return user.post_set.filter(
        Q(is_uncompressed=True) & ~Q(hidden_reason=HIDDEN_REASON_CLASSIFIER_FINAL)
        | Q(image_replacement__status=IMAGE_REPLACEMENT_PENDING)).count()


def has_free_slot(user):
    return uncompressed_images_used(user) < user.uncompressed_image_limit


def photo_can_be_replaced(post):
    """Whether moderation leaves this post's photo free to be replaced. Like a
    caption edit, it isn't while the post is hidden, while a report is being
    reviewed, or once a moderator has decided about it."""
    return not post.hidden and not post.reviews.filter(
        status__in=(REVIEW_STATUS_PENDING, REVIEW_STATUS_ESCALATED, *TERMINAL_REVIEW_STATUSES)).exists()


def replacement_shows_same_photo(replacement):
    """Whether a pending original is the photo its post already shows.

    A matching hash settles it. No hash or another one doesn't mean a different
    photo (see photo_similarity), so then the pictures are compared. Raises if
    they can't be fetched or read. For the worker: S3 may take a while.
    """
    post = replacement.post
    if post.image_sha256 == replacement.image_sha256:
        return True
    client = _s3_client(_WORKER_S3_CONFIG)
    if client is None:
        raise ValueError("Missing AWS credentials for image fetch")
    current, original = (
        client.get_object(Bucket=settings.AWS_STORAGE_BUCKET_NAME, Key=image_url_to_key(url))['Body'].read()
        for url in (post.image_url, replacement.image_url))
    return is_same_photo(current, original)


def _server_only_key(uploaded_key):
    """A new key beside `uploaded_key` that no upload URL was ever signed for."""
    return f"{uploaded_key.partition('/')[0]}/{uuid.uuid4()}.jpeg"


def _request_deadline():
    return time.monotonic() + _REQUEST_S3_SECONDS


def _by(deadline, call):
    """The result of `call()`, or TimeoutError once `deadline` has passed.

    It runs in a thread because a slow transfer can't be interrupted. One that
    is given up on may still finish; an object it stores that way belongs to no
    post, so cleanup_orphan_images removes it.
    """
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    future = Future()

    def run():
        try:
            future.set_result(call())
        except BaseException as error:
            future.set_exception(error)

    # Not an executor: a worker shutting down would wait for its threads.
    threading.Thread(target=run, daemon=True).start()
    return future.result(timeout=remaining)


def _fetch_upload(client, key, max_bytes, too_large_message, deadline):
    def fetch():
        response = client.get_object(Bucket=settings.AWS_STORAGE_BUCKET_NAME, Key=key)
        # Never pull an oversized object into memory just to refuse it.
        return response['Body'].read() if response['ContentLength'] <= max_bytes else None

    try:
        data = _by(deadline, fetch)
    except Exception:
        logger.exception("Could not fetch the upload for key=%s", key)
        raise UncompressedImageError(_TRY_AGAIN, status=503)
    if data is None:
        raise UncompressedImageError(too_large_message)
    return data


def _without_metadata(data, key):
    """The clients strip metadata before uploading. One that didn't must not get
    a photo's GPS position published, so anything left over goes here, and a
    file that can't be stripped is refused."""
    try:
        return canonicalize_jpeg(data)
    except Exception:
        logger.warning("Upload is not a readable JPEG: key=%s", key, exc_info=True)
        raise UncompressedImageError(_NOT_A_JPEG)


def _store_checked_copy(client, image_url, key, data, deadline):
    """Store `data`, the checked bytes of the upload at `key`, as a new object
    and return its URL.

    The author's upload URL works for a few minutes more, so what sits at `key`
    can still be replaced after the checks. The upload itself is left for
    cleanup_orphan_images, since a retry needs it.
    """
    stored_key = _server_only_key(key)
    try:
        # Not copy_object: that raises a different S3 event from an upload, and
        # the compression Lambda has to run for this object too.
        _by(deadline, lambda: client.put_object(
            Bucket=settings.AWS_STORAGE_BUCKET_NAME, Key=stored_key, Body=data, ContentType=UPLOAD_CONTENT_TYPE))
    except Exception:
        logger.exception("Could not store the checked copy of key=%s", key)
        raise UncompressedImageError(_TRY_AGAIN, status=503)
    return image_url.removesuffix(key) + stored_key


def store_verified_upload(image_url, claimed_sha256=None):
    """Check an uploaded original and store what was checked.

    Returns the URL to use for the post and the SHA-256 of what is stored there.
    Raises UncompressedImageError.
    """
    client = _s3_client(_REQUEST_S3_CONFIG)
    if client is None:
        raise UncompressedImageError(_TRY_AGAIN, status=503)
    deadline = _request_deadline()
    key = image_url_to_key(image_url)
    data = _fetch_upload(client, key, MAX_UNCOMPRESSED_IMAGE_BYTES,
                         f"Uncompressed photos can be at most {MAX_UNCOMPRESSED_IMAGE_BYTES // _MB} MB.", deadline)
    if claimed_sha256 is not None and hashlib.sha256(data).hexdigest() != claimed_sha256:
        raise UncompressedImageError("The photo did not upload correctly. Please try again.")

    canonical = _without_metadata(data, key)
    try:
        # Only the header is read here, so a huge image costs nothing to refuse.
        image = Image.open(io.BytesIO(canonical))
        width, height = image.size
    except Exception:
        logger.warning("Uncompressed upload is not a readable JPEG: key=%s", key, exc_info=True)
        raise UncompressedImageError(_NOT_A_JPEG)
    if width * height > MAX_UNCOMPRESSED_IMAGE_PIXELS:
        raise UncompressedImageError(
            f"Uncompressed photos can be at most {MAX_UNCOMPRESSED_IMAGE_PIXELS // 1_000_000} megapixels.")
    try:
        # Damaged pixel data would fail in the classifier instead, leaving the
        # post pending and holding a slot. This reads all of it, but at 1/8
        # scale so a 50-megapixel photo doesn't take 150 MB of memory.
        image.draft(None, (max(1, width // 8), max(1, height // 8)))
        image.load()
    except Exception:
        logger.warning("Uncompressed upload has damaged pixel data: key=%s", key, exc_info=True)
        raise UncompressedImageError("The uploaded photo is damaged.")

    return _store_checked_copy(client, image_url, key, canonical, deadline), hashlib.sha256(canonical).hexdigest()


def store_compressed_upload(image_url):
    """Store an ordinary post's image where its author can't replace it, and
    return the URL to use for the post.

    Refuses one bigger than any of our clients would upload, i.e. an original
    sent without spending a slot on it. Raises UncompressedImageError.
    """
    client = _s3_client(_REQUEST_S3_CONFIG)
    if client is None:
        # Only without AWS credentials (local development and tests), when no
        # upload URL can have been signed either.
        return image_url
    deadline = _request_deadline()
    key = image_url_to_key(image_url)
    data = _fetch_upload(client, key, MAX_COMPRESSED_IMAGE_BYTES, "The photo is too large.", deadline)
    return _store_checked_copy(client, image_url, key, _without_metadata(data, key), deadline)
