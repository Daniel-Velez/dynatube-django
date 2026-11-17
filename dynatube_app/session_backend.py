from django.contrib.sessions.backends.cached_db import SessionStore as CachedSessionStore
from django.contrib.sessions.models import Session
from django.utils import timezone


class SessionStore(CachedSessionStore):
    def load(self):
        # A stale cache entry must never resurrect a session revoked during a
        # cache outage. The primary-key lookup also verifies server-side expiry.
        if not self.session_key or not Session.objects.filter(
            session_key=self.session_key, expire_date__gt=timezone.now()
        ).exists():
            return {}
        return super().load()
