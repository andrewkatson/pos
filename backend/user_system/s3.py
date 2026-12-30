import logging
import os
from urllib.parse import urlparse

import boto3
from django.conf import settings

logger = logging.getLogger(__name__)


def _redact(image_url):
    """Drop the query/fragment from a URL before logging it, so pre-signed-URL
    parameters (e.g. X-Amz-Signature) are never written to logs."""
    if not image_url:
        return image_url
    try:
        return urlparse(image_url)._replace(query='', fragment='').geturl()
    except Exception:
        return '<unparseable url>'


def _is_path_style_host(hostname):
    """Whether an S3 URL host uses path-style addressing (bucket is the first
    path segment, e.g. `s3.amazonaws.com/bucket/key`) rather than virtual-hosted
    addressing (bucket is the first host label, e.g. `bucket.s3.../key`).

    Path-style hosts (s3.amazonaws.com, s3.<region>.amazonaws.com,
    s3-<region>.amazonaws.com) carry the bucket as the first path segment. A
    virtual-hosted bucket whose own name starts with "s3-" is NOT path-style —
    there the second label is the S3 service label (e.g. "s3" in
    s3-my-bucket.s3.amazonaws.com, or "s3-accelerate" in
    s3-my-bucket.s3-accelerate.amazonaws.com) and the path is already just the
    key — so exclude any host whose second label starts with "s3". A genuine
    path-style host's second label is a region or "amazonaws", neither of which
    starts with "s3", so this is safe.
    """
    labels = hostname.split('.') if hostname else []
    first_label = labels[0] if labels else ''
    second_label = labels[1] if len(labels) > 1 else ''
    return (first_label == 's3' or first_label.startswith('s3-')) and not second_label.startswith('s3')


def strip_query_and_fragment(image_url):
    """The canonical object URL with any query and fragment removed.

    A client should send back the canonical (unsigned) object URL, but if it
    sends the presigned PUT URL instead, its signing parameters (X-Amz-*) must
    never be validated, persisted, or echoed back to clients — so strip them.
    Returns the input unchanged if it is falsy or cannot be parsed.
    """
    if not image_url:
        return image_url
    try:
        return urlparse(image_url)._replace(query='', fragment='').geturl()
    except Exception:
        return image_url


def image_url_to_key(image_url):
    """Extract the S3 object key from an uploaded image URL.

    Clients upload to `{user_id}/{uuid}.jpeg`. For path-style hosts
    (`s3[.-]region.amazonaws.com/bucket/key`) the leading bucket segment is
    stripped; for virtual-hosted hosts (`bucket.s3...amazonaws.com/key`) the
    path is already just the key. Returns '' if no key can be derived.
    """
    if not image_url:
        return ''
    parsed = urlparse(image_url)
    key = parsed.path.lstrip('/')
    if _is_path_style_host(parsed.hostname):
        _, _, key = key.partition('/')
    return key


def image_url_bucket(image_url):
    """The S3 bucket an uploaded-image URL targets, or '' if none can be derived.

    Mirrors image_url_to_key's path-style vs virtual-hosted host detection: for a
    path-style host the bucket is the first path segment; for a virtual-hosted
    host it is the host labels before the `s3`/`s3-...` service label. Only real
    `*.amazonaws.com` S3 hosts resolve to a bucket, so a look-alike host such as
    `bucket.evil.com` (or `bucket.s3.evil.com`) never masquerades as our bucket.
    """
    if not image_url:
        return ''
    parsed = urlparse(image_url)
    hostname = parsed.hostname or ''
    if not hostname.endswith('.amazonaws.com'):
        return ''
    if _is_path_style_host(hostname):
        return parsed.path.lstrip('/').split('/', 1)[0]
    labels = hostname.split('.')
    for i, label in enumerate(labels):
        if label == 's3' or label.startswith('s3-'):
            return '.'.join(labels[:i])
    return ''


def is_source_bucket_url(image_url):
    """Whether image_url targets an object in the configured source bucket
    (settings.AWS_STORAGE_BUCKET_NAME).

    Clients only ever legitimately hold an object URL our own presigned-upload
    flow minted, which lives in the source bucket. Checking the bucket — not just
    that the key is under the user's `{user_id}/` prefix — stops a client from
    pointing an uploaded-image URL at some *other* (attacker-controlled) bucket
    with a `{user_id}/...` key, which would otherwise make the classifier fetch
    arbitrary remote content and mint CloudFront/compressed URLs for objects that
    don't exist in our buckets.
    """
    bucket = settings.AWS_STORAGE_BUCKET_NAME
    return bool(bucket) and image_url_bucket(image_url) == bucket


