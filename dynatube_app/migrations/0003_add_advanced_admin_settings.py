from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('dynatube_app', '0002_add_storage_settings'),
    ]

    operations = [
        migrations.AddField(
            model_name='appsettings',
            name='rate_limit_mbps',
            field=models.IntegerField(default=0, help_text='Límite de velocidad por descarga en MB/s (0 = sin límite)'),
        ),
        migrations.AddField(
            model_name='appsettings',
            name='allow_registration',
            field=models.BooleanField(default=True, help_text='Permitir registro público de nuevas cuentas'),
        ),
        migrations.AddField(
            model_name='appsettings',
            name='max_active_per_user',
            field=models.IntegerField(default=10, help_text='Máximo de descargas activas por usuario'),
        ),
        migrations.AddField(
            model_name='appsettings',
            name='system_notice',
            field=models.CharField(blank=True, default='', help_text='Aviso global visible para los usuarios', max_length=280),
        ),
    ]
