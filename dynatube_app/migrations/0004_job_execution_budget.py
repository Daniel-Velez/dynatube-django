from pathlib import Path
from django.conf import settings
from django.db import migrations, models


def account_existing_files(apps, schema_editor):
    Job = apps.get_model('dynatube_app', 'DownloadJob')
    for job in Job.objects.using(schema_editor.connection.alias).only('pk').iterator(chunk_size=500):
        folder = Path(settings.DOWNLOADS_DIR) / str(job.pk)
        size = 0
        if folder.is_dir():
            for path in folder.rglob('*'):
                try:
                    if path.is_file():
                        size += path.stat().st_size
                except FileNotFoundError:
                    pass
        fields = {'stored_bytes': size}
        if size:
            fields['files_removed'] = False
        Job.objects.using(schema_editor.connection.alias).filter(pk=job.pk).update(**fields)


class Migration(migrations.Migration):
    dependencies = [('dynatube_app', '0003_add_advanced_admin_settings')]
    operations = [
        migrations.AddField(model_name='downloadjob', name='source', field=models.CharField(default='youtube', max_length=10)),
        migrations.AddField(model_name='downloadjob', name='execution_token', field=models.UUIDField(blank=True, null=True)),
        migrations.AddField(model_name='downloadjob', name='heartbeat_at', field=models.DateTimeField(blank=True, db_index=True, null=True)),
        migrations.AddField(model_name='downloadjob', name='stored_bytes', field=models.BigIntegerField(default=0)),
        migrations.AddField(model_name='downloadjob', name='reserved_bytes', field=models.BigIntegerField(default=0)),
        migrations.AddIndex(model_name='downloadjob', index=models.Index(fields=['user', 'guest_id'], name='job_live_storage', condition=models.Q(files_removed=False))),
        migrations.RunPython(account_existing_files, migrations.RunPython.noop),
    ]
