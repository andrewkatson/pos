import os
from importlib import import_module
from unittest.mock import patch

from django.apps import apps
from django.core import mail
from django.db import connection
from django.urls import reverse
from .test_constants import false, true
from .test_parent_case import PositiveOnlySocialTestCase
from ..models import KnownDevice, PositiveOnlySocialUser

# The Django test client sends REMOTE_ADDR '127.0.0.1' by default, so that is
# the IP recorded at registration. A login from any *other* IP is therefore a
# new device.
REGISTRATION_IP = '127.0.0.1'
NEW_IP = '203.0.113.7'
ANOTHER_NEW_IP = '198.51.100.9'
IOS_USER_AGENT = 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)'
ANDROID_USER_AGENT = 'Mozilla/5.0 (Linux; Android 14; Pixel 7)'
# What the apps send, and what versions of them from before issue #693 send.
ANDROID_APP_USER_AGENT = 'Vibes-Android/1.01.07 (Android 14; Pixel 7)'
IOS_APP_USER_AGENT = 'Vibes-iOS/1.05.04 (iOS 18.1.0; iPhone16,2)'
PHONE_ID = '3f2b8c1e-5d4a-4e6f-9a7b-1c2d3e4f5a6b'
OTHER_PHONE_ID = '9c8b7a6d-1e2f-4a3b-8c4d-5e6f7a8b9c0d'
OLD_ANDROID_APP_USER_AGENT = 'okhttp/4.12.0'
OLD_IOS_APP_USER_AGENT = 'Positive%20Only%20Social/8 CFNetwork/1498.700.2 Darwin/23.6.0'

