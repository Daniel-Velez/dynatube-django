import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from django.conf import settings
from django.db import connection

diagnostic_lock = None  # Django can use threading lock or simple check


def command_details(args, timeout=4):
    result = subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"{args[0]} devolvió el código {result.returncode}.")
    lines = result.stdout.strip().splitlines()
    return lines[0][:240] if lines else "El comando terminó correctamente."


def database_details():
    with connection.cursor() as cursor:
        engine = connection.settings_dict.get('ENGINE', '')
        if 'sqlite' in engine:
            cursor.execute("SELECT sqlite_version()")
            version = cursor.fetchone()[0]
            return f"SQLite {version}. La consulta respondió correctamente."
        elif 'postgresql' in engine:
            cursor.execute("SHOW server_version")
            version = cursor.fetchone()[0]
            return f"PostgreSQL {version}. La consulta respondió correctamente."
        else:
            return f"Base de datos {engine}. Conexión activa."


def storage_details(root: Path):
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryFile(dir=str(root)) as probe:
        probe.write(b"DynaTube")
        probe.seek(0)
        if probe.read() != b"DynaTube":
            raise OSError("La lectura de prueba no coincide.")
    disk = shutil.disk_usage(str(root))
    return f"Lectura y escritura correctas. {disk.free / 1024**3:.2f} GiB libres de {disk.total / 1024**3:.2f} GiB."


def youtube_details():
    from yt_dlp.version import __version__
    import yt_dlp

    video_id = "jNQXAC9IVRw"
    ydl_opts = {
        'simulate': True,
        'quiet': True,
        'no_warnings': True,
        'socket_timeout': 6,
        'retries': 0,
        'extractor_retries': 0,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
        if not info or info.get('id') != video_id:
            raise RuntimeError("El extractor no devolvió el identificador del video de prueba.")
    return f"yt-dlp {__version__}. Extracción pública correcta para {video_id}."


def check(name, inspect):
    started = time.monotonic()
    ok = False
    try:
        detail = inspect()
        ok = True
    except subprocess.TimeoutExpired as error:
        detail = f"El comando excedió el límite de {error.timeout} segundos."
    except FileNotFoundError:
        detail = "El ejecutable o directorio requerido no está disponible."
    except OSError as error:
        detail = f"Error de acceso al almacenamiento o al proceso (errno {error.errno})."
    except Exception as error:
        detail = str(error)
    return {
        "name": name,
        "ok": ok,
        "duration_ms": round((time.monotonic() - started) * 1000),
        "detail": detail
    }


def run_checks(downloads_dir: Path, temp_dir: Path):
    ffmpeg_bin = "ffmpeg"
    bin_dir = getattr(settings, 'BIN_DIR', None)
    if bin_dir:
        candidate = Path(bin_dir) / ('ffmpeg.exe' if Path(bin_dir / 'ffmpeg.exe').exists() else 'ffmpeg')
        if candidate.is_file():
            ffmpeg_bin = str(candidate)

    checks = [
        ("YouTube", youtube_details),
        ("FFmpeg", lambda: command_details([ffmpeg_bin, "-version"], timeout=4)),
        ("Node.js", lambda: command_details(["node", "--version"], timeout=4)),
        ("Base de datos", database_details),
        ("Disco de descargas", lambda: storage_details(downloads_dir)),
        ("Disco temporal", lambda: storage_details(temp_dir)),
    ]
    with ThreadPoolExecutor(max_workers=len(checks)) as pool:
        futures = [pool.submit(check, name, inspect) for name, inspect in checks]
        return [f.result() for f in futures]
