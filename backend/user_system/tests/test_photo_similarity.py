"""Telling a re-encoded photo from a different one (issue #651)."""
import io

from django.test import SimpleTestCase
from PIL import Image, ImageCms, ImageDraw

from ..photo_similarity import is_same_photo


def scene(seed=0, size=(640, 480)):
    """A picture with smooth areas, edges and strong color."""
    width, height = size
    image = Image.linear_gradient('L').resize(size)
    image = Image.merge('RGB', (image, image.rotate(180), Image.new('L', size, 90 + 40 * seed)))
    draw = ImageDraw.Draw(image)
    draw.ellipse((width * (seed + 1) // 8, height // 4, width * (seed + 4) // 8, height * 3 // 4), fill=(230, 60, 20))
    draw.rectangle((width * 3 // 4, height // 8, width * 7 // 8, height // 2), fill=(20, 200, 240))
    return image


def encode(image, quality=90, **options):
    buffer = io.BytesIO()
    image.save(buffer, format='JPEG', quality=quality, **options)
    return buffer.getvalue()


class PhotoSimilarityTests(SimpleTestCase):

    def setUp(self):
        self.original = encode(scene(), 97)

    def test_recompressed_and_resized_copies_match(self):
        for width, quality in ((640, 40), (401, 60), (200, 80)):
            with self.subTest(width=width):
                copy = scene().resize((width, round(width * 480 / 640)))
                self.assertTrue(is_same_photo(encode(copy, quality), self.original))

    def test_orientation_tag_matches_an_upright_copy(self):
        exif = Image.Exif()
        exif[0x0112] = 6
        sideways = encode(scene().transpose(Image.Transpose.ROTATE_90), 95, exif=exif)
        self.assertTrue(is_same_photo(self.original, sideways))

    def test_same_colors_in_another_color_space_match(self):
        """Phones save wide-gamut photos, which read wrongly without their color
        profile. Here that is an sRGB profile with red and green swapped."""
        profile = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
        swapped_profile = profile.replace(b'rXYZ', b'tmp!', 1).replace(b'gXYZ', b'rXYZ', 1).replace(b'tmp!', b'gXYZ', 1)
        red, green, blue = scene().split()
        swapped = Image.merge('RGB', (green, red, blue))
        self.assertFalse(is_same_photo(self.original, encode(swapped)))
        self.assertTrue(is_same_photo(self.original, encode(swapped, icc_profile=swapped_profile)))

    def test_unusable_color_profile_is_ignored(self):
        self.assertTrue(is_same_photo(self.original, encode(scene(), icc_profile=b'junk')))

    def test_different_photo_crop_mirror_and_edit_do_not_match(self):
        edited = scene()
        ImageDraw.Draw(edited).rectangle((300, 400, 320, 420), fill='white')
        for name, other in {
            'different': scene(2),
            'crop with the same proportions': scene().crop((32, 24, 608, 456)),
            'crop with other proportions': scene().crop((0, 0, 640, 440)),
            'mirror': scene().transpose(Image.Transpose.FLIP_LEFT_RIGHT),
            'small edit': edited,
        }.items():
            with self.subTest(name):
                self.assertFalse(is_same_photo(self.original, encode(other)))

    def test_unreadable_photo_raises(self):
        with self.assertRaises(Exception):
            is_same_photo(self.original, b'not a photo')
