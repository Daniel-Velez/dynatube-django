from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('dynatube_app', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='appsettings',
            name='max_job_size_mb',
            field=models.IntegerField(default=10240, help_text='Límite por video en MB (0 = sin límite)'),
        ),
        migrations.AddField(
            model_name='appsettings',
            name='max_user_quota_mb',
            field=models.IntegerField(default=51200, help_text='Cuota total por usuario o invitado en MB (0 = sin límite)'),
        ),
        migrations.AddField(
            model_name='appsettings',
            name='max_total_storage_mb',
            field=models.IntegerField(default=102400, help_text='Límite global de almacenamiento en MB (0 = sin límite)'),
        ),
        migrations.AddField(
            model_name='appsettings',
            name='admin_unlimited_storage',
            field=models.BooleanField(default=True, help_text='Almacenamiento ilimitado para administradores'),
        ),
    ]
