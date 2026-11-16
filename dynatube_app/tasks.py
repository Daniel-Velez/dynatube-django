import json
import logging
import os
import shutil
import time
from pathlib import Path
from celery import shared_task
from django.conf import settings
from django.db import models, transaction
from django.utils import timezone
from .models import AppSettings, DownloadHistory, DownloadJob
from .queue_worker import get_downloads_dir
from .services.storage import storage_error
from .services.transfer import transfer

logger = logging.getLogger(__name__)


@shared_task(bind=True, max_retries=2)
def execute_download_task(self, task_id):
    downloads_dir = get_downloads_dir()
    job_dir = downloads_dir / str(task_id)
    job_dir.mkdir(parents=True, exist_ok=True)

    try:
        job = DownloadJob.objects.filter(id=task_id).first()
        if not job or job.status in ('cancelled', 'completed'):
            return

        job.status = 'downloading'
        job.attempts = job.attempts + 1
        job.error = None
        job.save(update_fields=['status', 'attempts', 'error', 'updated_at'])

        # Storage budget check
        app_settings = AppSettings.get_settings()
        is_admin = bool(job.user and (job.user.is_staff or job.user.is_superuser))
        owner_clause = {'user': job.user} if job.user else {'guest_id': job.guest_id, 'user__isnull': True}
        owned_ids = list(DownloadJob.objects.filter(**owner_clause).values_list('id', flat=True))
        err = storage_error(downloads_dir, job_dir, owned_ids, user=job.user, is_admin=is_admin, app_settings=app_settings)
        if err:
            job.status = 'error'
            job.error = err
            job.save(update_fields=['status', 'error', 'updated_at'])
            shutil.rmtree(job_dir, ignore_errors=True)
            return

        def progress_callback(progress_data):
            p = progress_data.get('progress', 0)
            d_mb = progress_data.get('downloaded_mb')
            t_mb = progress_data.get('total_mb')
            DownloadJob.objects.filter(id=task_id, status='downloading').update(
                progress=p,
                downloaded_mb=d_mb,
                total_mb=t_mb,
                updated_at=timezone.now(),
            )

        def cancel_check():
            current_status = DownloadJob.objects.filter(id=task_id).values_list('status', flat=True).first()
            return current_status in ('cancelling', 'cancelled', 'pausing', 'paused')

        task_dict = {
            'id': str(job.id),
            'url': job.url,
            'tipo': job.tipo,
            'format_id': job.format_id,
            'titulo': job.titulo,
        }

        if is_admin and app_settings.admin_unlimited_storage:
            max_bytes = None
        elif app_settings.max_job_size_mb > 0:
            max_bytes = app_settings.max_job_size_mb * 1024 * 1024
        else:
            max_bytes = None

        transfer(task_dict, job_dir, progress_callback=progress_callback, cancel_check=cancel_check, max_bytes=max_bytes)

        # Check status after transfer
        job.refresh_from_db()
        if job.status == 'cancelling':
            job.status = 'cancelled'
            job.save(update_fields=['status', 'updated_at'])
            shutil.rmtree(job_dir, ignore_errors=True)
            return
        elif job.status == 'pausing':
            job.status = 'paused'
            job.save(update_fields=['status', 'updated_at'])
            return

        ext = 'mp3' if job.tipo == 'audio' else 'mp4'
        final_file = job_dir / f'media.{ext}'

        if not final_file.is_file():
            candidates = list(job_dir.glob('media.*'))
            if candidates:
                candidates[0].rename(final_file)

        if not final_file.is_file():
            job.status = 'error'
            job.error = 'No se encontró el archivo generado'
            job.save(update_fields=['status', 'error', 'updated_at'])
            return

        file_size = final_file.stat().st_size
        job.status = 'completed'
        job.progress = 100
        job.total_mb = round(file_size / (1024 * 1024), 1)
        job.downloaded_mb = job.total_mb
        job.files_removed = False
        job.save(update_fields=['status', 'progress', 'total_mb', 'downloaded_mb', 'files_removed', 'updated_at'])

        if job.user:
            DownloadHistory.objects.create(
                user=job.user,
                task=job,
                video_id=job.url,
                title=job.titulo,
                thumbnail_url=f"https://i.ytimg.com/vi/{job.url[-11:]}/hqdefault.jpg" if len(job.url) >= 11 else None,
                file_path=str(final_file),
                file_size=file_size,
                format=job.format_id,
                type=job.tipo,
                status='completed',
            )

    except Exception as e:
        logger.exception("Error en tarea Celery %s: %s", task_id, e)
        job = DownloadJob.objects.filter(id=task_id).first()
        if job:
            if job.status in ('cancelling', 'cancelled'):
                job.status = 'cancelled'
                shutil.rmtree(job_dir, ignore_errors=True)
            elif job.status in ('pausing', 'paused'):
                job.status = 'paused'
            else:
                job.status = 'error'
                job.error = str(e)
                shutil.rmtree(job_dir, ignore_errors=True)
            job.save(update_fields=['status', 'error', 'updated_at'])


@shared_task
def cleanup_storage_task():
    """Periodic cleanup of expired downloads."""
    downloads_dir = get_downloads_dir()
    now = timezone.now()
    s = AppSettings.get_settings()

    # Guests expired after 10 mins
    guest_retention = now - timezone.timedelta(minutes=10)
    for j in DownloadJob.objects.filter(user__isnull=True, status='completed', files_removed=False, updated_at__lt=guest_retention):
        shutil.rmtree(downloads_dir / str(j.id), ignore_errors=True)
        j.files_removed = True
        j.save(update_fields=['files_removed', 'updated_at'])

    # Accounts expired after retention_hours
    account_retention = now - timezone.timedelta(hours=s.retention_hours)
    for j in DownloadJob.objects.filter(user__isnull=False, status='completed', files_removed=False, updated_at__lt=account_retention):
        shutil.rmtree(downloads_dir / str(j.id), ignore_errors=True)
        j.files_removed = True
        j.save(update_fields=['files_removed', 'updated_at'])

    # Stale failed or cancelled tasks (> 1 hour)
    one_hour_ago = now - timezone.timedelta(hours=1)
    for j in DownloadJob.objects.filter(status__in=['error', 'cancelled', 'expired'], files_removed=False, updated_at__lt=one_hour_ago):
        shutil.rmtree(downloads_dir / str(j.id), ignore_errors=True)
        j.files_removed = True
        j.save(update_fields=['files_removed', 'updated_at'])
