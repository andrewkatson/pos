"""Whether two image files are the same photograph (issue #651).

Used when a member swaps a post's compressed photo for the original and the
stored hash can't settle it: posts older than the hash, and photos another
device converted from HEIC slightly differently. Re-encoding, resizing and color
profiles must not matter; a crop, an edit or another photo must. This keeps
likes and comments attached to the photo they were given to. It says nothing
about whether the photo is acceptable, so it never replaces moderation.
"""
import io
import logging

from PIL import Image, ImageChops, ImageCms, ImageOps, ImageStat

logger = logging.getLogger(__name__)

# Both photos are averaged down to a grid this fine, which removes compression
# and resizing differences but still shows an edit about 2% of the photo wide.
_GRID = 64
# Decoded no larger than this, so a 50-megapixel original takes little memory.
_DECODE_SIZE = 512
# Rounding when resizing moves the proportions slightly; a crop moves them more.
_MAX_ASPECT_DIFFERENCE = 0.02
# On a 0-255 scale: the average difference, and that of the worst grid cell.
_MAX_MEAN_DIFFERENCE = 8
_MAX_CELL_DIFFERENCE = 48


def _upright_srgb(data):
    """The photo in `data` as viewers see it, small, and its true proportions."""
    image = Image.open(io.BytesIO(data))
    width, height = image.size
    if image.getexif().get(0x0112, 1) >= 5:
        width, height = height, width
    image.thumbnail((_DECODE_SIZE, _DECODE_SIZE))
    image = ImageOps.exif_transpose(image)
    profile = image.info.get('icc_profile')
    if profile:
        try:
            image = ImageCms.profileToProfile(
                image, ImageCms.ImageCmsProfile(io.BytesIO(profile)), ImageCms.createProfile('sRGB'),
                outputMode='RGB')
        except Exception:
            logger.warning("Ignoring an unusable color profile while comparing photos.", exc_info=True)
    return image.convert('RGB'), width / height


def _differences(first, second):
    """The (mean, worst cell) difference between two upright sRGB images."""
    grids = [image.resize((_GRID, _GRID), Image.Resampling.BOX) for image in (first, second)]
    difference = ImageChops.difference(*grids)
    return max(ImageStat.Stat(difference).mean), max(high for _, high in difference.getextrema())


def is_same_photo(first, second):
    """Compare two encoded images. Raises if either can't be decoded."""
    (first_image, first_aspect), (second_image, second_aspect) = _upright_srgb(first), _upright_srgb(second)
    if abs(first_aspect / second_aspect - 1) > _MAX_ASPECT_DIFFERENCE:
        return False
    mean, worst = _differences(first_image, second_image)
    return mean <= _MAX_MEAN_DIFFERENCE and worst <= _MAX_CELL_DIFFERENCE
