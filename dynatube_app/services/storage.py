"""Download storage budgets, including partial and postprocessed files."""
import shutil
from pathlib import Path

JOB_BYTES = 1024 ** 3          # 1 GiB
OWNER_BYTES = 3 * JOB_BYTES    # 3 GiB
TOTAL_BYTES = 10 * JOB_BYTES   # 10 GiB
FREE_BYTES = JOB_BYTES         # 1 GiB free disk minimum


def directory_bytes(root: Path) -> int:
    total = 0
    if not root.exists():
        return 0
    for path in root.rglob("*"):
        try:
            if path.is_file():
                total += path.stat().st_size
        except FileNotFoundError:
            continue
    return total


def storage_error(root: Path, directory: Path, owned_ids: list) -> str | None:
    try:
        if shutil.disk_usage(root).free < FREE_BYTES:
            return "No hay suficiente espacio libre para continuar"
    except Exception:
        pass
    if directory_bytes(directory) >= JOB_BYTES:
        return "La descarga superó el límite de 1 GiB"
    if sum(directory_bytes(root / str(task_id)) for task_id in owned_ids) >= OWNER_BYTES:
        return "Se alcanzó la cuota de almacenamiento de 3 GiB"
    if directory_bytes(root) >= TOTAL_BYTES:
        return "Se alcanzó el límite de almacenamiento de descargas"
    return None
