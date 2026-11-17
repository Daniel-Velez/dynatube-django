"""Database-authoritative admission and scheduling, shared by all executors."""
import logging
import shutil
import uuid
from django.conf import settings
from django.db import transaction, models
from django.db.models import Sum
from django.utils import timezone
from rest_framework.exceptions import APIException
from ..models import AppSettings, DownloadJob

ACTIVE = ['pending', 'downloading', 'pausing', 'paused', 'cancelling']
RUNNING = ['downloading', 'pausing', 'cancelling']
MB = 1024 * 1024
logger = logging.getLogger(__name__)


class AdmissionError(APIException):
    status_code = 429
    default_code = 'queue_full'

    def __init__(self, detail):
        super().__init__({'error': detail})


def locked_settings():
    AppSettings.get_settings()
    # A write also obtains SQLite's write lock for local development.
    AppSettings.objects.filter(pk=1).update(queue_paused=models.F('queue_paused'))
    return AppSettings.objects.select_for_update().get(pk=1)


def owner_filter(user=None, guest_id=None):
    if user:
        return {'user': user}
    return {'user__isnull': True, 'guest_id': guest_id} if guest_id else {'pk__in': []}


def usage(qs=None):
    qs = (qs if qs is not None else DownloadJob.objects.all()).filter(files_removed=False)
    values = qs.aggregate(stored=Sum('stored_bytes'), reserved=Sum('reserved_bytes'))
    return (values['stored'] or 0) + (values['reserved'] or 0)


def check_admission(cfg, user, guest_id, exclude=None):
    if not user and (not guest_id or not cfg.guest_downloads):
        raise AdmissionError('Las descargas de invitados están desactivadas')
    active = DownloadJob.objects.filter(status__in=ACTIVE).exclude(pk=exclude)
    if active.count() >= settings.MAX_QUEUED_JOBS:
        raise AdmissionError('La cola global está llena. Intenta más tarde')
    if not user and active.filter(user__isnull=True).count() >= 20:
        raise AdmissionError('La cola de invitados está llena')
    if not (user and (user.is_staff or user.is_superuser)):
        if active.filter(**owner_filter(user, guest_id)).count() >= max(1, cfg.max_active_per_user):
            raise AdmissionError('Alcanzaste el límite de tareas activas')


def notify_queue():
    if not settings.JOB_AUTOSTART:
        return
    if settings.JOB_EXECUTOR == 'local':
        from ..queue_worker import get_queue_worker
        get_queue_worker().start()
    else:
        try:
            from ..tasks import dispatch_downloads_task
            dispatch_downloads_task.apply_async(expires=10, retry=False)
        except Exception:
            logger.exception('El broker no respondió; la tarea sigue pendiente en la base')


def enqueue_job(*, user=None, guest_id=None, upload_bytes=0, **fields):
    with transaction.atomic():
        cfg = locked_settings()
        check_admission(cfg, user, guest_id)
        if upload_bytes:
            limits = [settings.MAX_UPLOAD_BYTES]
            if cfg.max_job_size_mb:
                limits.append(cfg.max_job_size_mb * MB)
            if upload_bytes > min(limits):
                raise AdmissionError('El archivo supera el tamaño permitido')
            if cfg.max_total_storage_mb and usage() + upload_bytes > cfg.max_total_storage_mb * MB:
                raise AdmissionError('Se alcanzó el límite global de almacenamiento')
            owned = DownloadJob.objects.filter(**owner_filter(user, guest_id))
            if cfg.max_user_quota_mb and usage(owned) + upload_bytes > cfg.max_user_quota_mb * MB:
                raise AdmissionError('Se alcanzó la cuota de almacenamiento')
        job = DownloadJob.objects.create(user=user, guest_id=None if user else guest_id,
                                         stored_bytes=upload_bytes, **fields)
        if job.status == 'pending':
            transaction.on_commit(notify_queue)
        return job


