"""Disposable PostgreSQL/Redis/Celery/FFmpeg integration; invoked by audit-compose."""
import io
import os
import signal
import subprocess
import sys
import time
import wave
from pathlib import Path
sys.path.insert(0, '/app')
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'dynatube_django.settings')
import django
django.setup()
from django.conf import settings
from django.core.management import call_command
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from dynatube_app.models import AppSettings, DownloadJob
from dynatube_app.tasks import execute_download_task

call_command('migrate', verbosity=0)
settings.JOB_AUTOSTART = False
buffer = io.BytesIO()
with wave.open(buffer, 'wb') as sound:
    sound.setnchannels(1)
    sound.setsampwidth(2)
    sound.setframerate(8000)
    sound.writeframes(b'\x00\x00' * 8000)
client = Client()

def upload(data=buffer.getvalue()):
    response = client.post('/api/convert', {'file': SimpleUploadedFile('synthetic.wav', data)})
    assert response.status_code == 202, response.content
    return DownloadJob.objects.get(pk=response.json()['task_id'])

job = upload()
execute_download_task.run(str(job.pk))
job.refresh_from_db()
assert job.status == 'completed', job.error
folder = settings.DOWNLOADS_DIR / str(job.pk)
assert not (folder/'input').exists()
assert sorted(p.name for p in folder.iterdir()) == ['media.mp3']
assert job.reserved_bytes == 0
assert job.stored_bytes == (folder/'media.mp3').stat().st_size
url = client.get(f'/api/task/{job.pk}').json()['file_url']
response = client.get(url)
assert response.status_code == 200
assert b''.join(response.streaming_content)
response.close()
assert Client().get(url).status_code == 403
print('PASS real FFmpeg upload -> queued task -> isolated process -> private MP3; input/run directory cleaned', flush=True)

invalid = upload(b'not a media file')
execute_download_task.run(str(invalid.pk))
invalid.refresh_from_db()
assert invalid.status == 'error'
assert invalid.reserved_bytes == invalid.stored_bytes == 0
print('PASS invalid upload fails without publishing an output or retaining its input', flush=True)

cfg = AppSettings.get_settings()
cfg.queue_paused = True
cfg.parallel_jobs = 1
cfg.save()
queued = upload()
logs = []
processes = []
try:
    for name, command in [
        ('worker', [sys.executable, '-m', 'celery', '-A', 'dynatube_django', 'worker', '-Q', 'downloads,maintenance', '-P', 'solo', '-c', '1', '-l', 'WARNING']),
        ('beat', [sys.executable, '-m', 'celery', '-A', 'dynatube_django', 'beat', '-l', 'WARNING', '--schedule', '/work/beat-schedule']),
    ]:
        log = open('/work/'+name+'.log', 'wb')
        logs.append(log)
        processes.append(subprocess.Popen(command, stdout=log, stderr=log, start_new_session=True))
    time.sleep(7)
    queued.refresh_from_db()
    assert queued.status == 'pending', queued.status
    cfg.queue_paused = False
    cfg.save()
    # No publish call: Beat must recover durable pending work.
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        queued.refresh_from_db()
        if queued.status in ('completed', 'error'):
            break
        time.sleep(0.5)
    assert queued.status == 'completed', (queued.status, queued.error)
    print('PASS real Celery + Beat + Redis honors pause and recovers pending work without an HTTP dispatch', flush=True)
finally:
    for process in processes:
        try:
            os.killpg(process.pid, signal.SIGTERM)
            process.wait(timeout=10)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
    for log in logs:
        log.close()
