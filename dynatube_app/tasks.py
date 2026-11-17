import logging
import os
import signal
import shutil
import subprocess
import sys
import time
import uuid
from celery import shared_task
from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from .models import AdminEvent, AppSettings, DownloadHistory, DownloadJob
from .queue_worker import get_downloads_dir
from .services.jobs import RUNNING, claim_job, locked_settings
from .services.storage import directory_bytes

logger = logging.getLogger(__name__)


def kill_pipeline(process):
    if os.name == 'nt':
        if process.poll() is None:
            subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                           capture_output=True, timeout=15)
    else:
        # A dead group leader can still have live FFmpeg descendants.
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait(timeout=15)


def run_media(job, run_dir, budget):
    """Isolate yt-dlp/FFmpeg so cancellation and resource limits kill the entire tree."""
    log_path = run_dir / 'pipeline.log'
    options = {'start_new_session': True} if os.name != 'nt' else {
        'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP}
    with log_path.open('wb') as log:
        process = subprocess.Popen([sys.executable, '-m', 'dynatube_app.media_runner',
                                    str(job.pk), str(job.execution_token)],
                                   cwd=settings.BASE_DIR, stdout=log, stderr=log,
                                   env={**os.environ, 'DYNATUBE_PIPELINE_GROUP': '1'}, **options)
        started = time.monotonic()
        last_heartbeat = 0
        try:
            while process.poll() is None:
                now = time.monotonic()
                if now - last_heartbeat >= 2:
                    current = DownloadJob.objects.filter(pk=job.pk, execution_token=job.execution_token)
                    state = current.values_list('status', flat=True).first()
                    if state != 'downloading':
                        raise RuntimeError('Ejecución detenida o reemplazada')
                    current.update(heartbeat_at=timezone.now())
                    last_heartbeat = now
                if now - started > settings.JOB_TIMEOUT_SECONDS:
                    raise RuntimeError('La tarea superó el tiempo máximo')
                if directory_bytes(run_dir.parent) > budget:
                    raise RuntimeError('La tarea superó su presupuesto de almacenamiento')
                if shutil.disk_usage(run_dir).free < settings.DISK_SAFETY_BYTES:
                    raise RuntimeError('No hay espacio libre suficiente')
                time.sleep(0.25)
            if process.returncode:
                raise RuntimeError('Falló la descarga o conversión multimedia')
        finally:
            kill_pipeline(process)
    log_path.unlink(missing_ok=True)


@shared_task(ignore_result=True)
def dispatch_downloads_task():
    cfg = AppSettings.get_settings()
    if cfg.queue_paused:
        return
    available = max(0, cfg.parallel_jobs - DownloadJob.objects.filter(status__in=RUNNING).count())
    count = min(available, DownloadJob.objects.filter(status='pending').count())
    for _ in range(min(count, settings.MAX_QUEUED_JOBS)):
        execute_download_task.apply_async(expires=10, retry=False)


@shared_task(ignore_result=True, acks_late=True, reject_on_worker_lost=True)
def execute_download_task(task_id=None):
    job = claim_job(task_id)
    if not job:
        return
    root = get_downloads_dir() / str(job.pk)
    run_dir = root / str(job.execution_token)
    run_dir.mkdir(parents=True, exist_ok=True)
    budget = job.stored_bytes + job.reserved_bytes
    try:
        run_media(job, run_dir, budget)
        ext = 'mp3' if job.tipo == 'audio' else 'mp4'
        output = run_dir / f'media.{ext}'
        if not output.is_file() or output.stat().st_size == 0:
            raise RuntimeError('No se generó un archivo multimedia completo')
        if directory_bytes(root) > budget:
            raise RuntimeError('La tarea superó su presupuesto de almacenamiento')
        with transaction.atomic():
            locked_settings()
            current = DownloadJob.objects.select_for_update().get(pk=job.pk)
            if current.execution_token != job.execution_token or current.status != 'downloading':
                raise RuntimeError('Ejecución detenida o reemplazada')
            final = root / f'media.{ext}'
            output.replace(final)
            # Only this fenced execution owns the input and its run directory.
            (root / 'input').unlink(missing_ok=True)
            shutil.rmtree(run_dir)
            current.status = 'completed'
            current.progress = 100
            current.stored_bytes = directory_bytes(root)
            current.reserved_bytes = 0
            current.files_removed = False
            current.total_mb = round(final.stat().st_size / 1048576, 1)
            current.downloaded_mb = current.total_mb
            current.save()
            if current.user:
                DownloadHistory.objects.update_or_create(task=current, defaults={
                    'user': current.user, 'video_id': current.url, 'title': current.titulo,
                    'file_path': str(final), 'file_size': final.stat().st_size,
                    'format': current.format_id, 'type': current.tipo, 'status': 'completed',
                })
    except Exception as exc:
        logger.exception('Falló el trabajo %s', job.pk)
        with transaction.atomic():
            locked_settings()
            current = DownloadJob.objects.select_for_update().filter(pk=job.pk).first()
            if current and current.execution_token == job.execution_token:
                paused = current.status in ('paused', 'pausing')
                cancelled = current.status in ('cancelled', 'cancelling')
                current.status = 'paused' if paused else ('cancelled' if cancelled else 'error')
                current.error = None if paused or cancelled else str(exc)[:1000]
                shutil.rmtree(run_dir, ignore_errors=True)
                if not paused:
                    (root / 'input').unlink(missing_ok=True)
                current.stored_bytes = directory_bytes(root)
                current.reserved_bytes = 0
                current.save()


@shared_task(ignore_result=True)
def cleanup_storage_task():
    root = get_downloads_dir()
    now = timezone.now()
    with transaction.atomic():
        cfg = locked_settings()
        stale = now - timezone.timedelta(seconds=settings.JOB_LEASE_SECONDS)
        lost = DownloadJob.objects.filter(status__in=RUNNING).filter(
            Q(heartbeat_at__lt=stale) | Q(heartbeat_at__isnull=True, updated_at__lt=stale))
        for job in lost.select_for_update().iterator():
            # Fence old executors; leave their reservation until the old process's
            # watchdog has had time to stop. Cleanup reclaims files on the next pass.
            job.status = 'error'
            job.error = 'El ejecutor perdió su conexión; puedes reintentar la tarea'
            job.execution_token = None
            job.save(update_fields=['status', 'error', 'execution_token', 'updated_at'])
        DownloadJob.objects.filter(status='paused', updated_at__lt=now-timezone.timedelta(hours=24)).update(status='expired')
        DownloadJob.objects.filter(user__isnull=True, status='pending', created_at__lt=now-timezone.timedelta(hours=1)).update(status='expired')
        expired = Q(status='completed', user__isnull=True, updated_at__lt=now-timezone.timedelta(minutes=10))
        expired |= Q(status='completed', user__isnull=False, updated_at__lt=now-timezone.timedelta(hours=cfg.retention_hours))
        expired |= Q(status__in=['error', 'cancelled', 'expired'], updated_at__lt=now-timezone.timedelta(minutes=5))
        for job in DownloadJob.objects.filter(expired, files_removed=False).select_for_update().iterator():
            folder = root / str(job.pk)
            try:
                if folder.exists():
                    shutil.rmtree(folder)
            except OSError:
                logger.exception('No se pudo limpiar %s', folder)
                continue
            job.files_removed = True
            job.stored_bytes = job.reserved_bytes = 0
            job.save(update_fields=['files_removed', 'stored_bytes', 'reserved_bytes'])
    # Reconcile bounded batches rather than scanning storage on every request.
    candidates = DownloadJob.objects.filter(files_removed=False, reserved_bytes=0).exclude(status__in=RUNNING).order_by('pk')
    cursor = cache.get('storage_reconcile_cursor')
    batch = list(candidates.filter(pk__gt=cursor)[:100] if cursor else candidates[:100])
    if not batch and cursor:
        batch = list(candidates[:100])
    for job in batch:
        DownloadJob.objects.filter(pk=job.pk, reserved_bytes=0, files_removed=False,
                                   updated_at=job.updated_at, execution_token=job.execution_token).exclude(status__in=RUNNING).update(
            stored_bytes=directory_bytes(root / str(job.pk)))
    if batch:
        cache.set('storage_reconcile_cursor', str(batch[-1].pk), timeout=3600)
    from django.contrib.sessions.management.commands.clearsessions import Command
    Command().handle()
    # Legacy temporary conversions and orphan directories are handled outside
    # request paths. Only aged entries without a live job can be removed.
    cutoff = time.time() - 3600
    for folder in root.iterdir():
        if not folder.is_dir() or folder.is_symlink() or folder.stat().st_mtime > cutoff:
            continue
        try:
            task_id = uuid.UUID(folder.name)
        except ValueError:
            continue
        if not DownloadJob.objects.filter(pk=task_id).exists():
            shutil.rmtree(folder, ignore_errors=True)
    if settings.TEMP_DIR.exists():
        for entry in settings.TEMP_DIR.iterdir():
            # Only UUID work directories created by the old converter, never
            # arbitrary files or Python environments in the temp root.
            try:
                uuid.UUID(entry.name)
            except ValueError:
                continue
            if entry.is_dir() and not entry.is_symlink() and entry.stat().st_mtime < cutoff:
                shutil.rmtree(entry, ignore_errors=True)
    if settings.RECORD_RETENTION_DAYS > 0:
        old = now - timezone.timedelta(days=settings.RECORD_RETENTION_DAYS)
        ids = list(DownloadJob.objects.filter(files_removed=True, reserved_bytes=0,
                   created_at__lt=old).exclude(status__in=RUNNING).values_list('pk', flat=True)[:1000])
        DownloadJob.objects.filter(pk__in=ids).delete()
        ids = list(DownloadHistory.objects.filter(date__lt=old).values_list('pk', flat=True)[:1000])
        DownloadHistory.objects.filter(pk__in=ids).delete()
        ids = list(AdminEvent.objects.filter(created_at__lt=old).values_list('pk', flat=True)[:1000])
        AdminEvent.objects.filter(pk__in=ids).delete()
