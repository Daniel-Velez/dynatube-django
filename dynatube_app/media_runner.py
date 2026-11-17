"""Child process for one fenced execution; no queue or scheduler lives here."""
import os
import sys
import subprocess
import time
import json
import signal
import threading
from pathlib import Path
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'dynatube_django.settings')


def main():
    import django
    django.setup()
    from django.conf import settings
    from django.utils import timezone
    from .models import DownloadJob
    from .services.transfer import transfer
    from .services.converter import convert_path_to_mp3
    job = DownloadJob.objects.get(pk=sys.argv[1], execution_token=sys.argv[2], status='downloading')
    run_dir = settings.DOWNLOADS_DIR / str(job.pk) / str(job.execution_token)
    last_check = 0
    parent_pid = os.getppid()
    stopped = threading.Event()

    def watchdog():
        from django.db import close_old_connections
        from .services.storage import directory_bytes
        from .tasks import kill_pipeline
        started = time.monotonic()
        last_contact = started
        while not stopped.wait(1):
            invalid = time.monotonic() - started > settings.JOB_TIMEOUT_SECONDS
            invalid |= os.name != 'nt' and os.getppid() != parent_pid
            try:
                close_old_connections()
                current = DownloadJob.objects.filter(pk=job.pk, execution_token=job.execution_token,
                                                     status='downloading').values_list('heartbeat_at', flat=True).first()
                invalid |= current is None or (timezone.now()-current).total_seconds() > settings.JOB_LEASE_SECONDS
                invalid |= directory_bytes(run_dir.parent) > job.stored_bytes + job.reserved_bytes
                last_contact = time.monotonic()
            except Exception:
                invalid |= time.monotonic() - last_contact > settings.JOB_LEASE_SECONDS
            finally:
                close_old_connections()
            if invalid:
                if os.environ.get('DYNATUBE_PIPELINE_GROUP') == '1':
                    if os.name == 'nt':
                        subprocess.run(['taskkill', '/PID', str(os.getpid()), '/T', '/F'], capture_output=True)
                    else:
                        os.killpg(os.getpgrp(), signal.SIGKILL)
                os._exit(1)

    threading.Thread(target=watchdog, daemon=True).start()

    def progress(data):
        DownloadJob.objects.filter(pk=job.pk, execution_token=job.execution_token, status='downloading').update(
            progress=data.get('progress', 0), downloaded_mb=data.get('downloaded_mb'),
            total_mb=data.get('total_mb'), updated_at=timezone.now())

    def cancelled():
        nonlocal last_check
        now = time.monotonic()
        if now - last_check < 0.5:
            return False
        last_check = now
        return not DownloadJob.objects.filter(pk=job.pk, execution_token=job.execution_token, status='downloading').exists()

    ext = 'mp3' if job.tipo == 'audio' else 'mp4'
    output = run_dir / f'media.{ext}'
    if job.source == 'upload':
        convert_path_to_mp3(run_dir.parent / 'input', output)
    else:
        result = transfer({'id': str(job.pk), 'url': job.url, 'tipo': job.tipo,
                           'format_id': job.format_id, 'titulo': job.titulo}, run_dir,
                          progress_callback=progress, cancel_check=cancelled,
                          max_bytes=job.stored_bytes + job.reserved_bytes)
        if result:
            raise RuntimeError('La transferencia no terminó correctamente')
    if not output.is_file() or not output.stat().st_size:
        raise RuntimeError('No se encontró el resultado multimedia')
    ffprobe = str(settings.BIN_DIR / ('ffprobe.exe' if os.name == 'nt' else 'ffprobe'))
    if not Path(ffprobe).is_file():
        ffprobe = 'ffprobe'
    probe = subprocess.run([ffprobe, '-v', 'error', '-show_entries', 'format=format_name:stream=codec_type',
                            '-of', 'json', str(output)], check=True, capture_output=True, timeout=15)
    metadata = json.loads(probe.stdout)
    required = 'audio' if ext == 'mp3' else 'video'
    if not any(stream.get('codec_type') == required for stream in metadata.get('streams', [])):
        raise RuntimeError('El resultado no contiene la pista multimedia esperada')
    stopped.set()


if __name__ == '__main__':
    main()
