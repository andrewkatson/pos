from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('user_system', '0044_user_mood'),
    ]

    operations = [
        migrations.AddField(
            model_name='positiveonlysocialuser',
            name='uncompressed_image_limit',
            field=models.PositiveIntegerField(default=25),
        ),
        migrations.AddField(
            model_name='post',
            name='is_uncompressed',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='post',
            name='image_sha256',
            field=models.CharField(blank=True, default=None, max_length=64, null=True),
        ),
    ]