def _s3_client(config=None):
    """A boto3 S3 client built from the backend's AWS credentials, or None if
    they are not configured (callers treat a missing client as a soft failure).
    `config` overrides botocore's defaults, which wait 60 seconds and retry."""
    aws_access_key = os.environ.get("AWS_ACCESS_KEY_ID")
    aws_secret_key = os.environ.get("AWS_SECRET_ACCESS_KEY")
    if not aws_access_key or not aws_secret_key:
        logger.error("Missing AWS credentials — cannot build an S3 client.")
        return None
    region = os.environ.get("AWS_REGION", "us-east-1")
    return boto3.client(
        's3',
        aws_access_key_id=aws_access_key,
        aws_secret_access_key=aws_secret_key,
        region_name=region,
        config=config,
    )


# Post images are always JPEG (both clients transcode before uploading), and the
# presigned URL is signed over this content type so the uploader cannot PUT
# anything else without the signature check failing.
UPLOAD_CONTENT_TYPE = "image/jpeg"

# Presigned upload URLs are single-use in practice (the client PUTs immediately
# after asking), so keep the validity window short.
UPLOAD_URL_EXPIRES_SECONDS = 300


def generate_presigned_upload(key, client=None):
    """Create a short-lived presigned PUT URL for `key` in the images bucket.

    Returns `(upload_url, image_url)` where `upload_url` is the presigned URL
    the client PUTs the JPEG bytes to, and `image_url` is the same URL with the
    signing query stripped — i.e. the canonical object URL the client should
    send back to make_post. Returns `(None, None)` if AWS credentials are not
    configured or signing fails.

    This exists so clients never hold AWS credentials: the backend picks the
    key (scoped to the authenticated user) and hands out a signature that is
    only valid for that exact key and content type (issue #310).
    """
    if client is None:
        client = _s3_client()
    if client is None:
        return None, None
    try:
        upload_url = client.generate_presigned_url(
            'put_object',
            Params={
                'Bucket': settings.AWS_STORAGE_BUCKET_NAME,
                'Key': key,
                'ContentType': UPLOAD_CONTENT_TYPE,
            },
            ExpiresIn=UPLOAD_URL_EXPIRES_SECONDS,
        )
    except Exception:
        logger.exception("Failed to generate a presigned upload URL for key=%s", key)
        return None, None
    image_url = urlparse(upload_url)._replace(query='', fragment='').geturl()
    return upload_url, image_url


def delete_key(key, client=None):
    """Best-effort delete of an object key from both buckets.

    A post's image is uploaded to the source bucket and a Lambda mirrors a
    compressed copy to the compressed bucket under the same key, so cleanup must
    remove both. S3 DeleteObject is idempotent (deleting a missing key is not an
    error), so this needs no special 404 handling. Never raises: failures are
    logged and swallowed so cleanup cannot break its caller. Callers deleting
    many keys (the sweeper) should pass a shared client.

    Note: the backend's IAM credentials need s3:DeleteObject on both
    AWS_STORAGE_BUCKET_NAME and AWS_COMPRESSED_STORAGE_BUCKET_NAME.
    """
    if not key:
        return
    if client is None:
        client = _s3_client()
    if client is None:
        return

    for bucket in (settings.AWS_STORAGE_BUCKET_NAME, settings.AWS_COMPRESSED_STORAGE_BUCKET_NAME):
        if not bucket:
            continue
        try:
            client.delete_object(Bucket=bucket, Key=key)
            logger.info("Deleted s3://%s/%s", bucket, key)
        except Exception:
            logger.exception("Failed to delete s3://%s/%s", bucket, key)


def delete_image(image_url):
    """Best-effort delete of an uploaded image (by its URL) from both buckets."""
    key = image_url_to_key(image_url)
    if not key:
        logger.warning("Could not derive an S3 key from image_url=%r; skipping delete.", _redact(image_url))
        return
    delete_key(key)


def iter_bucket_objects(bucket, client):
    """Yield each object summary ({'Key', 'LastModified', ...}) in a bucket,
    transparently paging through large listings."""
    paginator = client.get_paginator('list_objects_v2')
    for page in paginator.paginate(Bucket=bucket):
        for obj in page.get('Contents', []):
            yield obj
