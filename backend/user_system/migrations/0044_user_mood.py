from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('user_system', '0043_username_and_email_changes'),
    ]

    operations = [
        migrations.AddField(
            model_name='positiveonlysocialuser',
            name='mood',
            field=models.TextField(blank=True, default=''),
        ),
    ]
