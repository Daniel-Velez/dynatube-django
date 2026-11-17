import os
import hashlib
import json
import re
import threading
import time
from collections import OrderedDict
from io import StringIO
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from django.conf import settings
from django.core.cache import cache
import yt_dlp

VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")


def youtube_url(value: str) -> str | None:
    if not isinstance(value, str) or len(value) > 2048:
        return None
    try:
        url = urlsplit(value.strip())
        if url.scheme not in {"http", "https"} or url.username or url.password or url.port is not None:
            return None
    except ValueError:
        return None
    if url.hostname == "youtu.be":
        video_id = url.path.removeprefix("/")
    elif url.hostname in {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}:
        if url.path == "/watch":
            video_id = parse_qs(url.query).get("v", [""])[0]
        else:
            match = re.fullmatch(r"/(?:shorts|live|embed)/([^/]+)/?", url.path)
            video_id = match[1] if match else ""
    else:
        return None
    if VIDEO_ID.fullmatch(video_id):
        return f"https://www.youtube.com/watch?v={video_id}"
    return None


class DistributedMetadataCache:
    """Uses Django's cache backend (Redis in production, LocMem in local)."""
    def get(self, key, load, ttl):
        version = cache.get('yt_meta_version', 1)
        digest = hashlib.sha256(json.dumps(key, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
        cache_key = f"yt_meta:{version}:{digest}"
        try:
            cached_val = cache.get(cache_key)
            if cached_val is not None:
                return cached_val
        except Exception:
            pass

        value = load()
        if value is not None and ttl:
            try:
                cache.set(cache_key, value, timeout=ttl)
            except Exception:
                pass
        return value

    def clear(self):
        try:
            cache.set('yt_meta_version', time.time_ns(), timeout=None)
        except Exception:
            pass


metadata_cache = DistributedMetadataCache()


def get_cookies_file_path() -> Path:
    cookies_file = getattr(settings, 'COOKIES_FILE', None)
    if cookies_file and Path(cookies_file).is_file():
        return Path(cookies_file)
    downloads_dir = Path(getattr(settings, 'DOWNLOADS_DIR', Path(settings.BASE_DIR) / 'downloads'))
    downloads_dir.mkdir(parents=True, exist_ok=True)
    return downloads_dir / '.ytdlp_cookies.txt'


def ytdlp_cookie_options():
    cookie_path = get_cookies_file_path()
    if cookie_path.is_file() and cookie_path.stat().st_size > 10:
        return {'cookiefile': StringIO(cookie_path.read_text(encoding='utf-8', errors='ignore'))}
    browser = getattr(settings, 'YTDLP_BROWSER', '')
    return {'cookiesfrombrowser': (browser,)} if browser else {}


def media_options():
    return {
        'quiet': True,
        'skip_download': True,
        'noplaylist': True,
        'no_warnings': True,
        'socket_timeout': 10,
        'extractor_retries': 1,
        'js_runtimes': {'node': {}, 'deno': {}},
        **ytdlp_cookie_options(),
    }


def video_summary(entry: dict) -> dict | None:
    url = youtube_url(f"https://youtu.be/{entry.get('id', '')}")
    if not url:
        return None
    duration = entry.get('duration')
    mins, secs = divmod(int(duration or 0), 60)
    return {
        'titulo': entry.get('title') or 'Sin título',
        'url': url,
        'thumb': f"https://i.ytimg.com/vi/{entry['id']}/hqdefault.jpg",
        'duracion': 'En vivo' if entry.get('is_live') else f'{mins}:{secs:02d}',
        'uploader': entry.get('uploader') or entry.get('channel') or 'YouTube',
    }


def search_metadata(query: str, count: int = 20) -> list:
    with yt_dlp.YoutubeDL({**media_options(), 'extract_flat': True}) as ydl:
        result = ydl.extract_info(f'ytsearch{count}:{query}', download=False)
        entries = result.get('entries', []) if result else []
        return [video for entry in entries if entry and (video := video_summary(entry))]


def extract_video_metadata(video_url: str) -> dict:
    with yt_dlp.YoutubeDL(media_options()) as ydl:
        info = ydl.extract_info(video_url, download=False) or {}
        qualities = []
        seen = set()
        for fmt in info.get('formats', []):
            vcodec = fmt.get('vcodec')
            if not vcodec or vcodec == 'none':
                continue
            height = fmt.get('height')
            if not height:
                continue
            if height >= 2160:
                label = "2160p (4K)"
            elif height >= 1440:
                label = "1440p (2K)"
            elif height >= 1080:
                label = "1080p (Full HD)"
            elif height >= 720:
                label = "720p (HD)"
            elif height >= 480:
                label = "480p"
            elif height >= 360:
                label = "360p"
            else:
                label = f"{height}p"
            ext = fmt.get('ext', 'mp4').upper()
            fps = fmt.get('fps')
            fps_str = f" {int(fps)}fps" if fps else ""
            size_bytes = fmt.get('filesize') or fmt.get('filesize_approx')
            size_str = f" · {size_bytes/(1024*1024):.1f} MB" if size_bytes else ""
            display = f"{label} - {ext}{fps_str}{size_str}"
            if display not in seen:
                seen.add(display)
                qualities.append({
                    'resolution': display,
                    'format_id': fmt['format_id'],
                    'ext': fmt.get('ext'),
                    'height': height,
                    'filesize': size_bytes
                })
        qualities.sort(key=lambda x: x['height'], reverse=True)

        return {
            'summary': video_summary(info),
            'formats': {
                'title': info.get('title'),
                'thumbnail': info.get('thumbnail'),
                'qualities': qualities
            },
        }
