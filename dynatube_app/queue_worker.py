import logging
import os
import shutil
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from django.conf import settings
from django.db import connection, models, transaction
from django.utils import timezone
from .models import AppSettings, DownloadHistory, DownloadJob
from .services.storage import storage_error
from .services.transfer import transfer

logger = logging.getLogger(__name__)

ACTIVE_STATUSES = ["pending", "downloading", "pausing", "paused", "cancelling"]


def get_downloads_dir() -> Path:
    d = getattr(settings, 'DOWNLOADS_DIR', None)
    if not d:
        d = Path(settings.BASE_DIR) / 'downloads'
    d = Path(d)
    d.mkdir(parents=True, exist_ok=True)
    return d


class QueueWorker:
    def __init__(self, downloads_dir: Path = None):
        self.downloads_dir = downloads_dir or get_downloads_dir()
        self.running = False
        self.thread = None
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="DynaTubeWorker")
        self.active_tasks = {}
        self.lock = threading.Lock()

    def start(self):
        # Don't start background loop automatically during django unit tests
        if 'test' in sys.argv:
            return
        if self.running:
            return
        self.running = True
        self.thread = threading.Thread(target=self._run_loop, daemon=True, name="DynaTubeQueueThread")
        self.thread.start()
        logger.info("DynaTube QueueWorker iniciado.")

    def stop(self):
        self.running = False
        self.pool.shutdown(wait=False)

    def _run_loop(self):
        last_cleanup = 0
        while self.running:
            try:
                self._dispatch_jobs()
                now = time.monotonic()
                if now - last_cleanup > 300:  # Every 5 minutes
                    self._run_cleanup()
                    last_cleanup = now
            except Exception as e:
                logger.exception("Error en ciclo de QueueWorker: %s", e)
            finally:
                connection.close()
            time.sleep(1)

    def _dispatch_jobs(self):
        try:
            with transaction.atomic():
                app_settings = AppSettings.get_settings()
                if app_settings.queue_paused:
                    return

                with self.lock:
                    currently_running = len(self.active_tasks)

                available_slots = max(0, app_settings.parallel_jobs - currently_running)
                if available_slots <= 0:
                    return

                # Exclude jobs that are currently already in execution in this process
                with self.lock:
                    exclude_ids = list(self.active_tasks.keys())

                query = DownloadJob.objects.filter(status='pending')
                if exclude_ids:
                    query = query.exclude(id__in=exclude_ids)

                try:
                    pending_qs = (
                        query.select_for_update(skip_locked=True)
                        .order_by(models.F('priority_at').desc(nulls_last=True), 'created_at')[:available_slots]
                    )
                    claimed_jobs = list(pending_qs)
                except Exception:
                    # SQLite fallback if skip_locked not supported
                    claimed_jobs = list(
                        query.order_by(models.F('priority_at').desc(nulls_last=True), 'created_at')[:available_slots]
                    )

                if not claimed_jobs:
                    return

                job_ids = [j.id for j in claimed_jobs]
                DownloadJob.objects.filter(id__in=job_ids).update(
                    status='downloading',
                    attempts=models.F('attempts') + 1,
                    error=None,
                    updated_at=timezone.now(),
                )

            for job in claimed_jobs:
                with self.lock:
                    self.active_tasks[job.id] = True
                self.pool.submit(self._execute_job, job.id)

        except Exception as e:
            logger.exception("Error al reclamar tareas de la cola: %s", e)

    def _execute_job(self, task_id):
        job_dir = self.downloads_dir / str(task_id)
        job_dir.mkdir(parents=True, exist_ok=True)
        try:
            job = DownloadJob.objects.get(id=task_id)

            # Check storage error before starting
            app_settings = AppSettings.get_settings()
            is_admin = bool(job.user and (job.user.is_staff or job.user.is_superuser))
            owner_clause = {'user': job.user} if job.user else {'guest_id': job.guest_id, 'user__isnull': True}
            owned_ids = list(DownloadJob.objects.filter(**owner_clause).values_list('id', flat=True))
            err = storage_error(self.downloads_dir, job_dir, owned_ids, user=job.user, is_admin=is_admin, app_settings=app_settings)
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

            # Re-check status in case it was cancelled while finishing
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
                # Check if file has another extension (like mkv, webm, etc.)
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

            # Register history if user account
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
            logger.exception("Error en procesamiento de descarga %s: %s", task_id, e)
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
        finally:
            with self.lock:
                self.active_tasks.pop(task_id, None)

    def _run_cleanup(self, force=False):
        try:
            now = timezone.now()
            s = AppSettings.get_settings()
            retention_hours = s.retention_hours

            # Expire abandoned guest tasks (> 1 hour pending or paused)
            one_hour_ago = now - timezone.timedelta(hours=1)
            DownloadJob.objects.filter(
                user__isnull=True,
                status__in=['pending', 'paused'],
                created_at__lt=one_hour_ago,
            ).update(status='expired', updated_at=now)

            # Expire abandoned user tasks (> 24 hours paused)
            day_ago = now - timezone.timedelta(hours=24)
            DownloadJob.objects.filter(
                user__isnull=False,
                status='paused',
                updated_at__lt=day_ago,
            ).update(status='expired', updated_at=now)

            # Retention file cleanup
            # Guests: 10 minutes retention for completed downloads
            guest_retention_time = now - timezone.timedelta(minutes=10)
            guest_completed = DownloadJob.objects.filter(
                user__isnull=True,
                status='completed',
                files_removed=False,
                updated_at__lt=guest_retention_time,
            )
            for j in guest_completed:
                shutil.rmtree(self.downloads_dir / str(j.id), ignore_errors=True)
                j.files_removed = True
                j.save(update_fields=['files_removed', 'updated_at'])

            # Account: retention_hours retention
            account_retention_time = now - timezone.timedelta(hours=retention_hours)
            account_completed = DownloadJob.objects.filter(
                user__isnull=False,
                status='completed',
                files_removed=False,
                updated_at__lt=account_retention_time,
            )
            for j in account_completed:
                shutil.rmtree(self.downloads_dir / str(j.id), ignore_errors=True)
                j.files_removed = True
                j.save(update_fields=['files_removed', 'updated_at'])

            # Clean failed/cancelled tasks older than 1 hour
            stale_failed = DownloadJob.objects.filter(
                status__in=['error', 'cancelled', 'expired'],
                files_removed=False,
                updated_at__lt=one_hour_ago,
            )
            for j in stale_failed:
                shutil.rmtree(self.downloads_dir / str(j.id), ignore_errors=True)
                j.files_removed = True
                j.save(update_fields=['files_removed', 'updated_at'])

        except Exception as e:
            logger.exception("Error durante la limpieza de cola: %s", e)


worker_instance = None
worker_lock = threading.Lock()


def get_queue_worker():
    global worker_instance
    with worker_lock:
        if worker_instance is None:
            worker_instance = QueueWorker()
        return worker_instance
