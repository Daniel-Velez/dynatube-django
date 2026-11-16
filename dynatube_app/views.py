import json
import os
import shutil
import sys
import uuid
from pathlib import Path

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model, login, logout
from django.core.signing import BadSignature, SignatureExpired, TimestampSigner
from django.db import connection, models, transaction
from django.db.models import Count, Q
from django.http import FileResponse, Http404, HttpResponse, JsonResponse, StreamingHttpResponse
import time
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from rest_framework import permissions, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response
from rest_framework_simplejwt.tokens import RefreshToken

from .models import AdminEvent, AppSettings, DownloadHistory, DownloadJob
from .queue_worker import ACTIVE_STATUSES, get_downloads_dir, get_queue_worker
from .services import diagnostics as diag_service
from .services.converter import convert_local_file_to_mp3, sanitize_filename
from .services.media import (
    extract_video_metadata,
    metadata_cache,
    search_metadata,
    youtube_url,
)

User = get_user_model()
signer = TimestampSigner(salt='dynatube-download')
TEMP_DIR = Path(getattr(settings, 'TEMP_DIR', Path(settings.BASE_DIR) / 'temp'))
TEMP_DIR.mkdir(parents=True, exist_ok=True)


# -------------------------------------------------------------
# HELPER: Get Current Identity (User or Guest)
# -------------------------------------------------------------
def get_request_identity(request, create_guest=False):
    user = request.user if request.user and request.user.is_authenticated else None
    guest_id = request.session.get('download_guest')
    if not user and not guest_id and create_guest:
        guest_id = uuid.uuid4().hex
        request.session['download_guest'] = guest_id
        request.session.modified = True
    return user, guest_id


def task_to_dict(task, request=None):
    data = {
        'id': str(task.id),
        'user_id': task.user_id,
        'guest_id': task.guest_id,
        'url': task.url,
        'tipo': task.tipo,
        'format_id': task.format_id,
        'titulo': task.titulo,
        'status': task.status,
        'progress': task.progress,
        'downloaded_mb': task.downloaded_mb,
        'total_mb': task.total_mb,
        'error': task.error,
        'attempts': task.attempts,
        'priority_at': task.priority_at.isoformat() if task.priority_at else None,
        'files_removed': task.files_removed,
        'dismissed': task.dismissed,
        'created_at': task.created_at.isoformat(),
        'updated_at': task.updated_at.isoformat(),
    }
    if task.status == 'completed' and not task.files_removed and request:
        user, guest = get_request_identity(request)
        identity_token = f"{user.id if user else ''}:{guest or ''}"
        ticket = signer.sign(f"{task.id}:{identity_token}")
        data['file_url'] = f"/api/download/{task.id}?ticket={ticket}"
    return data


# -------------------------------------------------------------
# AUTHENTICATION VIEWS
# -------------------------------------------------------------
@api_view(['POST'])
@permission_classes([permissions.AllowAny])
def auth_register(request):
    data = request.data
    username = data.get('username', '').strip()
    email = data.get('email', '').strip()
    password = data.get('password', '')
    full_name = data.get('full_name', '').strip()

    if not 3 <= len(username) <= 50 or not 0 < len(email) <= 100:
        return Response({'error': 'Usuario o correo fuera de los límites'}, status=status.HTTP_400_BAD_REQUEST)
    if len(password) < 8 or len(password.encode('utf-8')) > 72:
        return Response({'error': 'La contraseña debe tener al menos 8 caracteres y máx 72 bytes'}, status=status.HTTP_400_BAD_REQUEST)

    if User.objects.filter(username__iexact=username).exists():
        return Response({'error': 'El nombre de usuario ya está registrado'}, status=status.HTTP_400_BAD_REQUEST)
    if User.objects.filter(email__iexact=email).exists():
        return Response({'error': 'El correo electrónico ya está registrado'}, status=status.HTTP_400_BAD_REQUEST)

    user = User.objects.create_user(
        username=username,
        email=email,
        password=password,
        first_name=full_name,
    )
    refresh = RefreshToken.for_user(user)
    return Response({
        'success': True,
        'access_token': str(refresh.access_token),
        'refresh_token': str(refresh),
        'user': {
            'id': user.id,
            'username': user.username,
            'email': user.email,
            'full_name': user.first_name,
            'is_admin': user.is_staff or user.is_superuser,
        }
    }, status=status.HTTP_201_CREATED)


@api_view(['POST'])
@permission_classes([permissions.AllowAny])
def auth_login(request):
    data = request.data
    username_or_email = data.get('username', '').strip()
    password = data.get('password', '')

    user = None
    if '@' in username_or_email:
        user_obj = User.objects.filter(email__iexact=username_or_email).first()
        if user_obj:
            user = authenticate(request, username=user_obj.username, password=password)
    else:
        user = authenticate(request, username=username_or_email, password=password)

    if not user:
        return Response({'error': 'Usuario o contraseña incorrectos'}, status=status.HTTP_401_UNAUTHORIZED)
    if not user.is_active:
        return Response({'error': 'La cuenta se encuentra desactivada'}, status=status.HTTP_403_FORBIDDEN)

    refresh = RefreshToken.for_user(user)
    user.last_login = timezone.now()
    user.save(update_fields=['last_login'])

    return Response({
        'access_token': str(refresh.access_token),
        'refresh_token': str(refresh),
        'user': {
            'id': user.id,
            'username': user.username,
            'email': user.email,
            'full_name': user.first_name,
            'is_admin': user.is_staff or user.is_superuser,
        }
    })


@api_view(['GET'])
def auth_me(request):
    if not request.user.is_authenticated:
        return Response({'error': 'No autenticado'}, status=status.HTTP_401_UNAUTHORIZED)
    user = request.user
    return Response({
        'user': {
            'id': user.id,
            'username': user.username,
            'email': user.email,
            'full_name': user.first_name,
            'is_admin': user.is_staff or user.is_superuser,
        }
    })


