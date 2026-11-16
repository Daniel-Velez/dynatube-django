"""Download storage budgets, including partial and postprocessed files."""
import os
import shutil
from pathlib import Path

# Minimum physical disk safety buffer: 500 MB to prevent disk OS freezing
MIN_PHYSICAL_FREE_BYTES = 500 * 1024 * 1024


def directory_bytes(root: Path) -> int:
    total = 0
    if not root.exists():
        return 0
    for path in root.rglob("*"):
        try:
            if path.is_file():
                total += path.stat().st_size
        except (FileNotFoundError, PermissionError):
            continue
    return total


def storage_error(
    root: Path,
    directory: Path,
    owned_ids: list,
    user=None,
    is_admin: bool = False,
    app_settings=None
) -> str | None:
    """
    Verifica las cuotas y presupuestos de almacenamiento.
    Si el usuario es administrador y admin_unlimited_storage está activado,
    no se le aplica ninguna restricción de cuota de almacenamiento.
    """
    # 1. Comprobación crítica de espacio en disco físico real
    try:
        if shutil.disk_usage(root).free < MIN_PHYSICAL_FREE_BYTES:
            return "No hay suficiente espacio libre en el disco del servidor para continuar"
    except Exception:
        pass

    if app_settings is None:
        try:
            from dynatube_app.models import AppSettings
            app_settings = AppSettings.get_settings()
        except Exception:
            app_settings = None

    admin_unlimited = getattr(app_settings, 'admin_unlimited_storage', True) if app_settings else True
    user_is_admin = is_admin or (user and (getattr(user, 'is_staff', False) or getattr(user, 'is_superuser', False)))

    # Administradores con almacenamiento ilimitado: sin restricciones de cuota
    if user_is_admin and admin_unlimited:
        return None

    # Límites configurables (en MB). 0 significa sin límite.
    job_limit_mb = getattr(app_settings, 'max_job_size_mb', 10240) if app_settings else 10240
    user_quota_mb = getattr(app_settings, 'max_user_quota_mb', 51200) if app_settings else 51200
    total_storage_mb = getattr(app_settings, 'max_total_storage_mb', 102400) if app_settings else 102400

    # Límite por descarga individual
    if job_limit_mb > 0:
        max_job_bytes = job_limit_mb * 1024 * 1024
        if directory_bytes(directory) >= max_job_bytes:
            unit = "GiB" if job_limit_mb >= 1024 else "MB"
            val = round(job_limit_mb / 1024, 1) if job_limit_mb >= 1024 else job_limit_mb
            return f"La descarga superó el límite individual de {val} {unit}"

    # Cuota acumulada por usuario o invitado
    if user_quota_mb > 0:
        max_user_bytes = user_quota_mb * 1024 * 1024
        current_user_bytes = sum(directory_bytes(root / str(task_id)) for task_id in owned_ids)
        if current_user_bytes >= max_user_bytes:
            unit = "GiB" if user_quota_mb >= 1024 else "MB"
            val = round(user_quota_mb / 1024, 1) if user_quota_mb >= 1024 else user_quota_mb
            return f"Se alcanzó la cuota de almacenamiento de {val} {unit}"

    # Límite total del servidor
    if total_storage_mb > 0:
        max_total_bytes = total_storage_mb * 1024 * 1024
        if directory_bytes(root) >= max_total_bytes:
            return "Se alcanzó el límite global de almacenamiento de descargas"

    return None
