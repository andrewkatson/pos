import os
import boto3
import logging
from botocore.config import Config
from PIL import Image, ImageOps
from io import BytesIO
from urllib.parse import urlparse
from .classifier_constants import (
    POSITIVE_IMAGE_FILENAME, IMAGE_CLASSIFIER_PROMPT, classifier_prompt,
)
from .classifier_utils import (
    get_available_apis, classify_with_thresholds, ClassificationResult,
    IMAGE_API_DISPATCH,
)
from . import image_prefilter
from ..utils import convert_to_bool

logger = logging.getLogger(__name__)


def _testing_mode():
    testing = os.environ.get("TESTING", False)
    return testing if isinstance(testing, bool) else convert_to_bool(testing)


# A full-size original (issue #651) as a PNG can run to 100 MB, which a provider
# refuses — leaving the post pending forever. No model looks closer than this.
MAX_IMAGE_DIMENSION = 4096


def load_image_from_url(image_url):
    """Fetch an S3-backed image URL and return it as a PIL Image.

    Extracted from is_image_positive so the same S3-URL parsing + fetch serves
    both the moderation cascade and the interest categorizer. Raises on any
    problem (missing AWS credentials, an undeterminable bucket, a failed fetch,
    unreadable bytes) — callers treat that as infrastructure failure, never a
    content verdict. Contains no probability/verdict logic of its own.
    """
    aws_access_key = os.environ.get("AWS_ACCESS_KEY_ID")
    aws_secret_key = os.environ.get("AWS_SECRET_ACCESS_KEY")
    if not aws_access_key or not aws_secret_key:
        raise ValueError("Missing AWS credentials for image fetch")

    region = os.environ.get("AWS_REGION", "us-east-1")
    logger.debug("Creating S3 client in region: %s", region)
    # Bound the S3 fetch so a slow/unreachable bucket can't hang the caller.
    s3 = boto3.client(
        's3',
        aws_access_key_id=aws_access_key,
        aws_secret_access_key=aws_secret_key,
        region_name=region,
        config=Config(connect_timeout=5, read_timeout=10, retries={'max_attempts': 2})
    )

    bucket_name = os.environ.get("AWS_STORAGE_BUCKET_NAME")
    key = image_url

    parsed = urlparse(image_url)
    logger.debug("Parsing image URL — scheme=%s netloc=%s path=%s", parsed.scheme, parsed.netloc, parsed.path)

    if parsed.scheme == 's3':
        bucket_name = parsed.netloc
        key = parsed.path.lstrip('/')
        logger.debug("s3:// URL — bucket=%s key=%s", bucket_name, key)
    elif parsed.scheme in ['http', 'https'] and 's3' in parsed.netloc:
        parts = parsed.netloc.split('.')
        # Path-style hosts (s3.amazonaws.com, s3.<region>.amazonaws.com,
        # s3-<region>.amazonaws.com) carry the bucket as the first path
        # segment. A virtual-hosted bucket whose own name starts with "s3-"
        # (e.g. s3-my-bucket.s3.amazonaws.com,
        # s3-my-bucket.s3-accelerate.amazonaws.com) is NOT path-style — there
        # the second label is the S3 endpoint label, which always starts with
        # "s3" (s3, s3-accelerate, s3-website-<region>, ...), and the path is
        # already just the key — so exclude it. In a genuine path-style host
        # the second label is a region or "amazonaws", which never starts
        # with "s3".
        is_path_style = (parts[0] == 's3' or parts[0].startswith('s3-')) and (len(parts) < 2 or not parts[1].startswith('s3'))
        if is_path_style:
            # Path-style: s3[.region].amazonaws.com/bucket/key
            # or dashed-region: s3-region.amazonaws.com/bucket/key
            path_parts = parsed.path.lstrip('/').split('/', 1)
            if not bucket_name and len(path_parts) >= 2:
                bucket_name = path_parts[0]
                key = path_parts[1]
                logger.debug("Derived bucket/key from path-style URL — bucket=%s key=%s", bucket_name, key)
            elif len(path_parts) >= 2:
                key = path_parts[1]
                logger.debug("Using env-var bucket; extracted key from path-style URL: %s", key)
        else:
            # Virtual-hosted-style: bucket.s3[.region].amazonaws.com/key
            if not bucket_name:
                bucket_name = parts[0]
                logger.debug("Derived bucket from virtual-hosted URL host: %s", bucket_name)
            else:
                logger.debug("Using env-var bucket name: %s", bucket_name)
            # Always extract key from path for virtual-hosted-style URLs
            key = parsed.path.lstrip('/')
            logger.debug("Extracted key from path: %s", key)
    else:
        logger.warning("Unrecognized URL scheme or non-S3 host — scheme=%s netloc=%s; will use key=%s as-is", parsed.scheme, parsed.netloc, key)

    if not bucket_name:
        raise ValueError(
            f"Could not determine S3 bucket name from URL={image_url} and AWS_STORAGE_BUCKET_NAME is unset")

    logger.info("Fetching image from S3 — bucket=%s key=%s", bucket_name, key)
    response = s3.get_object(Bucket=bucket_name, Key=key)
    content_length = response.get('ContentLength', 'unknown')
    content_type = response.get('ContentType', 'unknown')
    logger.debug("S3 object fetched — ContentLength=%s ContentType=%s", content_length, content_type)
    image_data = response['Body'].read()
    image = Image.open(BytesIO(image_data))
    logger.debug("PIL image opened — size=%s mode=%s", image.size, image.mode)
    # First of all, so the steps below never copy a 50-megapixel bitmap.
    image.thumbnail((MAX_IMAGE_DIMENSION, MAX_IMAGE_DIMENSION))
    # An uncompressed photo (issue #651) keeps its EXIF orientation instead of
    # having it baked in, so turn it upright: judge what viewers will see.
    image = ImageOps.exif_transpose(image)
    # It may also still be CMYK, which can't be saved as the PNG models get.
    if image.mode == 'CMYK':
        image = image.convert('RGB')
    return image


