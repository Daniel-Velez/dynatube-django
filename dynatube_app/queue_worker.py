"""Explicit local executor, sharing Celery's database claims and pipeline."""
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from django.conf import settings
from django.db import close_old_connections

ACTIVE_STATUSES = ['pending', 'downloading', 'pausing', 'paused', 'cancelling']
logger = logging.getLogger(__name__)


def get_downloads_dir():
    root = Path(settings.DOWNLOADS_DIR)
    root.mkdir(parents=True, exist_ok=True)
    return root


class QueueWorker:
    def __init__(self):
        self.running = False
        self.lock = threading.Lock()

    def start(self):
        if settings.JOB_EXECUTOR != 'local' or not settings.JOB_AUTOSTART:
            return
        with self.lock:
            if self.running:
                return
            self.running = True
            threading.Thread(target=self._run_loop, daemon=True).start()

    def stop(self):
        self.running = False

    def _run_loop(self):
        from .tasks import cleanup_storage_task
        from .models import AppSettings
        last_cleanup = 0
        with ThreadPoolExecutor(max_workers=settings.LOCAL_WORKERS) as pool:
            futures = []
            while self.running:
                try:
                    close_old_connections()
                    futures = [f for f in futures if not f.done()]
                    cfg = AppSettings.get_settings()
                    if not cfg.queue_paused:
                        for _ in range(max(0, min(settings.LOCAL_WORKERS, cfg.parallel_jobs) - len(futures))):
                            futures.append(pool.submit(self._execute))
                    if time.monotonic() - last_cleanup > 60:
                        cleanup_storage_task.run()
                        last_cleanup = time.monotonic()
                except Exception:
                    logger.exception('Error del ejecutor local')
                finally:
                    close_old_connections()
                time.sleep(1)

    @staticmethod
    def _execute():
        from .tasks import execute_download_task
        try:
            return execute_download_task.run()
        finally:
            close_old_connections()

    def _run_cleanup(self, force=False):
        from .tasks import cleanup_storage_task
        cleanup_storage_task.run()


worker_instance = QueueWorker()


def get_queue_worker():
    return worker_instance
