from django.urls import path
from . import views

urlpatterns = [
    # Auth & Public Config
    path('config', views.public_config_view, name='public_config'),
    path('auth/register', views.auth_register, name='auth_register'),
    path('auth/login', views.auth_login, name='auth_login'),
    path('auth/me', views.auth_me, name='auth_me'),
    path('auth/change-password', views.auth_change_password, name='auth_change_password'),
    path('auth/refresh', views.auth_refresh, name='auth_refresh'),
    path('auth/logout', views.auth_logout, name='auth_logout'),

    # Media & Search
    path('search', views.search_videos_view, name='search_videos'),
    path('qualities', views.get_qualities_view, name='get_qualities'),

    # Downloads & Tasks
    path('download', views.start_download_view, name='start_download'),
    path('tasks', views.list_tasks_view, name='list_tasks'),
    path('tasks/stream', views.task_stream_view, name='tasks_stream'),
    path('tasks/completed', views.dismiss_completed_tasks_view, name='dismiss_completed_tasks'),
    path('task/<uuid:task_id>', views.task_detail_view, name='task_detail'),
    path('download/<uuid:task_id>', views.download_file_view, name='download_file'),

    # Converter
    path('convert', views.convert_to_mp3_view, name='convert_to_mp3'),

    # History
    path('history', views.history_view, name='history'),
    path('history/<int:history_id>/retry', views.retry_history_view, name='retry_history'),

    # Admin
    path('admin/stats', views.admin_stats_view, name='admin_stats'),
    path('admin/users', views.admin_users_view, name='admin_users'),
    path('admin/users/<int:user_id>', views.admin_user_detail_view, name='admin_user_detail'),
    path('admin/downloads', views.admin_downloads_view, name='admin_downloads'),
    path('admin/cleanup', views.admin_cleanup_view, name='admin_cleanup'),
    path('admin/cleanup-failed', views.admin_cleanup_failed_view, name='admin_cleanup_failed'),
    path('admin/storage', views.admin_storage_view, name='admin_storage'),
    path('admin/storage/<str:folder_name>', views.admin_storage_view, name='admin_storage_delete'),
    path('admin/sessions', views.admin_sessions_view, name='admin_sessions'),
    path('admin/sessions/revoke-all', views.admin_revoke_all_sessions_view, name='admin_revoke_all_sessions'),
    path('admin/sessions/<str:session_id>', views.admin_revoke_session_view, name='admin_revoke_session'),
    path('admin/settings', views.admin_settings_view, name='admin_settings'),
    path('admin/diagnostics', views.admin_diagnostics_view, name='admin_diagnostics'),
    path('admin/cookies', views.admin_cookies_view, name='admin_cookies'),
    path('admin/system-info', views.admin_system_info_view, name='admin_system_info'),
    path('admin/export/<str:dataset>', views.admin_export_csv_view, name='admin_export_csv'),
    path('admin/jobs', views.admin_jobs_view, name='admin_jobs'),
    path('admin/jobs-bulk', views.admin_bulk_jobs_view, name='admin_bulk_jobs'),
    path('admin/jobs/<uuid:task_id>/<str:action>', views.admin_control_job_view, name='admin_control_job'),
    path('admin/audit', views.admin_audit_view, name='admin_audit'),
    path('admin/cache', views.admin_clear_cache_view, name='admin_clear_cache'),
]
