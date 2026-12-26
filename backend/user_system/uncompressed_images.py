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
import uuid

from django.conf import settings
from PIL import Image

from .constants import (
    HIDDEN_REASON_CLASSIFIER_FINAL, MAX_COMPRESSED_IMAGE_BYTES,
    MAX_UNCOMPRESSED_IMAGE_BYTES, MAX_UNCOMPRESSED_IMAGE_PIXELS,
)
from .image_metadata import canonicalize_jpeg
from .s3 import UPLOAD_CONTENT_TYPE, _s3_client, image_url_to_key

logger = logging.getLogger(__name__)

_SHA256_PATTERN = re.compile(r'[0-9a-f]{64}')
_MB = 1024 * 1024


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
    as a tombstone but its image is deleted, so it holds none."""
    return user.post_set.filter(is_uncompressed=True).exclude(
        hidden_reason=HIDDEN_REASON_CLASSIFIER_FINAL).count()


def has_free_slot(user):
    return uncompressed_images_used(user) < user.uncompressed_image_limit


def _server_only_key(uploaded_key):
    """A new key beside `uploaded_key` that no upload URL was ever signed for."""
    return f"{uploaded_key.partition('/')[0]}/{uuid.uuid4()}.jpeg"


def store_verified_upload(image_url, claimed_sha256=None):
    """Check an uploaded original and store what was checked.

    Returns the URL to use for the post and the SHA-256 of what is stored there.
    That is a new object: the author's upload URL works for a few minutes more,
    so what sits at `image_url` can still be replaced after these checks. The
    upload itself is left for cleanup_orphan_images, since a retry needs it.

    The clients strip metadata before hashing and uploading. One that didn't
    must not get a photo's GPS position published, so anything left over is
    stripped here. Raises UncompressedImageError.
    """
    client = _s3_client()
    if client is None:
        raise UncompressedImageError("Could not check the uploaded photo. Please try again.", status=503)
    bucket, key = settings.AWS_STORAGE_BUCKET_NAME, image_url_to_key(image_url)
    try:
        response = client.get_object(Bucket=bucket, Key=key)
        size = response['ContentLength']
        # Never pull an oversized object into memory just to refuse it.
        data = response['Body'].read() if size <= MAX_UNCOMPRESSED_IMAGE_BYTES else None
    except Exception:
        logger.exception("Could not fetch an uncompressed upload for key=%s", key)
        raise UncompressedImageError("Could not check the uploaded photo. Please try again.", status=503)

    if data is None:
        raise UncompressedImageError(
            f"Uncompressed photos can be at most {MAX_UNCOMPRESSED_IMAGE_BYTES // _MB} MB.")
    if claimed_sha256 is not None and hashlib.sha256(data).hexdigest() != claimed_sha256:
        raise UncompressedImageError("The photo did not upload correctly. Please try again.")

    try:
        canonical = canonicalize_jpeg(data)
        # Only the header is read here, so a huge image costs nothing to refuse.
        image = Image.open(io.BytesIO(canonical))
        width, height = image.size
    except Exception:
        logger.warning("Uncompressed upload is not a readable JPEG: key=%s", key, exc_info=True)
        raise UncompressedImageError("The uploaded photo is not a valid JPEG.")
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

    stored_key = _server_only_key(key)
    try:
        client.put_object(Bucket=bucket, Key=stored_key, Body=canonical, ContentType=UPLOAD_CONTENT_TYPE)
    except Exception:
        logger.exception("Could not store the verified copy of key=%s", key)
        raise UncompressedImageError("Could not check the uploaded photo. Please try again.", status=503)
    return image_url.removesuffix(key) + stored_key, hashlib.sha256(canonical).hexdigest()


def exceeds_compressed_limit(image_url):
    """Whether an ordinary post's image is bigger than any of our clients would
    upload, i.e. an original sent without spending a slot on it.

    Fails open: this guards a storage allowance, not what gets published, so S3
    being unreachable is no reason to refuse a post.
    """
    client = _s3_client()
    if client is None:
        return False
    try:
        head = client.head_object(Bucket=settings.AWS_STORAGE_BUCKET_NAME, Key=image_url_to_key(image_url))
        return head['ContentLength'] > MAX_COMPRESSED_IMAGE_BYTES
    except Exception:
        logger.warning("Could not check the size of an uploaded image; allowing it.", exc_info=True)
        return False
