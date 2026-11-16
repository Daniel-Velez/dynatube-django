import shutil
import subprocess
import uuid
from pathlib import Path
from django.conf import settings
from .media import VIDEO_ID


def sanitize_filename(filename: str, max_length: int = 200) -> str:
    import re
    forbidden_chars = r'[<>:"/\\|?*]'
    sanitized = re.sub(forbidden_chars, '_', filename)
    sanitized = " ".join(sanitized.split())
    sanitized = sanitized.strip()[:max_length]
    return sanitized if sanitized else "descarga_sin_titulo"


def convert_local_file_to_mp3(uploaded_file, temp_dir: Path) -> tuple[Path | None, str | None]:
    """
    Saves an uploaded file to temp_dir and uses FFmpeg to convert it to MP3.
    Returns (output_path, error_message).
    """
    task_id = str(uuid.uuid4())
    work_dir = temp_dir / task_id
    work_dir.mkdir(parents=True, exist_ok=True)
    input_path = work_dir / 'input'
    output_path = work_dir / 'output.mp3'

    ffmpeg_bin = "ffmpeg"
    bin_dir = getattr(settings, 'BIN_DIR', None)
    if bin_dir:
        candidate = Path(bin_dir) / ('ffmpeg.exe' if Path(bin_dir / 'ffmpeg.exe').exists() else 'ffmpeg')
        if candidate.is_file():
            ffmpeg_bin = str(candidate)

    try:
        with open(input_path, 'wb+') as destination:
            for chunk in uploaded_file.chunks():
                destination.write(chunk)

        subprocess.run(
            [
                ffmpeg_bin,
                '-nostdin',
                '-y',
                '-protocol_whitelist', 'file,pipe',
                '-format_whitelist', 'mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi,wav,mp3,flac,ogg,mpeg,asf,aac',
                '-i', str(input_path),
                '-vn',
                '-threads', '1',
                '-fs', '268435456',  # 256 MB limit
                '-ab', '192k',
                str(output_path)
            ],
            check=True,
            capture_output=True,
            timeout=180,
        )
        return output_path, None
    except subprocess.TimeoutExpired:
        shutil.rmtree(work_dir, ignore_errors=True)
        return None, "La conversión superó el tiempo máximo (3 minutos)"
    except subprocess.CalledProcessError:
        shutil.rmtree(work_dir, ignore_errors=True)
        return None, "El archivo no contiene audio compatible o está dañado"
    except Exception as e:
        shutil.rmtree(work_dir, ignore_errors=True)
        return None, f"Error en la conversión: {str(e)}"
