import json
import os
import sys
import time
from pathlib import Path
from django.conf import settings
import yt_dlp
from yt_dlp.postprocessor.ffmpeg import (
    FFmpegPostProcessorError,
    FFmpegVideoConvertorPP,
    FFmpegVideoRemuxerPP,
)
from .media import ytdlp_cookie_options


class FastMp4PostProcessor(FFmpegVideoRemuxerPP):
    def run(self, info):
        try:
            return super().run(info)
        except FFmpegPostProcessorError:
            self.to_screen("El MP4 requiere recodificación; se conserva la resolución.")
            return FFmpegVideoConvertorPP(self._downloader, preferedformat="mp4").run(info)


def transfer(task: dict, directory: Path, progress_callback=None, cancel_check=None, max_bytes: int = None):
    """
    Downloads media using yt_dlp and processes via FFmpeg.
    """
    directory.mkdir(parents=True, exist_ok=True)
    last_update = 0

    def progress(data):
        nonlocal last_update
        if cancel_check and cancel_check():
            raise yt_dlp.utils.DownloadError("Descarga cancelada por el usuario")

        downloaded = data.get("downloaded_bytes") or 0
        if max_bytes and downloaded >= max_bytes:
            limit_str = f"{round(max_bytes / 1073741824, 1)} GiB" if max_bytes >= 1073741824 else f"{round(max_bytes / 1048576, 1)} MB"
            raise yt_dlp.utils.DownloadError(f"La descarga superó el límite individual de {limit_str}")

        if data["status"] == "downloading":
            now = time.monotonic()
            if now - last_update < 0.5:
                return
            last_update = now
            total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
            pct = min(98, int(100 * downloaded / total)) if total else 0
            if progress_callback:
                progress_callback({
                    "progress": pct,
                    "downloaded_mb": round(downloaded / 1048576, 1),
                    "total_mb": round(total / 1048576, 1) if total else None,
                })
        elif data["status"] == "finished":
            if progress_callback:
                progress_callback({"progress": 99})

    ffmpeg_location = str(getattr(settings, 'BIN_DIR', Path(__file__).resolve().parent.parent.parent / 'bin'))
    if not (Path(ffmpeg_location) / 'ffmpeg.exe').is_file() and not (Path(ffmpeg_location) / 'ffmpeg').is_file():
        ffmpeg_location = None

    opts = {
        "outtmpl": str(directory / "media.%(ext)s"),
        "quiet": True,
        "noprogress": True,
        "noplaylist": True,
        "continuedl": True,
        "socket_timeout": 15,
        "retries": 2,
        "fragment_retries": 2,
        "concurrent_fragment_downloads": 3,
        "progress_hooks": [progress],
        "js_runtimes": {"node": {}, "deno": {}},
        **ytdlp_cookie_options(),
    }
    if max_bytes:
        opts["max_filesize"] = max_bytes

    try:
        from dynatube_app.models import AppSettings
        rate_mb = getattr(AppSettings.get_settings(), 'rate_limit_mbps', 0)
        if rate_mb and rate_mb > 0:
            opts["ratelimit"] = int(rate_mb * 1024 * 1024)
    except Exception:
        pass

    if ffmpeg_location:
        opts["ffmpeg_location"] = ffmpeg_location

    if task["tipo"] == "audio":
        opts.update(
            format="bestaudio/best",
            writethumbnail=True,
            postprocessors=[
                {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"},
                {"key": "FFmpegMetadata", "add_metadata": True, "add_chapters": False, "add_infojson": False},
                {"key": "EmbedThumbnail"},
            ],
        )
    else:
        format_id = task.get("format_id")
        opts.update(
            format=(
                f"{format_id}+bestaudio[ext=m4a]/{format_id}+bestaudio/{format_id}[acodec!=none]"
                if format_id
                else "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/bestvideo+bestaudio/best"
            ),
            merge_output_format="mp4/mkv",
        )

    with yt_dlp.YoutubeDL(opts) as downloader:
        if task["tipo"] != "audio":
            downloader.add_post_processor(FastMp4PostProcessor(downloader, preferedformat="mp4"))
        return downloader.download([task["url"]])