def is_image_positive(image_url, available_apis=None):
    """Returns a ClassificationResult (truthy when the image is allowed).

    `available_apis` overrides the cascade order for this call, exactly as for
    is_text_positive (issue #511); the default is the standard order.
    """
    _p = urlparse(image_url)
    logger.debug("is_image_positive called with URL: %s", _p._replace(query='', fragment='').geturl())

    if _testing_mode():
        parsed_url = urlparse(image_url)
        allowed = parsed_url.path.endswith(POSITIVE_IMAGE_FILENAME)
        logger.debug("Testing mode - path=%s endswith %s -> %s", parsed_url.path, POSITIVE_IMAGE_FILENAME, allowed)
        return ClassificationResult(allowed=allowed)

    logger.debug("Checking available AI APIs for image classification")
    available_apis = get_available_apis() if available_apis is None else list(available_apis)
    logger.info("Available APIs for image classification: %s", available_apis)

    if not available_apis:
        logger.error("No AI API keys available.")
        return ClassificationResult(allowed=False, provider_failure=True)

    try:
        image = load_image_from_url(image_url)
    except Exception:
        # The image could not even be fetched/opened (missing creds, bad URL,
        # S3 fetch failed, unreadable bytes). Infrastructure, not content: mark
        # it a provider failure so the async worker retries instead of recording
        # a rejection.
        logger.exception("Error fetching image for classification: %s", image_url)
        return ClassificationResult(allowed=False, provider_failure=True)

    try:
        # Blunt, zero-API local pre-filter (issue #393) runs before the paid
        # cascade: a confident nudity/gore hit is a final rejection, exactly
        # like the text pre-filter. It fails open (allows) when its optional
        # models are absent, so this can only ever add a rejection the cascade
        # might also have made — never fail the image on infrastructure.
        prefilter_result = image_prefilter.prefilter_image(image)
        if not prefilter_result:
            logger.info("Image rejected by local pre-filter (reason=%s); skipping AI cascade.",
                        prefilter_result.public_reason_code())
            return prefilter_result

        def call_api(api_name, stage):
            try:
                api_func = IMAGE_API_DISPATCH.get(api_name)
                if not api_func:
                    logger.error("Unsupported API name: %s", api_name)
                    return None
                logger.debug("Calling %s API for image classification (stage %d)", api_name, stage)
                score = api_func(image, classifier_prompt(IMAGE_CLASSIFIER_PROMPT, stage))
                logger.debug("%s API returned: %s", api_name, score)
                return score
            except Exception:
                logger.exception("Error calling %s API for image classification", api_name)
                return None

        logger.info("Starting image classification cascade with APIs: %s", available_apis)
        result = classify_with_thresholds(available_apis, call_api)
        logger.info("Image classification result: %s", result)
        return result

    except Exception:
        logger.exception("Error in image classifier for URL: %s", image_url)
        return ClassificationResult(allowed=False, provider_failure=True)
