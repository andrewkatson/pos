from django.test import SimpleTestCase

from ..device_identity import get_device_key, get_device_type, parse_device_id

WEBKIT = 'AppleWebKit/537.36 (KHTML, like Gecko)'


class DeviceTypeTests(SimpleTestCase):

    def test_names_the_platform(self):
        for user_agent, expected in [
            ('Vibes-Android/1.01.07 (Android 14; Pixel 7)', 'Android'),
            ('okhttp/4.12.0', 'Android'),
            (f'Mozilla/5.0 (Linux; Android 10; K) {WEBKIT} Chrome/130.0.0.0 Mobile Safari/537.36', 'Android'),
            ('Vibes-iOS/1.05.04 (iOS 18.1.0; iPhone16,2)', 'iOS'),
            # The simulator and a Mac running the iPad app have no "iPhone"/"iPad".
            ('Vibes-iOS/1.05.04 (iOS 18.1.0; arm64)', 'iOS'),
            ('Positive%20Only%20Social/8 CFNetwork/1498.700.2 Darwin/23.6.0', 'iOS'),
            ('Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Version/17.0 Safari/604.1', 'iOS'),
            (f'Mozilla/5.0 (Windows NT 10.0; Win64; x64) {WEBKIT} Chrome/130.0.0.0', 'Windows'),
            (f'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) {WEBKIT} Chrome/130.0.0.0', 'macOS'),
            (f'Mozilla/5.0 (X11; CrOS x86_64 14541.0.0) {WEBKIT} Chrome/130.0.0.0', 'ChromeOS'),
            (f'Mozilla/5.0 (X11; Linux x86_64) {WEBKIT} Chrome/130.0.0.0', 'Linux'),
            ('Microsoft-Something/1.0', 'Unknown device'),
            ('Amazon CloudFront', 'Unknown device'),
            ('', 'Unknown device'),
        ]:
            with self.subTest(user_agent=user_agent):
                self.assertEqual(get_device_type(user_agent), expected)


class DeviceKeyTests(SimpleTestCase):

    def test_versions_do_not_matter(self):
        for before, after in [
            ('Vibes-Android/1.01.07 (Android 14; Pixel 7)', 'Vibes-Android/2.0 (Android 15; Pixel 7)'),
            ('Vibes-iOS/1.05.04 (iOS 18.1.0; iPhone16,2)', 'Vibes-iOS/1.06 (iOS 26.0.1; iPhone16,2)'),
            ('okhttp/4.12.0', 'okhttp/5.1.0'),
            ('App/8 CFNetwork/1498.700.2 Darwin/23.6.0', 'App/9 CFNetwork/3826.400.120 Darwin/24.3.0'),
            (f'Mozilla/5.0 (X11; CrOS x86_64 14541.0.0) {WEBKIT} Chrome/130.0.0.0',
             f'Mozilla/5.0 (X11; CrOS x86_64 15000.1.2) {WEBKIT} Chrome/131.0.0.0'),
            ('Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:131.0) Gecko/20100101 Firefox/131.0',
             'Mozilla/5.0 (Macintosh; Intel Mac OS X 10.16; rv:132.0) Gecko/20100101 Firefox/132.0'),
            ('Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Version/17.0 Mobile/15E148 Safari/604.1',
             'Mozilla/5.0 (iPhone; CPU iPhone OS 18_1_1 like Mac OS X) Version/18.1 Mobile/16A1 Safari/604.1'),
        ]:
            with self.subTest(before=before):
                self.assertEqual(get_device_key(before), get_device_key(after))

    def test_different_devices_have_different_keys(self):
        keys = [get_device_key(user_agent) for user_agent in [
            'Vibes-Android/1.0 (Android 14; Pixel 7)',
            'Vibes-Android/1.0 (Android 14; Pixel 8)',
            'Vibes-iOS/1.0 (iOS 18.1.0; iPhone16,1)',
            'Vibes-iOS/1.0 (iOS 18.1.0; iPhone16,2)',
            'okhttp/4.12.0',
            f'Mozilla/5.0 (Windows NT 10.0; Win64; x64) {WEBKIT} Chrome/130.0.0.0',
            f'Mozilla/5.0 (Windows NT 10.0; Win64; x64) {WEBKIT} Chrome/130.0.0.0 Edg/130.0.0.0',
            '',
        ]]
        self.assertEqual(len(set(keys)), len(keys))


class ParseDeviceIdTests(SimpleTestCase):
    DEVICE_ID = '3f2b8c1e-5d4a-4e6f-9a7b-1c2d3e4f5a6b'

    def test_accepts_the_form_the_apps_send_in_either_case(self):
        self.assertEqual(parse_device_id(self.DEVICE_ID), self.DEVICE_ID)
        self.assertEqual(parse_device_id(self.DEVICE_ID.upper()), self.DEVICE_ID)

    def test_anything_else_is_treated_as_no_id(self):
        for value in [
            '3f2b8c1e5-d4a-4e6f-9a7b-1c2d3e4f5a6b',  # right length, hyphen misplaced
            self.DEVICE_ID.replace('-', ''),
            f'{{{self.DEVICE_ID}}}',
            f'urn:uuid:{self.DEVICE_ID}',
            f' {self.DEVICE_ID}',
            'not-a-uuid', '', None, 12, [self.DEVICE_ID],
        ]:
            with self.subTest(value=value):
                self.assertEqual(parse_device_id(value), '')
