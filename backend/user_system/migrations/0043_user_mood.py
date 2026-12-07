from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('user_system', '0042_policy_acceptance'),
    ]

    operations = [
        migrations.AddField(
            model_name='positiveonlysocialuser',
            name='mood',
            field=models.TextField(blank=True, default=''),
        ),
    ]
