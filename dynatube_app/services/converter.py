import os
import subprocess
from pathlib import Path
from django.conf import settings


def sanitize_filename(filename: str, max_length: int = 200) -> str:
    import re
    forbidden_chars = r'[<>:"/\\|?*]'
    sanitized = re.sub(forbidden_chars, '_', filename)
    sanitized = " ".join(sanitized.split())
    sanitized = sanitized.strip()[:max_length]
    return sanitized if sanitized else "descarga_sin_titulo"


def convert_path_to_mp3(input_path: Path, output_path: Path):
    ffmpeg = 'ffmpeg'
    candidate = settings.BIN_DIR / ('ffmpeg.exe' if os.name == 'nt' else 'ffmpeg')
    if candidate.is_file():
        ffmpeg = str(candidate)
    subprocess.run([ffmpeg, '-nostdin', '-y', '-protocol_whitelist', 'file,pipe',
                    '-format_whitelist', 'mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi,wav,mp3,flac,ogg,mpeg,asf,aac',
                    '-i', str(input_path), '-vn', '-threads', '1', '-ab', '192k', str(output_path)],
                   check=True, timeout=180)
