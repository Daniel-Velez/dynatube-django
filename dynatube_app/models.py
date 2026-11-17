import uuid
from django.db import models
from django.contrib.auth import get_user_model
from django.utils import timezone

User = get_user_model()


class TokenSession(models.Model):
    """Opaque JWT binding; tokens never contain a usable session cookie."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.OneToOneField('sessions.Session', on_delete=models.CASCADE)
    user = models.ForeignKey(User, on_delete=models.CASCADE)


class AppSettings(models.Model):
    parallel_jobs = models.IntegerField(default=2)
    queue_paused = models.BooleanField(default=False)
    guest_downloads = models.BooleanField(default=True)
    retention_hours = models.IntegerField(default=24)
    cache_seconds = models.IntegerField(default=180)
    max_job_size_mb = models.IntegerField(default=10240, help_text="Límite por video en MB (0 = sin límite)")
    max_user_quota_mb = models.IntegerField(default=51200, help_text="Cuota total por usuario o invitado en MB (0 = sin límite)")
    max_total_storage_mb = models.IntegerField(default=102400, help_text="Límite global de almacenamiento en MB (0 = sin límite)")
    admin_unlimited_storage = models.BooleanField(default=True, help_text="Almacenamiento ilimitado para administradores")
    rate_limit_mbps = models.IntegerField(default=0, help_text="Límite de velocidad por descarga en MB/s (0 = sin límite)")
    allow_registration = models.BooleanField(default=True, help_text="Permitir registro público de nuevas cuentas")
    max_active_per_user = models.IntegerField(default=10, help_text="Máximo de descargas activas por usuario")
    system_notice = models.CharField(max_length=280, blank=True, default='', help_text="Aviso global visible para los usuarios")

    class Meta:
        verbose_name = "App Settings"
        verbose_name_plural = "App Settings"

    @classmethod
    def get_settings(cls):
        obj, _ = cls.objects.get_or_create(id=1)
        return obj

    def to_dict(self):
        return {
            'parallel_jobs': self.parallel_jobs,
            'queue_paused': self.queue_paused,
            'guest_downloads': self.guest_downloads,
            'retention_hours': self.retention_hours,
            'cache_seconds': self.cache_seconds,
            'max_job_size_mb': self.max_job_size_mb,
            'max_user_quota_mb': self.max_user_quota_mb,
            'max_total_storage_mb': self.max_total_storage_mb,
            'admin_unlimited_storage': self.admin_unlimited_storage,
            'rate_limit_mbps': self.rate_limit_mbps,
            'allow_registration': self.allow_registration,
            'max_active_per_user': self.max_active_per_user,
            'system_notice': self.system_notice,
        }

    def __str__(self):
        return f"Settings (Parallel: {self.parallel_jobs}, Paused: {self.queue_paused})"


class DownloadJob(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('downloading', 'Downloading'),
        ('pausing', 'Pausing'),
        ('paused', 'Paused'),
        ('cancelling', 'Cancelling'),
        ('cancelled', 'Cancelled'),
        ('completed', 'Completed'),
        ('error', 'Error'),
        ('expired', 'Expired'),
    ]

    TIPO_CHOICES = [
        ('audio', 'Audio'),
        ('video', 'Video'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name='download_jobs')
    guest_id = models.CharField(max_length=64, null=True, blank=True, db_index=True)
    url = models.TextField()
    tipo = models.CharField(max_length=10, choices=TIPO_CHOICES, default='video')
    format_id = models.CharField(max_length=50, null=True, blank=True)
    titulo = models.CharField(max_length=300)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending', db_index=True)
    progress = models.IntegerField(default=0)
    downloaded_mb = models.FloatField(null=True, blank=True)
    total_mb = models.FloatField(null=True, blank=True)
    error = models.TextField(null=True, blank=True)
    attempts = models.IntegerField(default=0)
    priority_at = models.DateTimeField(null=True, blank=True, db_index=True)
    files_removed = models.BooleanField(default=False)
    dismissed = models.BooleanField(default=False)
    source = models.CharField(max_length=10, default='youtube')
    execution_token = models.UUIDField(null=True, blank=True)
    heartbeat_at = models.DateTimeField(null=True, blank=True, db_index=True)
    stored_bytes = models.BigIntegerField(default=0)
    reserved_bytes = models.BigIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['status', 'created_at']),
            models.Index(fields=['user', 'guest_id', '-created_at']),
            models.Index(fields=['priority_at', 'created_at']),
            models.Index(fields=['user', 'guest_id'], name='job_live_storage', condition=models.Q(files_removed=False)),
        ]

    def __str__(self):
        return f"[{self.status.upper()}] {self.titulo[:40]} ({self.tipo})"


class DownloadHistory(models.Model):
    id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='downloads')
    task = models.ForeignKey(DownloadJob, null=True, blank=True, on_delete=models.SET_NULL, related_name='history_entries')
    video_id = models.CharField(max_length=255)
    title = models.TextField()
    thumbnail_url = models.TextField(null=True, blank=True)
    file_path = models.TextField(null=True, blank=True)
    file_size = models.BigIntegerField(null=True, blank=True)
    format = models.CharField(max_length=50, null=True, blank=True)
    type = models.CharField(max_length=20, default='video')
    status = models.CharField(max_length=50, default='completed')
    date = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "Download History"
        verbose_name_plural = "Download Histories"
        ordering = ['-date', '-id']
        indexes = [
            models.Index(fields=['user', '-date']),
        ]

    def __str__(self):
        return f"{self.user.username}: {self.title[:40]}"


class AdminEvent(models.Model):
    id = models.BigAutoField(primary_key=True)
    actor = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name='admin_actions')
    action = models.CharField(max_length=100)
    target = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        actor_name = self.actor.username if self.actor else "System"
        return f"{self.created_at:%Y-%m-%d %H:%M} [{actor_name}] {self.action}: {self.target or ''}"
