import os
import re
import threading
import time
from collections import OrderedDict
from io import StringIO
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from django.conf import settings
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


class MetadataCache:
    def __init__(self):
        self.entries = OrderedDict()
        self.lock = threading.Lock()
        self.loads = tuple(threading.Lock() for _ in range(16))
        self.generation = 0

    def get(self, key, load, ttl):
        with self.loads[hash(key) % len(self.loads)]:
            return self.get_or_load(key, load, ttl)

    def get_or_load(self, key, load, ttl):
        with self.lock:
            generation = self.generation
            entry = self.entries.get(key)
            if entry and entry[0] > time.monotonic():
                self.entries.move_to_end(key)
                return entry[1]
        value = load()
        with self.lock:
            if value is not None and generation == self.generation and ttl:
                self.entries[key] = (time.monotonic() + ttl, value)
                self.entries.move_to_end(key)
                if len(self.entries) > 128:
                    self.entries.popitem(last=False)
        return value

    def clear(self):
        with self.lock:
            self.entries.clear()
            self.generation += 1


metadata_cache = MetadataCache()


def ytdlp_cookie_options():
    cookies_file = getattr(settings, 'COOKIES_FILE', None)
    if cookies_file and Path(cookies_file).is_file():
        return {'cookiefile': StringIO(Path(cookies_file).read_text(encoding='utf-8'))}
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