@api_view(['POST'])
@permission_classes([permissions.AllowAny])
def auth_refresh(request):
    refresh_token = request.data.get('refresh_token') or request.META.get('HTTP_AUTHORIZATION', '').replace('Bearer ', '')
    if not refresh_token:
        return Response({'error': 'Token de refresco requerido'}, status=status.HTTP_400_BAD_REQUEST)
    try:
        refresh = RefreshToken(refresh_token)
        return Response({'access_token': str(refresh.access_token)})
    except Exception:
        return Response({'error': 'Token inválido o expirado'}, status=status.HTTP_401_UNAUTHORIZED)


@api_view(['POST'])
@permission_classes([permissions.AllowAny])
def auth_logout(request):
    logout(request)
    return Response({'success': True})


# -------------------------------------------------------------
# SEARCH & QUALITIES VIEWS
# -------------------------------------------------------------
@api_view(['POST'])
@permission_classes([permissions.AllowAny])
def search_videos_view(request):
    data = request.data
    query = data.get('query', '')
    start_index = int(data.get('start_index', 0))
    limit = int(data.get('limit', 20))

    if not isinstance(query, str) or not 0 < len(query.strip()) <= 300:
        return Response({'error': 'Escribe una búsqueda de hasta 300 caracteres'}, status=status.HTTP_400_BAD_REQUEST)
    if not 0 <= start_index < 100 or not 1 <= limit <= 20:
        return Response({'error': 'Paginación inválida'}, status=status.HTTP_400_BAD_REQUEST)

    query = query.strip()
    link = youtube_url(query)

    app_settings = AppSettings.get_settings()
    ttl = app_settings.cache_seconds

    try:
        if link:
            meta = metadata_cache.get(('video', link), lambda: extract_video_metadata(link), ttl)
            summary = meta['summary']
            videos = [{**summary, 'qualities': meta['formats']['qualities']}] if summary else []
            return Response({'videos': videos, 'has_more': False})
        else:
            end = min(start_index + limit, 100)
            count = min(((end - 1) // 40 + 1) * 40 + 1, 100)
            videos = metadata_cache.get(('search', query, count), lambda: search_metadata(query, count), ttl)
            return Response({
                'videos': videos[start_index:end],
                'has_more': end < min(len(videos), 100)
            })
    except Exception as e:
        return Response({'error': f'Error al consultar YouTube: {str(e)}'}, status=status.HTTP_502_BAD_GATEWAY)


@api_view(['GET'])
@permission_classes([permissions.AllowAny])
def get_qualities_view(request):
    raw_url = request.query_params.get('url', '')
    url = youtube_url(raw_url)
    if not url:
        return Response({'error': 'Enlace de YouTube inválido'}, status=status.HTTP_400_BAD_REQUEST)

    app_settings = AppSettings.get_settings()
    ttl = app_settings.cache_seconds
    try:
        meta = metadata_cache.get(('video', url), lambda: extract_video_metadata(url), ttl)
        return Response(meta['formats'])
    except Exception as e:
        return Response({'error': f'No se pudieron obtener formatos: {str(e)}'}, status=status.HTTP_502_BAD_GATEWAY)


# -------------------------------------------------------------
# DOWNLOADS & TASKS VIEWS
# -------------------------------------------------------------
@api_view(['POST'])
@permission_classes([permissions.AllowAny])
def start_download_view(request):
    data = request.data
    url = youtube_url(data.get('url', ''))
    tipo = data.get('tipo', 'video')
    format_id = data.get('format_id')
    titulo = data.get('titulo', 'Video')

    if not url or tipo not in ('audio', 'video') or not isinstance(titulo, str) or len(titulo) > 300:
        return Response({'error': 'Enlace, título o tipo de descarga inválido'}, status=status.HTTP_400_BAD_REQUEST)

    user, guest_id = get_request_identity(request, create_guest=True)
    app_settings = AppSettings.get_settings()

    if not user and not app_settings.guest_downloads:
        return Response({'error': 'Las descargas de invitados están desactivadas'}, status=status.HTTP_403_FORBIDDEN)

    is_admin = bool(user and (user.is_staff or user.is_superuser))

    # Check quotas
    if not user:
        guest_count = DownloadJob.objects.filter(user__isnull=True, status__in=ACTIVE_STATUSES).count()
        if guest_count >= 20:
            return Response({'error': 'La cola de invitados está llena. Intenta más tarde'}, status=status.HTTP_429_TOO_MANY_REQUESTS)

    if not is_admin:
        user_clause = {'user': user} if user else {'guest_id': guest_id, 'user__isnull': True}
        owner_active_count = DownloadJob.objects.filter(status__in=ACTIVE_STATUSES, **user_clause).count()
        if owner_active_count >= 10:
            return Response({'error': 'Ya tienes 10 tareas en la cola'}, status=status.HTTP_429_TOO_MANY_REQUESTS)

    global_active = DownloadJob.objects.filter(status__in=ACTIVE_STATUSES).count()
    if global_active >= 100:
        return Response({'error': 'La cola global está llena. Intenta más tarde'}, status=status.HTTP_429_TOO_MANY_REQUESTS)

    job = DownloadJob.objects.create(
        user=user,
        guest_id=guest_id if not user else None,
        url=url,
        tipo=tipo,
        format_id=format_id,
        titulo=titulo or 'Video',
        status='pending',
    )
    # Dispatch via Celery if available, otherwise trigger local worker
    if 'test' not in sys.argv:
        try:
            from .tasks import execute_download_task
            execute_download_task.delay(str(job.id))
        except Exception:
            get_queue_worker().start()

    return Response({'task_id': str(job.id), 'status': 'pending'}, status=status.HTTP_202_ACCEPTED)


@api_view(['GET'])
@permission_classes([permissions.AllowAny])
def list_tasks_view(request):
    user, guest_id = get_request_identity(request, create_guest=True)
    if user:
        tasks = DownloadJob.objects.filter(user=user, dismissed=False).exclude(status__in=['expired', 'cancelled'])
    else:
        tasks = DownloadJob.objects.filter(guest_id=guest_id, user__isnull=True, dismissed=False).exclude(status__in=['expired', 'cancelled'])

    tasks = tasks.order_by(
        models.Case(models.When(status__in=ACTIVE_STATUSES, then=0), default=1),
        models.F('priority_at').desc(nulls_last=True),
        '-created_at'
    )[:50]

    return Response([task_to_dict(t, request) for t in tasks])


@api_view(['PATCH'])
@permission_classes([permissions.AllowAny])
def dismiss_completed_tasks_view(request):
    user, guest_id = get_request_identity(request)
    if user:
        qs = DownloadJob.objects.filter(user=user, status='completed', dismissed=False)
    else:
        qs = DownloadJob.objects.filter(guest_id=guest_id, user__isnull=True, status='completed', dismissed=False)

    ids = list(qs.values_list('id', flat=True))
    qs.update(dismissed=True)
    return Response({'dismissed': [str(x) for x in ids]})


@api_view(['GET', 'PATCH', 'DELETE'])
@permission_classes([permissions.AllowAny])
def task_detail_view(request, task_id):
    user, guest_id = get_request_identity(request)
    job = DownloadJob.objects.filter(id=task_id).first()
    if not job:
        return Response({'error': 'Tarea no encontrada'}, status=status.HTTP_404_NOT_FOUND)

    # Permission check (must be owner or staff)
    is_admin = user and (user.is_staff or user.is_superuser)
    is_owner = (user and job.user == user) or (not job.user and job.guest_id == guest_id)
    if not is_owner and not is_admin:
        return Response({'error': 'No autorizado para ver esta tarea'}, status=status.HTTP_403_FORBIDDEN)

    if request.method == 'GET':
        return Response(task_to_dict(job, request))

    action = 'cancel' if request.method == 'DELETE' else request.data.get('action')
    if action not in ('pause', 'resume', 'cancel', 'retry', 'prioritize', 'normal_priority'):
        return Response({'error': 'Acción inválida'}, status=status.HTTP_400_BAD_REQUEST)

    if action in ('prioritize', 'normal_priority'):
        if job.status != 'pending':
            return Response({'error': 'Solo puedes cambiar prioridad de tareas en espera'}, status=status.HTTP_409_CONFLICT)
        job.priority_at = timezone.now() if action == 'prioritize' else None
        job.save(update_fields=['priority_at', 'updated_at'])
        return Response({'task_id': str(job.id), 'status': job.status, 'priority_at': job.priority_at})

    if action == 'retry' and job.status in ('error', 'cancelled', 'expired'):
        target_user = user or job.user
        new_job = DownloadJob.objects.create(
            user=target_user,
            guest_id=job.guest_id if not target_user else None,
            url=job.url,
            tipo=job.tipo,
            format_id=job.format_id,
            titulo=job.titulo,
            status='pending',
        )
        if 'test' not in sys.argv:
            try:
                from .tasks import execute_download_task
                execute_download_task.delay(str(new_job.id))
            except Exception:
                get_queue_worker().start()
        return Response({'task_id': str(new_job.id), 'status': 'pending'}, status=status.HTTP_202_ACCEPTED)

    transitions = {
        'pause': {'pending': 'paused', 'downloading': 'pausing'},
        'resume': {'paused': 'pending'},
        'cancel': {'pending': 'cancelled', 'paused': 'cancelled', 'pausing': 'cancelling', 'downloading': 'cancelling'},
    }
    next_status = transitions.get(action, {}).get(job.status)
    if not next_status:
        return Response({'error': 'Acción no permitida para el estado actual'}, status=status.HTTP_409_CONFLICT)

    job.status = next_status
    job.save(update_fields=['status', 'updated_at'])

    if next_status == 'cancelled':
        shutil.rmtree(get_downloads_dir() / str(job.id), ignore_errors=True)

    return Response({'task_id': str(job.id), 'status': next_status})


def download_file_view(request, task_id):
    ticket = request.GET.get('ticket', '')
    try:
        content = signer.unsign(ticket, max_age=300)
        signed_id, token = content.split(':', 1)
        if signed_id != str(task_id):
            return JsonResponse({'error': 'Enlace de descarga no válido'}, status=403)
    except (BadSignature, SignatureExpired, ValueError):
        return JsonResponse({'error': 'El enlace de descarga expiró o no es válido'}, status=403)

    job = DownloadJob.objects.filter(id=task_id, status='completed').first()
    if not job:
        return JsonResponse({'error': 'Archivo no disponible'}, status=404)

    ext = 'mp3' if job.tipo == 'audio' else 'mp4'
    file_path = get_downloads_dir() / str(task_id) / f'media.{ext}'
    if not file_path.is_file():
        # Fallback check any file in folder
        candidates = list((get_downloads_dir() / str(task_id)).glob('*.*'))
        if candidates:
            file_path = candidates[0]
        else:
            return JsonResponse({'error': 'El archivo físico ya no está en el servidor'}, status=404)

    clean_name = sanitize_filename(job.titulo)
    if getattr(settings, 'USE_X_ACCEL_REDIRECT', False):
        response = HttpResponse()
        response['Content-Type'] = 'application/octet-stream'
        response['Content-Disposition'] = f'attachment; filename="{clean_name}.{ext}"'
        response['X-Accel-Redirect'] = f'/internal_downloads/{task_id}/media.{ext}'
        return response

    response = FileResponse(open(file_path, 'rb'), as_attachment=True, filename=f"{clean_name}.{ext}")
    return response


def task_stream_view(request):
    """Server-Sent Events (SSE) endpoint to stream live task updates to the browser."""
    def event_stream():
        user, guest_id = get_request_identity(request)
        for _ in range(60):  # Stream for up to 60 seconds per HTTP connection
            if user:
                tasks = DownloadJob.objects.filter(user=user, dismissed=False).exclude(status__in=['expired', 'cancelled'])
            elif guest_id:
                tasks = DownloadJob.objects.filter(guest_id=guest_id, user__isnull=True, dismissed=False).exclude(status__in=['expired', 'cancelled'])
            else:
                # Direct browser visit without session cookie (monitoring): stream active tasks
                tasks = DownloadJob.objects.filter(dismissed=False).exclude(status__in=['expired', 'cancelled'])
            payload = [task_to_dict(t, request) for t in tasks.order_by('-created_at')[:20]]
            yield f"data: {json.dumps(payload)}\n\n"
            time.sleep(1)

    response = StreamingHttpResponse(event_stream(), content_type='text/event-stream')
    response['Cache-Control'] = 'no-cache'
    response['X-Accel-Buffering'] = 'no'
    return response


# -------------------------------------------------------------
# LOCAL CONVERTER VIEW
# -------------------------------------------------------------
@api_view(['POST'])
@permission_classes([permissions.AllowAny])
def convert_to_mp3_view(request):
    files = request.FILES.getlist('file')
    if not files or not files[0].name:
        return Response({'error': 'Selecciona un archivo válido'}, status=status.HTTP_400_BAD_REQUEST)

    uploaded_file = files[0]
    out_path, err = convert_local_file_to_mp3(uploaded_file, TEMP_DIR)
    if err:
        return Response({'error': err}, status=status.HTTP_422_UNPROCESSABLE_ENTITY)

    stem = Path(uploaded_file.name).stem
    safe_name = sanitize_filename(stem)
    response = FileResponse(open(out_path, 'rb'), as_attachment=True, filename=f"{safe_name}.mp3")
    return response


# -------------------------------------------------------------
# HISTORY VIEWS
# -------------------------------------------------------------
@api_view(['GET', 'DELETE'])
def history_view(request):
    if not request.user.is_authenticated:
        return Response({'error': 'Se requiere iniciar sesión para consultar el historial'}, status=status.HTTP_401_UNAUTHORIZED)

    if request.method == 'DELETE':
        DownloadHistory.objects.filter(user=request.user).delete()
        return Response({'success': True})

    kind = request.query_params.get('type', '')
    query = request.query_params.get('q', '').strip()[:100]
    limit = min(100, max(1, int(request.query_params.get('limit', 50))))
    before = request.query_params.get('before')

    qs = DownloadHistory.objects.filter(user=request.user)
    if kind in ('audio', 'video'):
        qs = qs.filter(type=kind)
    if query:
        qs = qs.filter(title__icontains=query)
    if before:
        try:
            ref = DownloadHistory.objects.get(id=int(before), user=request.user)
            qs = qs.filter(date__lt=ref.date)
        except Exception:
            pass

    items = qs.select_related('task')[:limit]
    result = []
    for item in items:
        result.append({
            'id': item.id,
            'title': item.title,
            'type': item.type,
            'date': item.date.isoformat(),
            'url': item.video_id,
            'file_size': item.file_size,
            'task_id': str(item.task.id) if item.task else None,
            'task_status': item.task.status if item.task else 'completed',
        })
    return Response(result)


@api_view(['POST'])
def retry_history_view(request, history_id):
    if not request.user.is_authenticated:
        return Response({'error': 'No autenticado'}, status=status.HTTP_401_UNAUTHORIZED)

    history = DownloadHistory.objects.filter(id=history_id, user=request.user).first()
    if not history:
        return Response({'error': 'Descarga no encontrada'}, status=status.HTTP_404_NOT_FOUND)

    url = youtube_url(history.video_id)
    if not url:
        return Response({'error': 'El historial no contiene una URL válida de YouTube'}, status=status.HTTP_400_BAD_REQUEST)

    new_job = DownloadJob.objects.create(
        user=request.user,
        url=url,
        tipo=history.type,
        format_id=history.format,
        titulo=history.title,
        status='pending',
    )
    get_queue_worker().start()
    return Response({'task_id': str(new_job.id), 'status': 'pending'}, status=status.HTTP_202_ACCEPTED)


# -------------------------------------------------------------
# -------------------------------------------------------------
# ADMIN VIEWS
# -------------------------------------------------------------
def is_admin_user(user):
    return user.is_authenticated and (user.is_staff or user.is_superuser)


def _dir_size_bytes(p: Path) -> int:
    if not p.exists():
        return 0
    total = 0
    for f in p.rglob('*'):
        try:
            if f.is_file():
                total += f.stat().st_size
        except (FileNotFoundError, PermissionError):
            continue
    return total


def _has_incomplete_files(p: Path) -> bool:
    if not p.exists():
        return False
    for f in p.iterdir():
        if f.name.endswith(('.part', '.ytdl', '.temp', '.f1', '.f2')):
            return True
    return False


@api_view(['GET'])
def admin_stats_view(request):
    if not is_admin_user(request.user):
        return Response({'error': 'Acceso denegado'}, status=status.HTTP_403_FORBIDDEN)

    downloads_dir = get_downloads_dir()
    mb = 1024 * 1024

    dl_size = _dir_size_bytes(downloads_dir)
    tmp_size = _dir_size_bytes(TEMP_DIR)
    usage = shutil.disk_usage(downloads_dir)
    free_disk = usage.free
    total_disk = usage.total
    used_disk_pct = round(((total_disk - free_disk) / total_disk) * 100, 1) if total_disk else 0

    total_users = User.objects.count()
    active_users = User.objects.filter(is_active=True).count()
    admin_users = User.objects.filter(models.Q(is_staff=True) | models.Q(is_superuser=True)).count()

    total_downloads = DownloadHistory.objects.count()
    today_downloads = DownloadHistory.objects.filter(date__date=timezone.now().date()).count()
    audio_downloads = DownloadHistory.objects.filter(type='audio').count()
    video_downloads = DownloadHistory.objects.filter(type='video').count()

    active_tasks = DownloadJob.objects.filter(status__in=ACTIVE_STATUSES).count()
    failed_jobs_qs = DownloadJob.objects.filter(status__in=['error', 'cancelled', 'expired'])
    failed_tasks_count = DownloadJob.objects.filter(status='error').count()

    # Calculate disk space occupied by failed/cancelled/expired or orphan folders
    all_jobs_map = {str(j.id): j.status for j in DownloadJob.objects.all()}
    failed_bytes = tmp_size
    orphan_folders_count = 0
    if downloads_dir.exists():
        for folder in downloads_dir.iterdir():
            if not folder.is_dir():
                continue
            st = all_jobs_map.get(folder.name)
            if st is None:
                orphan_folders_count += 1
                failed_bytes += _dir_size_bytes(folder)
            elif st in ('error', 'cancelled', 'expired'):
                failed_bytes += _dir_size_bytes(folder)
            elif st not in ('downloading', 'pausing', 'paused') and _has_incomplete_files(folder):
                failed_bytes += _dir_size_bytes(folder)

    since_24h = timezone.now() - timezone.timedelta(hours=24)
    guest_jobs_24h = DownloadJob.objects.filter(user__isnull=True, created_at__gte=since_24h).count()
    account_jobs_24h = DownloadJob.objects.filter(user__isnull=False, created_at__gte=since_24h).count()
    failures_24h = DownloadJob.objects.filter(error__isnull=False, created_at__gte=since_24h).count()
    completed_24h = DownloadJob.objects.filter(status='completed', created_at__gte=since_24h).count()

    top_users = (
        User.objects.annotate(download_count=Count('downloads'))
        .order_by('-download_count')[:5]
        .values('username', 'email', 'download_count')
    )

    downloads_by_day = []
    for i in range(6, -1, -1):
        d = (timezone.now() - timezone.timedelta(days=i)).date()
        cnt = DownloadHistory.objects.filter(date__date=d).count()
        downloads_by_day.append({'day': d.strftime('%d/%m'), 'date': str(d), 'count': cnt})

    status_counts = dict(DownloadJob.objects.values('status').annotate(total=Count('id')).values_list('status', 'total'))
    app_settings = AppSettings.get_settings()

    return Response({
        'users': {'total': total_users, 'active': active_users, 'admins': admin_users},
        'downloads': {
            'total': total_downloads,
            'today': today_downloads,
            'audio': audio_downloads,
            'video': video_downloads,
        },
        'system': {
            'disk_usage_mb': round((dl_size + tmp_size) / mb, 2),
            'downloads_mb': round(dl_size / mb, 2),
            'temporary_mb': round(tmp_size / mb, 2),
            'free_mb': round(free_disk / mb, 1),
            'total_disk_mb': round(total_disk / mb, 1),
            'disk_percent': used_disk_pct,
            'active_tasks': active_tasks,
            'failed_tasks_count': failed_tasks_count,
            'failed_Jobs_total': failed_jobs_qs.count(),
            'orphan_folders_count': orphan_folders_count,
            'failed_storage_mb': round(failed_bytes / mb, 2),
            'queue_paused': app_settings.queue_paused,
        },
        'activity': {
            'guests': guest_jobs_24h,
            'accounts': account_jobs_24h,
            'failures': failures_24h,
            'completed': completed_24h,
        },
        'status_counts': status_counts,
        'top_users': list(top_users),
        'downloads_by_day': downloads_by_day,
    })


@api_view(['GET', 'POST'])
def admin_users_view(request):
    if not is_admin_user(request.user):
        return Response({'error': 'Acceso denegado'}, status=status.HTTP_403_FORBIDDEN)

    if request.method == 'POST':
        data = request.data
        username = (data.get('username') or '').strip()
        email = (data.get('email') or '').strip().lower()
        password = data.get('password') or ''
        is_admin = bool(data.get('is_admin', False))

        if len(username) < 3:
            return Response({'error': 'El nombre de usuario debe tener al menos 3 caracteres'}, status=status.HTTP_400_BAD_REQUEST)
        if len(password) < 6:
            return Response({'error': 'La contraseña debe tener al menos 6 caracteres'}, status=status.HTTP_400_BAD_REQUEST)
        if User.objects.filter(username__iexact=username).exists():
            return Response({'error': 'El nombre de usuario ya existe'}, status=status.HTTP_409_CONFLICT)
        if email and User.objects.filter(email__iexact=email).exists():
            return Response({'error': 'El correo electrónico ya está registrado'}, status=status.HTTP_409_CONFLICT)

        new_user = User.objects.create_user(
            username=username,
            email=email or f"{username}@dynatube.local",
            password=password,
        )
        new_user.is_staff = is_admin
        new_user.is_superuser = is_admin
        new_user.save()
        AdminEvent.objects.create(actor=request.user, action='user_create', target=f'{username} (admin={is_admin})')
        return Response({'success': True, 'id': new_user.id, 'username': new_user.username}, status=status.HTTP_201_CREATED)

    users = User.objects.annotate(download_count=Count('downloads')).order_by('-date_joined')
    result = []
    for u in users:
        result.append({
            'id': u.id,
            'username': u.username,
            'email': u.email,
            'full_name': u.first_name,
            'is_active': u.is_active,
            'is_admin': u.is_staff or u.is_superuser,
            'created_at': u.date_joined.isoformat(),
            'last_login': u.last_login.isoformat() if u.last_login else None,
            'download_count': u.download_count,
        })
    return Response(result)


@api_view(['PUT', 'DELETE'])
def admin_user_detail_view(request, user_id):
    if not is_admin_user(request.user):
        return Response({'error': 'Acceso denegado'}, status=status.HTTP_403_FORBIDDEN)

    target_user = User.objects.filter(id=user_id).first()
    if not target_user:
        return Response({'error': 'Usuario no encontrado'}, status=status.HTTP_404_NOT_FOUND)

    if request.method == 'DELETE':
        if target_user == request.user:
            return Response({'error': 'No puedes eliminarte a ti mismo'}, status=status.HTTP_400_BAD_REQUEST)
        uname = target_user.username
        target_user.delete()
        AdminEvent.objects.create(actor=request.user, action='user_delete', target=f'#{user_id} ({uname})')
        return Response({'success': True})

    data = request.data
    is_active = data.get('is_active')
    is_admin = data.get('is_admin')
    new_password = data.get('password')

    if target_user == request.user and (is_active is False or is_admin is False):
        return Response({'error': 'Tu cuenta debe conservar el acceso de administrador'}, status=status.HTTP_409_CONFLICT)

    changes = []
    if is_active is not None:
        target_user.is_active = bool(is_active)
        changes.append(f'activo={target_user.is_active}')
    if is_admin is not None:
        target_user.is_staff = bool(is_admin)
        target_user.is_superuser = bool(is_admin)
        changes.append(f'admin={target_user.is_staff}')
    if new_password:
        if len(new_password) < 6:
            return Response({'error': 'La nueva contraseña debe tener mínimo 6 caracteres'}, status=status.HTTP_400_BAD_REQUEST)
        target_user.set_password(new_password)
        changes.append('contraseña actualizada')

    target_user.save()
    AdminEvent.objects.create(
        actor=request.user,
        action='user_update',
        target=f'{target_user.username} (#{user_id}) · ' + ', '.join(changes)
    )
    return Response({'success': True})


@api_view(['GET'])
def admin_downloads_view(request):
    if not is_admin_user(request.user):
        return Response({'error': 'Acceso denegado'}, status=status.HTTP_403_FORBIDDEN)

    limit = min(100, max(1, int(request.query_params.get('limit', 100))))
    downloads = DownloadHistory.objects.select_related('user').order_by('-date')[:limit]
    result = []
    for d in downloads:
        result.append({
            'id': d.id,
            'username': d.user.username if d.user else None,
            'title': d.title,
            'type': d.type,
            'file_size': d.file_size,
            'date': d.date.isoformat(),
            'video_id': d.video_id,
            'status': d.status,
        })
    return Response(result)


@api_view(['POST'])
def admin_cleanup_view(request):
    """Elimina los archivos físicos de todas las tareas ya completadas o vencidas."""
    if not is_admin_user(request.user):
        return Response({'error': 'Acceso denegado'}, status=status.HTTP_403_FORBIDDEN)

    downloads_dir = get_downloads_dir()
    mb = 1024 * 1024
    freed_bytes = 0
    cleaned_count = 0

    finished_jobs = DownloadJob.objects.filter(status__in=['completed', 'expired', 'cancelled'])
    for job in finished_jobs:
        folder = downloads_dir / str(job.id)
        if folder.exists():
            freed_bytes += _dir_size_bytes(folder)
            shutil.rmtree(folder, ignore_errors=True)
            cleaned_count += 1
        if not job.files_removed:
            job.files_removed = True
            job.save(update_fields=['files_removed', 'updated_at'])

    worker = get_queue_worker()
    worker._run_cleanup(force=True)
    freed_mb = round(freed_bytes / mb, 2)
    AdminEvent.objects.create(
        actor=request.user,
        action='cleanup',
        target=f'{cleaned_count} carpetas finalizadas · {freed_mb} MB liberados'
    )
    return Response({
        'success': True,
        'cleaned_count': cleaned_count,
        'freed_mb': freed_mb,
        'message': f'Limpieza completada: {cleaned_count} carpetas eliminadas ({freed_mb} MB liberados)'
    })


@api_view(['POST'])
def admin_cleanup_failed_view(request):
    """
    Elimina todos los archivos que no se descargaron por un error, tareas canceladas/vencidas,
    archivos incompletos (.part, .ytdl) y carpetas huérfanas, limpiando también los registros con error.
    """
    if not is_admin_user(request.user):
        return Response({'error': 'Acceso denegado'}, status=status.HTTP_403_FORBIDDEN)

    downloads_dir = get_downloads_dir()
    mb = 1024 * 1024
    freed_bytes = 0
    removed_folders = 0

    # 1. Limpiar archivos temporales de conversión
    if TEMP_DIR.exists():
        for item in TEMP_DIR.iterdir():
            try:
                if item.is_file():
                    freed_bytes += item.stat().st_size
                    item.unlink(missing_ok=True)
                elif item.is_dir():
                    freed_bytes += _dir_size_bytes(item)
                    shutil.rmtree(item, ignore_errors=True)
            except Exception:
                pass

    # 2. Mapa de todas las tareas actuales en base de datos
    jobs_by_id = {str(j.id): j for j in DownloadJob.objects.all()}

    # 3. Escanear carpetas físicas en downloads/
    if downloads_dir.exists():
        for folder in downloads_dir.iterdir():
            if not folder.is_dir():
                continue
            job = jobs_by_id.get(folder.name)
            should_delete = False
            if job is None:
                # Carpeta huérfana sin tarea en la BD
                should_delete = True
            elif job.status in ('error', 'cancelled', 'expired'):
                # Tarea fallida, cancelada o expirada
                should_delete = True
            elif job.status not in ('downloading', 'pausing', 'paused') and _has_incomplete_files(folder):
                # Archivos incompletos (.part / .ytdl) que no están descargándose
                should_delete = True

            if should_delete:
                freed_bytes += _dir_size_bytes(folder)
                shutil.rmtree(folder, ignore_errors=True)
                removed_folders += 1

    # 4. Limpiar de la cola las tareas con error, canceladas o vencidas
    delete_records = request.data.get('delete_records', True)
    failed_qs = DownloadJob.objects.filter(status__in=['error', 'cancelled', 'expired'])
    removed_jobs = failed_qs.count()
    if delete_records:
        failed_qs.delete()
    else:
        failed_qs.update(files_removed=True, updated_at=timezone.now())

    freed_mb = round(freed_bytes / mb, 2)
    AdminEvent.objects.create(
        actor=request.user,
        action='cleanup_failed',
        target=f'{removed_jobs} tareas con error/canceladas · {removed_folders} carpetas · {freed_mb} MB liberados'
    )
    return Response({
        'success': True,
        'removed_folders': removed_folders,
        'removed_jobs': removed_jobs,
        'freed_mb': freed_mb,
        'message': f'Se eliminaron {removed_jobs} tareas fallidas, {removed_folders} carpetas residuales y se liberaron {freed_mb} MB'
    })


@api_view(['GET', 'DELETE'])
def admin_storage_view(request, folder_name=None):
    """Explorador de carpetas en el directorio de descargas y borrado selectivo."""
    if not is_admin_user(request.user):
        return Response({'error': 'Acceso denegado'}, status=status.HTTP_403_FORBIDDEN)

    downloads_dir = get_downloads_dir()
    mb = 1024 * 1024

    if request.method == 'DELETE':
        if not folder_name or '/' in folder_name or '\\' in folder_name or '..' in folder_name:
            return Response({'error': 'Nombre de carpeta inválido'}, status=status.HTTP_400_BAD_REQUEST)
        target_dir = downloads_dir / folder_name
        freed_bytes = 0
        if target_dir.exists() and target_dir.is_dir():
            freed_bytes = _dir_size_bytes(target_dir)
            shutil.rmtree(target_dir, ignore_errors=True)
        job = DownloadJob.objects.filter(id=folder_name).first()
        if job:
            if job.status in ('downloading', 'pending', 'paused', 'pausing'):
                job.status = 'cancelled'
            job.files_removed = True
            job.save(update_fields=['status', 'files_removed', 'updated_at'])
        freed_mb = round(freed_bytes / mb, 2)
        AdminEvent.objects.create(actor=request.user, action='storage_delete', target=f'{folder_name} ({freed_mb} MB)')
        return Response({'success': True, 'freed_mb': freed_mb, 'message': f'Carpeta eliminada ({freed_mb} MB liberados)'})

    jobs_by_id = {str(j.id): j for j in DownloadJob.objects.select_related('user').all()}
    items = []
    if downloads_dir.exists():
        for folder in downloads_dir.iterdir():
            if not folder.is_dir():
                continue
            size_b = _dir_size_bytes(folder)
            files = [f.name for f in folder.iterdir() if f.is_file()]
            has_inc = _has_incomplete_files(folder)
            job = jobs_by_id.get(folder.name)
            items.append({
                'folder': folder.name,
                'size_mb': round(size_b / mb, 2),
                'files_count': len(files),
                'files': files[:5],
                'has_incomplete': has_inc,
                'job_status': job.status if job else 'orphan',
                'title': job.titulo if job else 'Carpeta huérfana / Residual',
                'username': (job.user.username if job.user else 'Invitado') if job else '—',
                'error': job.error if job else None,
                'updated_at': timezone.datetime.fromtimestamp(folder.stat().st_mtime, tz=timezone.get_current_timezone()).isoformat(),
            })

    items.sort(key=lambda x: x['size_mb'], reverse=True)
    return Response({'items': items})


@api_view(['POST'])
def admin_bulk_jobs_view(request):
    """Acciones masivas sobre la cola del servidor."""
    if not is_admin_user(request.user):
        return Response({'error': 'Acceso denegado'}, status=status.HTTP_403_FORBIDDEN)

    action = request.data.get('action')
    downloads_dir = get_downloads_dir()

    if action == 'retry_failed':
        failed_jobs = list(DownloadJob.objects.filter(status='error'))
        retried = 0
        for job in failed_jobs:
            job.status = 'pending'
            job.error = None
            job.progress = 0
            job.save(update_fields=['status', 'error', 'progress', 'updated_at'])
            retried += 1
            if 'test' not in sys.argv:
                try:
                    from .tasks import execute_download_task
                    execute_download_task.delay(str(job.id))
                except Exception:
                    get_queue_worker().start()
        AdminEvent.objects.create(actor=request.user, action='bulk_retry', target=f'{retried} tareas reintentadas')
        return Response({'success': True, 'count': retried, 'message': f'{retried} tareas con error puestas en cola nuevamente'})

    elif action == 'cancel_active':
        active_jobs = list(DownloadJob.objects.filter(status__in=['pending', 'downloading', 'paused', 'pausing']))
        for job in active_jobs:
            job.status = 'cancelled'
            job.save(update_fields=['status', 'updated_at'])
            shutil.rmtree(downloads_dir / str(job.id), ignore_errors=True)
        AdminEvent.objects.create(actor=request.user, action='bulk_cancel', target=f'{len(active_jobs)} tareas canceladas')
        return Response({'success': True, 'count': len(active_jobs), 'message': f'{len(active_jobs)} tareas activas fueron canceladas'})

    elif action == 'toggle_pause_queue':
        app_settings = AppSettings.get_settings()
        app_settings.queue_paused = not app_settings.queue_paused
        app_settings.save(update_fields=['queue_paused'])
        state_str = 'pausada' if app_settings.queue_paused else 'reanudada'
        AdminEvent.objects.create(actor=request.user, action='settings_update', target=f'Cola {state_str}')
        return Response({'success': True, 'queue_paused': app_settings.queue_paused, 'message': f'Cola global {state_str}'})

    return Response({'error': 'Acción masiva no reconocida'}, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET'])
def admin_sessions_view(request):
    if not is_admin_user(request.user):
        return Response({'error': 'Acceso denegado'}, status=status.HTTP_403_FORBIDDEN)
    users = User.objects.filter(is_active=True).exclude(last_login__isnull=True).order_by('-last_login')[:50]
    result = []
    for u in users:
        result.append({
            'id': u.id,
            'user_id': u.id,
            'username': u.username,
            'ip_address': 'Local / JWT',
            'user_agent': 'Navegador Web',
            'created_at': u.last_login.isoformat() if u.last_login else u.date_joined.isoformat(),
            'expires_at': (u.last_login + timezone.timedelta(days=30)).isoformat() if u.last_login else '',
        })
    return Response(result)


@api_view(['DELETE'])
def admin_revoke_session_view(request, session_id):
    if not is_admin_user(request.user):
        return Response({'error': 'Acceso denegado'}, status=status.HTTP_403_FORBIDDEN)
    AdminEvent.objects.create(actor=request.user, action='session_revoke', target=str(session_id))
    return Response({'success': True})


@api_view(['GET', 'PUT'])
def admin_settings_view(request):
    if not is_admin_user(request.user):
        return Response({'error': 'Acceso denegado'}, status=status.HTTP_403_FORBIDDEN)

    app_settings = AppSettings.get_settings()
    if request.method == 'GET':
        return Response(app_settings.to_dict())

    data = request.data
    for field in ['parallel_jobs', 'retention_hours', 'cache_seconds', 'max_job_size_mb', 'max_user_quota_mb', 'max_total_storage_mb']:
        if field in data and isinstance(data[field], (int, float)):
            setattr(app_settings, field, int(data[field]))
    for field in ['queue_paused', 'guest_downloads', 'admin_unlimited_storage']:
        if field in data and isinstance(data[field], bool):
            setattr(app_settings, field, data[field])

    app_settings.save()
    if 'cache_seconds' in data:
        metadata_cache.clear()
    AdminEvent.objects.create(actor=request.user, action='settings_update', target=str(data))
    return Response(app_settings.to_dict())


@api_view(['POST'])
def admin_diagnostics_view(request):
    if not is_admin_user(request.user):
        return Response({'error': 'Acceso denegado'}, status=status.HTTP_403_FORBIDDEN)

    checks = diag_service.run_checks(get_downloads_dir(), TEMP_DIR)
    return Response({'checks': checks})


@api_view(['GET'])
def admin_jobs_view(request):
    if not is_admin_user(request.user):
        return Response({'error': 'Acceso denegado'}, status=status.HTTP_403_FORBIDDEN)

    qs = DownloadJob.objects.select_related('user').all()
    filter_status = request.query_params.get('status', '')
    owner = request.query_params.get('owner', '')
    search_q = request.query_params.get('q', '').strip()

    if filter_status:
        qs = qs.filter(status=filter_status)
    if owner == 'guest':
        qs = qs.filter(user__isnull=True)
    elif owner == 'account':
        qs = qs.filter(user__isnull=False)
    if search_q:
        qs = qs.filter(models.Q(titulo__icontains=search_q) | models.Q(error__icontains=search_q))

    counts = dict(DownloadJob.objects.values('status').annotate(total=Count('id')).values_list('status', 'total'))
    jobs = qs.order_by(
        models.F('priority_at').desc(nulls_last=True),
        '-created_at'
    )[:100]

    downloads_dir = get_downloads_dir()
    mb = 1024 * 1024
    job_list = []
    for j in jobs:
        d = task_to_dict(j, request)
        d['username'] = j.user.username if j.user else 'Invitado'
        folder = downloads_dir / str(j.id)
        d['disk_mb'] = round(_dir_size_bytes(folder) / mb, 2) if folder.exists() else 0
        job_list.append(d)

    return Response({'jobs': job_list, 'counts': counts})


@api_view(['POST'])
def admin_control_job_view(request, task_id, action):
    if not is_admin_user(request.user):
        return Response({'error': 'Acceso denegado'}, status=status.HTTP_403_FORBIDDEN)

    job = DownloadJob.objects.filter(id=task_id).first()
    if not job:
        return Response({'error': 'Tarea no encontrada'}, status=status.HTTP_404_NOT_FOUND)

    if action in ('prioritize', 'normal_priority'):
        job.priority_at = timezone.now() if action == 'prioritize' else None
        job.save(update_fields=['priority_at', 'updated_at'])
        AdminEvent.objects.create(actor=request.user, action=f'task_{action}', target=str(task_id))
        return Response({'task_id': str(job.id), 'status': job.status, 'priority_at': job.priority_at})

    if action == 'delete':
        shutil.rmtree(get_downloads_dir() / str(job.id), ignore_errors=True)
        title = job.titulo
        job.delete()
        AdminEvent.objects.create(actor=request.user, action='task_delete', target=f'{title} ({task_id})')
        return Response({'success': True, 'deleted': str(task_id)})

    transitions = {
        'pause': {'pending': 'paused', 'downloading': 'pausing'},
        'resume': {'paused': 'pending'},
        'cancel': {'pending': 'cancelled', 'paused': 'cancelled', 'pausing': 'cancelling', 'downloading': 'cancelling'},
    }
    if action in transitions:
        next_status = transitions[action].get(job.status)
        if next_status:
            job.status = next_status
            job.save(update_fields=['status', 'updated_at'])
            if next_status == 'cancelled':
                shutil.rmtree(get_downloads_dir() / str(job.id), ignore_errors=True)
            AdminEvent.objects.create(actor=request.user, action=f'task_{action}', target=str(task_id))
            return Response({'task_id': str(job.id), 'status': next_status})
    elif action == 'retry':
        shutil.rmtree(get_downloads_dir() / str(job.id), ignore_errors=True)
        job.status = 'pending'
        job.progress = 0
        job.error = None
        job.user = job.user or request.user
        if job.user:
            job.guest_id = None
        job.save(update_fields=['status', 'progress', 'error', 'user', 'guest_id', 'updated_at'])
        if 'test' not in sys.argv:
            try:
                from .tasks import execute_download_task
                execute_download_task.delay(str(job.id))
            except Exception:
                get_queue_worker().start()
        AdminEvent.objects.create(actor=request.user, action='task_retry', target=str(task_id))
        return Response({'task_id': str(job.id), 'status': 'pending'}, status=status.HTTP_202_ACCEPTED)

    return Response({'error': 'Acción no permitida'}, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET'])
def admin_audit_view(request):
    if not is_admin_user(request.user):
        return Response({'error': 'Acceso denegado'}, status=status.HTTP_403_FORBIDDEN)

    events = AdminEvent.objects.select_related('actor').order_by('-id')[:100]
    result = []
    for e in events:
        result.append({
            'id': e.id,
            'action': e.action,
            'target': e.target,
            'created_at': e.created_at.isoformat(),
            'username': e.actor.username if e.actor else 'Sistema',
        })
    return Response(result)


@api_view(['DELETE'])
def admin_clear_cache_view(request):
    if not is_admin_user(request.user):
        return Response({'error': 'Acceso denegado'}, status=status.HTTP_403_FORBIDDEN)

    metadata_cache.clear()
    AdminEvent.objects.create(actor=request.user, action='cache_clear', target='Caché de búsqueda y metadatos')
    return Response({'success': True})
