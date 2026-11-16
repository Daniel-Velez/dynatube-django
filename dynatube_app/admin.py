from django.contrib import admin
from .models import AppSettings, DownloadJob, DownloadHistory, AdminEvent


@admin.register(AppSettings)
class AppSettingsAdmin(admin.ModelAdmin):
    list_display = (
        'id', 'parallel_jobs', 'queue_paused', 'guest_downloads',
        'max_job_size_mb', 'max_user_quota_mb', 'admin_unlimited_storage',
        'retention_hours', 'cache_seconds'
    )
    fieldsets = (
        ('Rendimiento y Cola', {
            'fields': ('parallel_jobs', 'queue_paused', 'guest_downloads')
        }),
        ('Límites de Almacenamiento (0 = Ilimitado)', {
            'fields': ('max_job_size_mb', 'max_user_quota_mb', 'max_total_storage_mb', 'admin_unlimited_storage')
        }),
        ('Caché y Retención', {
            'fields': ('retention_hours', 'cache_seconds')
        }),
    )

    def has_add_permission(self, request):
        return not AppSettings.objects.exists()


@admin.register(DownloadJob)
class DownloadJobAdmin(admin.ModelAdmin):
    list_display = ('id', 'titulo', 'tipo', 'status', 'progress', 'user', 'guest_id', 'created_at')
    list_filter = ('status', 'tipo', 'created_at')
    search_fields = ('titulo', 'url', 'id', 'guest_id', 'user__username')
    readonly_fields = ('id', 'created_at', 'updated_at')
    ordering = ('-created_at',)
    actions = ['mark_as_cancelled', 'retry_jobs']

    @admin.action(description="Cancelar tareas seleccionadas")
    def mark_as_cancelled(self, request, queryset):
        queryset.update(status='cancelled')

    @admin.action(description="Reintentar tareas fallidas/canceladas")
    def retry_jobs(self, request, queryset):
        for job in queryset.filter(status__in=['error', 'cancelled', 'expired']):
            DownloadJob.objects.create(
                user=job.user,
                guest_id=job.guest_id,
                url=job.url,
                tipo=job.tipo,
                format_id=job.format_id,
                titulo=job.titulo,
                status='pending'
            )


@admin.register(DownloadHistory)
class DownloadHistoryAdmin(admin.ModelAdmin):
    list_display = ('id', 'title', 'user', 'type', 'file_size', 'date')
    list_filter = ('type', 'date')
    search_fields = ('title', 'video_id', 'user__username')
    ordering = ('-date',)


@admin.register(AdminEvent)
class AdminEventAdmin(admin.ModelAdmin):
    list_display = ('id', 'action', 'actor', 'target', 'created_at')
    list_filter = ('action', 'created_at')
    search_fields = ('action', 'target', 'actor__username')
    ordering = ('-created_at',)