class NewDeviceEmailTests(PositiveOnlySocialTestCase):

    def setUp(self):
        super().setUp()
        super().register_user_and_setup_local_fields()
        self.login_url = reverse('login_user')
        self.registration_email= list(mail.outbox)
        mail.outbox.clear()
    def _login(self, remote_addr, remember_me=false, user_agent='', device_id=None):
        data = {
            'username_or_email': self.local_username,
            'password': self.local_password,
            'remember_me': remember_me,
        }
        if device_id is not None:
            data['device_id'] = device_id
        response = self.client.post(self.login_url, data=data,
                                    content_type='application/json',
                                    REMOTE_ADDR=remote_addr,
                                    HTTP_USER_AGENT=user_agent)
        self.assertEqual(response.status_code, 200)
        return response.json()

    # --- registration ---

    def test_registration_records_device_without_emailing(self):
        user = PositiveOnlySocialUser.objects.get(username=self.local_username)
        self.assertTrue(KnownDevice.objects.filter(user=user, ip=REGISTRATION_IP).exists())
        self.assertEqual(len(self.registration_email), 1)
        self.assertEqual(self.registration_email[0].subject,"Welcome to Vibes")


    # --- login from a new device ---

    def test_login_from_new_ip_sends_email_and_records_device(self):
        self._login(NEW_IP)

        user = PositiveOnlySocialUser.objects.get(username=self.local_username)
        self.assertTrue(KnownDevice.objects.filter(user=user, ip=NEW_IP).exists())
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertIn(self.local_email, message.to)
        self.assertIn(NEW_IP, message.body)

    def test_login_from_known_ip_does_not_send_email(self):
        # Same IP that registration recorded -> not a new device.
        self._login(REGISTRATION_IP)
        self.assertEqual(len(mail.outbox), 0)
    def test_legacy_blank_user_agent_is_updated_without_emailing(self):
        user = PositiveOnlySocialUser.objects.get(
            username=self.local_username
        )

    # Simulate a KnownDevice row created before User-Agent tracking.
        KnownDevice.objects.filter(
            user=user,
            ip=REGISTRATION_IP,
        ).update(user_agent='')

        self._login(
        REGISTRATION_IP,
        user_agent=IOS_USER_AGENT,
        )

    # The first login after deployment should not be treated as a new device.
        self.assertEqual(len(mail.outbox), 0)

        self.assertTrue(
            KnownDevice.objects.filter(
            user=user,
            ip=REGISTRATION_IP,
            user_agent=IOS_USER_AGENT,
        ).exists()
        )

        self.assertFalse(
            KnownDevice.objects.filter(
            user=user,
            ip=REGISTRATION_IP,
            user_agent='',
        ).exists()
    )

        self.assertEqual(
            KnownDevice.objects.filter(
            user=user,
            ip=REGISTRATION_IP,
        ).count(),
        1,
    )
       
    def test_long_user_agent_is_truncated_before_storage(self):
        user = PositiveOnlySocialUser.objects.get(
        username=self.local_username
        )
        long_user_agent = 'A' * 600
        expected_user_agent = long_user_agent[:512]

        self._login(
        NEW_IP,
        user_agent=long_user_agent,
        )

        self.assertEqual(len(mail.outbox), 1)

        self.assertTrue(
            KnownDevice.objects.filter(
            user=user,
            ip=NEW_IP,
            user_agent=expected_user_agent,
        ).exists()
        )

        stored_device = KnownDevice.objects.get(
            user=user,
            ip=NEW_IP,
            user_agent=expected_user_agent,
        )
        self.assertEqual(len(stored_device.user_agent), 512) 
       
    def test_login_from_same_ip_with_different_user_agent_sends_email(self):
        user = PositiveOnlySocialUser.objects.get(username=self.local_username)

        KnownDevice.objects.filter(
        user=user,
        ip=REGISTRATION_IP,
        ).update(user_agent=IOS_USER_AGENT)

        self._login(REGISTRATION_IP, user_agent=ANDROID_USER_AGENT)

        self.assertEqual(len(mail.outbox), 1)

        message = mail.outbox[0]
        self.assertIn(self.local_email, message.to)
        self.assertIn(REGISTRATION_IP, message.body)
        self.assertIn('Android', message.body)

        self.assertTrue(
        KnownDevice.objects.filter(
            user=user,
            ip=REGISTRATION_IP,
            user_agent=ANDROID_USER_AGENT,
        ).exists()
        )

    def test_repeated_login_from_same_new_ip_emails_only_once(self):
        self._login(NEW_IP)
        self._login(NEW_IP)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(
            KnownDevice.objects.filter(user__username=self.local_username, ip=NEW_IP).count(), 1)

    def test_each_distinct_new_ip_emails(self):
        self._login(NEW_IP)
        self._login(ANOTHER_NEW_IP)
        self.assertEqual(len(mail.outbox), 2)

    # --- remember-me login ---

    def test_remember_me_login_from_new_ip_sends_email(self):
        # Establish a remember-me cookie from the (already known) registration IP.
        login_data = self._login(REGISTRATION_IP, remember_me=true)
        self.assertEqual(len(mail.outbox), 0)

        url = reverse('login_user_with_remember_me')
        data = {
            'session_management_token': login_data['session_management_token'],
            'series_identifier': login_data['series_identifier'],
            'login_cookie_token': login_data['login_cookie_token'],
        }
        response = self.client.post(url, data=data, content_type='application/json',
                                    REMOTE_ADDR=NEW_IP)
        self.assertEqual(response.status_code, 200)

        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(NEW_IP, mail.outbox[0].body)
        self.assertTrue(
            KnownDevice.objects.filter(user__username=self.local_username, ip=NEW_IP).exists())

    # --- device names and device identity (issue #693) ---

    def _set_known_user_agents(self, *user_agents):
        """Replace the devices known at the registration IP."""
        user = PositiveOnlySocialUser.objects.get(username=self.local_username)
        KnownDevice.objects.filter(user=user).delete()
        for user_agent in user_agents:
            KnownDevice.objects.create(user=user, ip=REGISTRATION_IP, user_agent=user_agent)

    def _known_user_agents(self):
        return sorted(KnownDevice.objects.filter(
            user__username=self.local_username, ip=REGISTRATION_IP,
        ).values_list('user_agent', flat=True))

    def test_email_names_the_platform_for_every_app_version(self):
        for user_agent, name in [
            (ANDROID_APP_USER_AGENT, 'Android'),
            (OLD_ANDROID_APP_USER_AGENT, 'Android'),
            (IOS_APP_USER_AGENT, 'iOS'),
            (OLD_IOS_APP_USER_AGENT, 'iOS'),
        ]:
            with self.subTest(user_agent=user_agent):
                self._set_known_user_agents()
                mail.outbox.clear()
                self._login(NEW_IP, user_agent=user_agent)
                self.assertEqual(len(mail.outbox), 1)
                self.assertIn(f'Device type: {name}\n', mail.outbox[0].body)

    def test_app_update_is_not_a_new_device(self):
        self._set_known_user_agents(ANDROID_APP_USER_AGENT)
        self._login(REGISTRATION_IP, user_agent='Vibes-Android/2.0 (Android 15; Pixel 7)')
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(self._known_user_agents(), [ANDROID_APP_USER_AGENT])

    def test_different_phone_model_on_same_ip_sends_email(self):
        self._set_known_user_agents(ANDROID_APP_USER_AGENT)
        self._login(REGISTRATION_IP, user_agent='Vibes-Android/1.01.07 (Android 14; Pixel 8)')
        self.assertEqual(len(mail.outbox), 1)

    def test_first_login_after_app_starts_naming_its_device_does_not_email(self):
        for old, new in [
            (OLD_ANDROID_APP_USER_AGENT, ANDROID_APP_USER_AGENT),
            (OLD_IOS_APP_USER_AGENT, IOS_APP_USER_AGENT),
        ]:
            with self.subTest(new=new):
                self._set_known_user_agents(old)
                self._login(REGISTRATION_IP, user_agent=new)
                self.assertEqual(len(mail.outbox), 0)
                self.assertEqual(self._known_user_agents(), [new])

    def test_old_app_row_is_claimed_only_once(self):
        self._set_known_user_agents(OLD_ANDROID_APP_USER_AGENT)
        self._login(REGISTRATION_IP, user_agent=ANDROID_APP_USER_AGENT)
        self._login(REGISTRATION_IP, user_agent='Vibes-Android/1.01.07 (Android 14; SM-S911B)')
        self.assertEqual(len(mail.outbox), 1)

    def test_every_version_of_the_old_app_is_claimed_at_once(self):
        for old_user_agents, new, other in [
            (['okhttp/4.11.0', 'okhttp/4.12.0', ''],
             ANDROID_APP_USER_AGENT, 'Vibes-Android/1.01.07 (Android 14; Pixel 8)'),
            (['App/7 CFNetwork/1490.0 Darwin/23.1.0', OLD_IOS_APP_USER_AGENT],
             IOS_APP_USER_AGENT, 'Vibes-iOS/1.05.04 (iOS 18.1.0; iPhone17,1)'),
        ]:
            with self.subTest(new=new):
                self._set_known_user_agents(*old_user_agents)
                mail.outbox.clear()
                self._login(REGISTRATION_IP, user_agent=new)
                self.assertEqual(len(mail.outbox), 0)
                self.assertEqual(self._known_user_agents(), [new])
                self._login(REGISTRATION_IP, user_agent=other)
                self.assertEqual(len(mail.outbox), 1)

    def test_old_app_row_is_not_claimed_by_the_other_platform(self):
        self._set_known_user_agents(OLD_ANDROID_APP_USER_AGENT)
        self._login(REGISTRATION_IP, user_agent=IOS_APP_USER_AGENT)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(OLD_ANDROID_APP_USER_AGENT, self._known_user_agents())

    def test_known_device_leaves_another_phones_old_app_row_alone(self):
        self._set_known_user_agents(ANDROID_APP_USER_AGENT, OLD_ANDROID_APP_USER_AGENT)
        self._login(REGISTRATION_IP, user_agent=ANDROID_APP_USER_AGENT)
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(
            self._known_user_agents(), [ANDROID_APP_USER_AGENT, OLD_ANDROID_APP_USER_AGENT])

    def test_known_device_clears_a_leftover_blank_row(self):
        self._set_known_user_agents(ANDROID_APP_USER_AGENT, '')
        self._login(REGISTRATION_IP, user_agent=ANDROID_APP_USER_AGENT)
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(self._known_user_agents(), [ANDROID_APP_USER_AGENT])

    # --- install IDs ---

    def _known_device_ids(self):
        return sorted(KnownDevice.objects.filter(
            user__username=self.local_username, ip=REGISTRATION_IP,
        ).values_list('device_id', flat=True))

    def _login_from_phone(self, device_id, user_agent=ANDROID_APP_USER_AGENT):
        self._login(REGISTRATION_IP, user_agent=user_agent, device_id=device_id)

    def test_second_phone_of_the_same_model_sends_email(self):
        self._set_known_user_agents()
        self._login_from_phone(PHONE_ID)
        mail.outbox.clear()
        self._login_from_phone(OTHER_PHONE_ID)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(self._known_device_ids(), [PHONE_ID, OTHER_PHONE_ID])

    def test_known_phone_is_silent_whatever_its_user_agent(self):
        self._set_known_user_agents()
        self._login_from_phone(PHONE_ID)
        mail.outbox.clear()
        # Canonicalized, so the case an app happens to send doesn't matter.
        self._login_from_phone(PHONE_ID.upper(), user_agent='Vibes-Android/9 (Android 20; Renamed)')
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(self._known_device_ids(), [PHONE_ID])

    def test_known_phone_on_a_new_ip_sends_email(self):
        self._login_from_phone(PHONE_ID)
        mail.outbox.clear()
        self._login(NEW_IP, user_agent=ANDROID_APP_USER_AGENT, device_id=PHONE_ID)
        self.assertEqual(len(mail.outbox), 1)

    def test_first_login_with_an_id_takes_over_the_phones_old_record_once(self):
        for old_user_agent in [ANDROID_APP_USER_AGENT, OLD_ANDROID_APP_USER_AGENT, '']:
            with self.subTest(old_user_agent=old_user_agent):
                self._set_known_user_agents(old_user_agent)
                mail.outbox.clear()
                self._login_from_phone(PHONE_ID)
                self.assertEqual(len(mail.outbox), 0)
                self.assertEqual(self._known_device_ids(), [PHONE_ID])
                self._login_from_phone(OTHER_PHONE_ID)
                self.assertEqual(len(mail.outbox), 1)

    def test_first_login_with_an_id_takes_over_every_old_record(self):
        self._set_known_user_agents(
            'okhttp/4.11.0', 'okhttp/4.12.0',
            'Vibes-Android/1.0 (Android 13; Pixel 7)', 'Vibes-Android/1.1 (Android 14; Pixel 7)')
        self._login_from_phone(PHONE_ID)
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(self._known_device_ids(), [PHONE_ID])

    def test_known_phone_takes_over_its_old_record_at_another_ip(self):
        # One phone used at home and at work before the app sent IDs: updating
        # it must not send an email from each place it was already known.
        self._set_known_user_agents(ANDROID_APP_USER_AGENT)
        user = PositiveOnlySocialUser.objects.get(username=self.local_username)
        KnownDevice.objects.create(user=user, ip=NEW_IP, user_agent=ANDROID_APP_USER_AGENT)
        for ip in (REGISTRATION_IP, NEW_IP):
            self._login(ip, user_agent=ANDROID_APP_USER_AGENT, device_id=PHONE_ID)
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(set(user.known_devices.values_list('ip', 'device_id')),
                         {(REGISTRATION_IP, PHONE_ID), (NEW_IP, PHONE_ID)})

    def test_phone_that_sent_an_email_before_updating_does_not_send_another(self):
        self._set_known_user_agents()
        self._login_from_phone(PHONE_ID)
        mail.outbox.clear()
        # A second phone of the same model, first on the old version...
        self._login_from_phone(None)
        self.assertEqual(len(mail.outbox), 1)
        # ...then updated. The user has already been told about it.
        self._login_from_phone(OTHER_PHONE_ID)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(self._known_device_ids(), [PHONE_ID, OTHER_PHONE_ID])

    def test_leaving_out_the_id_does_not_pass_for_a_known_phone(self):
        self._set_known_user_agents()
        self._login_from_phone(PHONE_ID)
        mail.outbox.clear()
        self._login_from_phone(None)
        self.assertEqual(len(mail.outbox), 1)

    def test_unusable_id_is_ignored(self):
        self._set_known_user_agents(ANDROID_APP_USER_AGENT)
        for device_id in ['', 'not-a-uuid', 'A' * 5000, 12, ['x'], {'a': 1}]:
            with self.subTest(device_id=str(device_id)[:20]):
                self._login_from_phone(device_id)
                self.assertEqual(len(mail.outbox), 0)
                self.assertEqual(self._known_device_ids(), [''])

    @patch.dict(os.environ, {"TESTING": "True"})
    def test_registration_records_the_install_id(self):
        response = self.client.post(reverse('register'), data={
            'username': 'installiduser', 'email': 'installid@email.com',
            'password': self.local_password, 'remember_me': false, 'device_id': PHONE_ID,
        }, content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(
            KnownDevice.objects.get(user__username='installiduser').device_id, PHONE_ID)

    def test_remember_me_login_uses_the_install_id(self):
        login_data = self._login(REGISTRATION_IP, remember_me=true, user_agent=ANDROID_APP_USER_AGENT,
                                 device_id=PHONE_ID)
        mail.outbox.clear()
        response = self.client.post(reverse('login_user_with_remember_me'), data={
            'session_management_token': login_data['session_management_token'],
            'series_identifier': login_data['series_identifier'],
            'login_cookie_token': login_data['login_cookie_token'],
            'device_id': OTHER_PHONE_ID,
        }, content_type='application/json', REMOTE_ADDR=REGISTRATION_IP,
            HTTP_USER_AGENT=ANDROID_APP_USER_AGENT)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)

    # --- migration 0047 ---

    def test_old_code_can_still_insert_after_the_migration(self):
        """A deploy migrates first and restarts the servers after."""
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO user_system_knowndevice (user_id, ip, user_agent, first_seen) "
                "SELECT user_id, '192.0.2.1', user_agent, first_seen FROM user_system_knowndevice")
        self.assertEqual(KnownDevice.objects.get(ip='192.0.2.1').device_id, '')

    def test_rollback_keeps_the_earliest_of_each_old_key(self):
        self._set_known_user_agents()
        user = PositiveOnlySocialUser.objects.get(username=self.local_username)
        first, _, other_ip = [
            KnownDevice.objects.create(user=user, ip=ip, user_agent=ANDROID_APP_USER_AGENT, device_id=device_id)
            for ip, device_id in [(NEW_IP, PHONE_ID), (NEW_IP, OTHER_PHONE_ID), (ANOTHER_NEW_IP, PHONE_ID)]
        ]
        migration = import_module('user_system.migrations.0047_known_device_install_id')
        # One query: a long history must not be loaded into memory.
        with self.assertNumQueries(1):
            migration.drop_duplicates_without_device_id(apps, None)
        self.assertCountEqual(user.known_devices.values_list('pk', flat=True), [first.pk, other_ip.pk])