def control_job(task_id, action):
    with transaction.atomic():
        cfg = locked_settings()
        job = DownloadJob.objects.select_for_update().get(pk=task_id)
        if action in ('prioritize', 'normal_priority') and job.status == 'pending':
            job.priority_at = timezone.now() if action == 'prioritize' else None
        elif action == 'retry' and job.status in ('error', 'cancelled', 'expired'):
            if job.source == 'upload':
                raise AdmissionError('Vuelve a subir el archivo para convertirlo')
            return enqueue_job(user=job.user, guest_id=job.guest_id, url=job.url,
                               tipo=job.tipo, titulo=job.titulo, format_id=job.format_id)
        else:
            transitions = {
                'pause': {'pending': 'paused', 'downloading': 'pausing'},
                'resume': {'paused': 'pending'},
                'cancel': {'pending': 'cancelled', 'paused': 'cancelled',
                           'downloading': 'cancelling', 'pausing': 'cancelling'},
            }
            target = transitions.get(action, {}).get(job.status)
            if not target:
                raise AdmissionError('Acción no permitida para el estado actual')
            if action == 'resume':
                check_admission(cfg, job.user, job.guest_id, exclude=job.pk)
            job.status = target
        job.save(update_fields=['status', 'priority_at', 'updated_at'])
        transaction.on_commit(notify_queue)
        return job


def claim_job(task_id=None):
    with transaction.atomic():
        cfg = locked_settings()
        if cfg.queue_paused or DownloadJob.objects.filter(status__in=RUNNING).count() >= cfg.parallel_jobs:
            return None
        job = DownloadJob.objects.filter(status='pending').select_related('user').order_by(
            models.F('priority_at').desc(nulls_last=True), 'created_at').first()
        if not job or (task_id is not None and str(job.pk) != str(task_id)):
            return None
        unlimited = bool(job.user and (job.user.is_staff or job.user.is_superuser) and cfg.admin_unlimited_storage)
        limits = [settings.MAX_EXECUTION_BYTES]
        if cfg.max_job_size_mb and not unlimited:
            limits.append(cfg.max_job_size_mb * MB)
        if cfg.max_total_storage_mb:
            limits.append(cfg.max_total_storage_mb * MB - usage() + job.stored_bytes)
        if cfg.max_user_quota_mb and not unlimited:
            limits.append(cfg.max_user_quota_mb * MB - usage(DownloadJob.objects.filter(
                **owner_filter(job.user, job.guest_id))) + job.stored_bytes)
        root = settings.DOWNLOADS_DIR
        root.mkdir(parents=True, exist_ok=True)
        physical = shutil.disk_usage(root).free - settings.DISK_SAFETY_BYTES
        other = DownloadJob.objects.exclude(pk=job.pk).aggregate(n=Sum('reserved_bytes'))['n'] or 0
        limits.append(physical - other + job.stored_bytes)
        budget = min(limits)
        if budget <= job.stored_bytes:
            job.status = 'error'
            job.error = 'No hay presupuesto de almacenamiento disponible'
            job.save(update_fields=['status', 'error', 'updated_at'])
            return None
        job.execution_token = uuid.uuid4()
        job.reserved_bytes = budget - job.stored_bytes
        job.heartbeat_at = timezone.now()
        job.status = 'downloading'
        job.attempts += 1
        job.error = None
        job.save(update_fields=['execution_token', 'reserved_bytes', 'heartbeat_at',
                                'status', 'attempts', 'error', 'updated_at'])
        return job


def purge_job(task_id):
    with transaction.atomic():
        locked_settings()
        job = DownloadJob.objects.select_for_update().get(pk=task_id)
        if job.status in ACTIVE or job.reserved_bytes:
            raise AdmissionError('La tarea todavía tiene una ejecución activa o en recuperación')
        folder = settings.DOWNLOADS_DIR / str(job.pk)
        size = job.stored_bytes
        if folder.exists():
            shutil.rmtree(folder)
        job.stored_bytes = 0
        job.files_removed = True
        job.save(update_fields=['stored_bytes', 'files_removed'])
        return size
