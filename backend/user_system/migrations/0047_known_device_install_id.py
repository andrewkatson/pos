from django.db import migrations, models
from django.db.models import Exists, OuterRef


def drop_duplicates_without_device_id(apps, schema_editor):
    """Rolling back only. Devices told apart by `device_id` alone become
    duplicates once it is gone, and the old constraint can't be restored over
    them; keep the earliest of each."""
    KnownDevice = apps.get_model('user_system', 'KnownDevice')
    earlier = KnownDevice.objects.filter(
        user=OuterRef('user'), ip=OuterRef('ip'), user_agent=OuterRef('user_agent'), pk__lt=OuterRef('pk'))
    duplicates = list(KnownDevice.objects.filter(Exists(earlier)).values_list('pk', flat=True))
    KnownDevice.objects.filter(pk__in=duplicates).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('user_system', '0046_post_image_replacement'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='knowndevice',
            name='unique_user_device_ip_user_agent',
        ),
        migrations.AddField(
            model_name='knowndevice',
            name='device_id',
            # db_default: a deploy migrates before it restarts the servers, and
            # the old code inserts rows without this column until then.
            field=models.CharField(blank=True, db_default='', default='', max_length=36),
        ),
        # Here so that a rollback, which runs these in reverse, does it while
        # neither constraint is in place.
        migrations.RunPython(migrations.RunPython.noop, drop_duplicates_without_device_id),
        migrations.AddConstraint(
            model_name='knowndevice',
            constraint=models.UniqueConstraint(fields=('user', 'ip', 'user_agent', 'device_id'), name='unique_user_ip_user_agent_device_id'),
        ),
    ]
