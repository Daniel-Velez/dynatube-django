import os
import tempfile
import uuid
from pathlib import Path
from unittest.mock import patch
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.utils import timezone
from .models import AppSettings, DownloadJob
from .services.jobs import AdmissionError, claim_job, control_job, enqueue_job, notify_queue, purge_job
from .tasks import cleanup_storage_task, execute_download_task


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'], JOB_AUTOSTART=False)
class AuditRegressionTests(TestCase):
    def setUp(self):
        cache.clear()
        self.temp = tempfile.TemporaryDirectory(prefix='dynatube-regression-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.override = override_settings(DOWNLOADS_DIR=self.root/'downloads', TEMP_DIR=self.root/'temp')
        self.override.enable()
        self.addCleanup(self.override.disable)
        settings.DOWNLOADS_DIR.mkdir()
        self.user = get_user_model().objects.create_user('owner', password='strong-test-password')
        self.other = get_user_model().objects.create_user('other', password='strong-test-password')
        self.admin = get_user_model().objects.create_superuser('admin', password='strong-test-password')
        self.cfg = AppSettings.get_settings()
        self.client.force_login(self.user)

    def job(self, **kwargs):
        values = {'user': self.user, 'url': 'https://youtu.be/jNQXAC9IVRw', 'titulo': 'private'}
        values.update(kwargs)
        return DownloadJob.objects.create(**values)

    def media(self, job, data=b'complete synthetic media'):
        folder = settings.DOWNLOADS_DIR/str(job.pk)
        folder.mkdir(exist_ok=True)
        (folder/'media.mp4').write_bytes(data)
        return folder

    def test_stream_is_retired_without_leaking_jobs(self):
        self.job(status='completed')
        response = Client().get('/api/tasks/stream')
        self.assertEqual(response.status_code, 410)
        self.assertNotContains(response, 'private', status_code=410)

    def test_signed_file_requires_owner_and_original_session(self):
        job = self.job(status='completed')
        self.media(job)
        url = self.client.get(f'/api/task/{job.pk}').json()['file_url']
        self.assertNotIn(self.client.session.session_key, url)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(b''.join(response.streaming_content))
        self.assertEqual(Client().get(url).status_code, 403)
        other_session = Client()
        other_session.force_login(self.user)
        self.assertEqual(other_session.get(url).status_code, 403)

    def test_missing_final_file_never_serves_partial(self):
        job = self.job(status='completed')
        folder = self.media(job)
        (folder/'media.mp4').rename(folder/'media.mp4.part')
        url = self.client.get(f'/api/task/{job.pk}').json()['file_url']
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_foreign_session_cannot_read_or_control_job(self):
        job = self.job(user=self.other)
        self.assertEqual(self.client.get(f'/api/task/{job.pk}').status_code, 403)
        self.assertEqual(self.client.patch(f'/api/task/{job.pk}', {'action': 'cancel'}, content_type='application/json').status_code, 403)

    def test_csrf_required_for_guest_and_authenticated_writes(self):
        client = Client(enforce_csrf_checks=True)
        self.assertEqual(client.post('/api/auth/login', {'username': 'owner', 'password': 'strong-test-password'}).status_code, 403)
        client.force_login(self.admin)
        self.assertEqual(client.put('/api/admin/settings', {'parallel_jobs': 99}, content_type='application/json').status_code, 403)
        config = client.get('/api/config').json()
        response = client.put('/api/admin/settings', {'parallel_jobs': 3}, content_type='application/json', HTTP_X_CSRFTOKEN=config['csrf_token'])
        self.assertEqual(response.status_code, 200)

    def test_logout_revokes_access_refresh_and_file_link(self):
        login = self.client.post('/api/auth/login', {'username': 'owner', 'password': 'strong-test-password'}, content_type='application/json').json()
        from rest_framework_simplejwt.tokens import AccessToken
        self.assertNotIn(self.client.session.session_key, str(AccessToken(login['access_token']).payload))
        job = self.job(status='completed')
        self.media(job)
        url = self.client.get(f'/api/task/{job.pk}').json()['file_url']
        self.client.post('/api/auth/logout')
        bearer = Client()
        self.assertIn(bearer.get('/api/auth/me', HTTP_AUTHORIZATION='Bearer '+login['access_token']).status_code, [401, 403])
        self.assertIn(bearer.post('/api/auth/refresh', {'refresh_token': login['refresh_token']}, content_type='application/json').status_code, [401, 403])
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_bearer_only_logout_revokes_its_bound_session(self):
        tokens = self.client.post('/api/auth/login', {'username': 'owner', 'password': 'strong-test-password'}, content_type='application/json').json()
        bearer = Client()
        auth = {'HTTP_AUTHORIZATION': 'Bearer '+tokens['access_token']}
        self.assertEqual(bearer.post('/api/auth/logout', **auth).status_code, 200)
        self.assertIn(bearer.get('/api/auth/me', **auth).status_code, [401, 403])
        self.assertEqual(self.client.get('/api/auth/me').status_code, 401)

    def test_admin_revocation_invalidates_cached_session(self):
        key = self.client.session.session_key
        self.assertEqual(self.client.get('/api/auth/me').status_code, 200)
        admin = Client()
        admin.force_login(self.admin)
        self.assertEqual(admin.delete(f'/api/admin/sessions/{key}').status_code, 200)
        self.assertEqual(self.client.get('/api/auth/me').status_code, 401)

    def test_stale_cache_cannot_resurrect_deleted_database_session(self):
        self.assertEqual(self.client.get('/api/auth/me').status_code, 200)
        Session.objects.filter(session_key=self.client.session.session_key).delete()
        self.assertEqual(self.client.get('/api/auth/me').status_code, 401)

    def test_paused_queue_does_not_execute(self):
        job = self.job()
        self.cfg.queue_paused = True
        self.cfg.save()
        with patch('dynatube_app.tasks.run_media') as run:
            execute_download_task.run(str(job.pk))
        run.assert_not_called()
        job.refresh_from_db()
        self.assertEqual(job.status, 'pending')

    def test_paused_job_is_not_consumed(self):
        job = self.job(status='paused')
        self.assertIsNone(claim_job(job.pk))

    def test_global_concurrency_applies_across_claims(self):
        self.cfg.parallel_jobs = 1
        self.cfg.save()
        first, second = self.job(), self.job()
        self.assertEqual(claim_job().pk, first.pk)
        self.assertIsNone(claim_job(second.pk))

    def test_priority_is_resolved_when_worker_claims(self):
        first, second = self.job(), self.job(priority_at=timezone.now())
        self.assertEqual(claim_job().pk, second.pk)
        self.assertIsNone(claim_job(second.pk))

    def test_same_job_cannot_be_claimed_twice(self):
        job = self.job()
        self.assertIsNotNone(claim_job(job.pk))
        self.assertIsNone(claim_job(job.pk))

    def test_resume_schedules_after_commit(self):
        job = self.job(status='paused')
        with patch('dynatube_app.services.jobs.notify_queue') as notify:
            with self.captureOnCommitCallbacks(execute=True):
                control_job(job.pk, 'resume')
        notify.assert_called_once()
        job.refresh_from_db()
        self.assertEqual(job.status, 'pending')

    def test_retry_cannot_bypass_owner_limit(self):
        self.cfg.max_active_per_user = 1
        self.cfg.save()
        self.job()
        failed = self.job(status='error')
        with self.assertRaises(AdmissionError):
            control_job(failed.pk, 'retry')
        response = self.client.patch(f'/api/task/{failed.pk}', {'action': 'retry'}, content_type='application/json')
        self.assertEqual(response.status_code, 429)

    def test_global_admission_applies_to_all_users(self):
        with override_settings(MAX_QUEUED_JOBS=1):
            enqueue_job(user=self.user, url='https://youtu.be/jNQXAC9IVRw', titulo='first')
            with self.assertRaises(AdmissionError):
                enqueue_job(user=self.other, url='https://youtu.be/jNQXAC9IVRw', titulo='second')

    def test_budget_reservations_prevent_overcommit(self):
        self.cfg.max_total_storage_mb = 1
        self.cfg.max_user_quota_mb = 1
        self.cfg.save()
        first, second = self.job(), self.job()
        claimed = claim_job(first.pk)
        self.assertEqual(claimed.reserved_bytes, 1048576)
        self.assertIsNone(claim_job(second.pk))

    def test_completed_usage_reduces_next_job_budget(self):
        self.cfg.max_total_storage_mb = 1
        self.cfg.max_user_quota_mb = 1
        self.cfg.save()
        self.job(status='completed', stored_bytes=768*1024)
        next_job = self.job()
        self.assertEqual(claim_job(next_job.pk).reserved_bytes, 256*1024)

    def test_partial_output_is_rejected(self):
        job = self.job()
        def partial(job, directory, budget):
            (directory/'media.mp4.part').write_bytes(b'partial')
        with patch('dynatube_app.tasks.run_media', side_effect=partial):
            execute_download_task.run(str(job.pk))
        job.refresh_from_db()
        self.assertEqual(job.status, 'error')
        self.assertEqual(job.reserved_bytes, 0)
        self.assertFalse(job.history_entries.exists())

    def test_budget_is_checked_again_before_publishing(self):
        job = self.job()
        def excessive(job, directory, budget):
            (directory/'media.mp4').write_bytes(b'x'*(budget+1))
        with override_settings(MAX_EXECUTION_BYTES=100), patch('dynatube_app.tasks.run_media', side_effect=excessive):
            execute_download_task.run(str(job.pk))
        job.refresh_from_db()
        self.assertEqual(job.status, 'error')

    def test_duplicate_execution_does_not_duplicate_history(self):
        job = self.job()
        def complete(job, directory, budget):
            execute_download_task.run(str(job.pk))
            (directory/'media.mp4').write_bytes(b'complete')
        with patch('dynatube_app.tasks.run_media', side_effect=complete) as run:
            execute_download_task.run(str(job.pk))
        self.assertEqual(run.call_count, 1)
        job.refresh_from_db()
        self.assertEqual(job.status, 'completed')
        self.assertEqual(job.history_entries.count(), 1)

    def test_lost_executor_is_fenced_and_not_republished(self):
        job = claim_job(self.job().pk)
        DownloadJob.objects.filter(pk=job.pk).update(heartbeat_at=timezone.now()-timezone.timedelta(minutes=5))
        cleanup_storage_task.run()
        job.refresh_from_db()
        self.assertEqual(job.status, 'error')
        self.assertIsNone(job.execution_token)
        self.assertGreater(job.reserved_bytes, 0)
        with self.assertRaises(AdmissionError):
            purge_job(job.pk)

    def test_old_execution_cannot_publish_after_lease_recovery(self):
        job = self.job()
        def old(job, directory, budget):
            DownloadJob.objects.filter(pk=job.pk).update(execution_token=uuid.uuid4(), status='pending')
            (directory/'media.mp4').write_bytes(b'stale')
        with patch('dynatube_app.tasks.run_media', side_effect=old):
            execute_download_task.run(str(job.pk))
        job.refresh_from_db()
        self.assertEqual(job.status, 'pending')
        self.assertFalse((settings.DOWNLOADS_DIR/str(job.pk)/'media.mp4').exists())

    def test_expired_media_cleans_files_and_accounting(self):
        job = self.job(status='completed', stored_bytes=100)
        folder = self.media(job)
        DownloadJob.objects.filter(pk=job.pk).update(updated_at=timezone.now()-timezone.timedelta(days=2))
        cleanup_storage_task.run()
        job.refresh_from_db()
        self.assertFalse(folder.exists())
        self.assertTrue(job.files_removed)
        self.assertEqual(job.stored_bytes, 0)

    def test_upload_is_queued_instead_of_converted_in_request(self):
        with patch('dynatube_app.tasks.run_media') as run:
            response = self.client.post('/api/convert', {'file': SimpleUploadedFile('audio.wav', b'input')})
        self.assertEqual(response.status_code, 202)
        run.assert_not_called()
        job = DownloadJob.objects.get(pk=response.json()['task_id'])
        self.assertEqual(job.source, 'upload')
        self.assertEqual(job.stored_bytes, 5)
        self.assertEqual((settings.DOWNLOADS_DIR/str(job.pk)/'input').read_bytes(), b'input')

    def test_upload_cannot_bypass_storage_quota(self):
        self.cfg.max_total_storage_mb = 1
        self.cfg.save()
        self.job(status='completed', stored_bytes=1048576)
        response = self.client.post('/api/convert', {'file': SimpleUploadedFile('audio.wav', b'input')})
        self.assertEqual(response.status_code, 429)

    def test_manual_cleanup_refuses_active_files(self):
        job = claim_job(self.job().pk)
        admin = Client()
        admin.force_login(self.admin)
        response = admin.delete(f'/api/admin/storage/{job.pk}')
        self.assertEqual(response.status_code, 429)

    def test_broker_failure_never_starts_local_worker(self):
        with override_settings(JOB_AUTOSTART=True, JOB_EXECUTOR='celery'), patch(
            'dynatube_app.tasks.dispatch_downloads_task.apply_async', side_effect=ConnectionError
        ), patch('dynatube_app.queue_worker.get_queue_worker') as local:
            notify_queue()
        local.assert_not_called()

    def test_stats_use_ledger_without_walking_filesystem(self):
        self.client.force_login(self.admin)
        self.job(status='completed', stored_bytes=1048576)
        with patch.object(Path, 'rglob', side_effect=AssertionError('filesystem walk')):
            response = self.client.get('/api/admin/stats')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['system']['downloads_mb'], 1)

    def test_users_are_paginated_and_searchable(self):
        self.client.force_login(self.admin)
        get_user_model().objects.bulk_create([get_user_model()(username=f'pagination{i}') for i in range(105)])
        self.assertEqual(len(self.client.get('/api/admin/users').json()), 100)
        self.assertEqual(len(self.client.get('/api/admin/users?offset=100').json()), 8)
        result = self.client.get('/api/admin/users?q=owner').json()
        self.assertEqual([u['username'] for u in result], ['owner'])

    def test_metadata_cache_clear_preserves_session_cache(self):
        from .session_backend import SessionStore
        from .services.media import metadata_cache
        store = SessionStore(session_key=self.client.session.session_key)
        self.assertTrue(cache.get(store.cache_key))
        metadata_cache.clear()
        self.assertTrue(cache.get(store.cache_key))
        self.assertEqual(self.client.get('/api/auth/me').status_code, 200)

    def test_metadata_cache_singleflight_deduplicates_concurrent_loads(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        import time
        from .services.media import DistributedMetadataCache
        custom_cache = DistributedMetadataCache()
        calls = 0
        barrier = Barrier(5)

        def expensive_load():
            nonlocal calls
            calls += 1
            time.sleep(0.1)
            return {'videos': ['ok']}

        def worker(_):
            barrier.wait(timeout=5)
            return custom_cache.get(('search', 'concurrent-query', 20), expensive_load, 60)

        with ThreadPoolExecutor(max_workers=5) as pool:
            results = list(pool.map(worker, range(5)))

        self.assertEqual(calls, 1)
        self.assertEqual(results, [{'videos': ['ok']}] * 5)

    def test_migration_accounts_existing_files_even_with_stale_removed_flag(self):
        import importlib
        from types import SimpleNamespace
        from django.apps import apps
        from django.db import connection
        job = self.job(status='completed', files_removed=True)
        folder = self.media(job)
        migration = importlib.import_module('dynatube_app.migrations.0004_job_execution_budget')
        migration.account_existing_files(apps, SimpleNamespace(connection=connection))
        job.refresh_from_db()
        self.assertFalse(job.files_removed)
        self.assertEqual(job.stored_bytes, (folder/'media.mp4').stat().st_size)

    def test_reconciliation_cannot_overwrite_a_new_completion(self):
        job = self.job()
        def changed(_):
            DownloadJob.objects.filter(pk=job.pk).update(status='completed', stored_bytes=100,
                execution_token=uuid.uuid4(), updated_at=timezone.now())
            return 0
        with patch('dynatube_app.tasks.directory_bytes', side_effect=changed):
            cleanup_storage_task.run()
        job.refresh_from_db()
        self.assertEqual(job.stored_bytes, 100)

    def test_pipeline_supervisor_stops_cancelled_execution(self):
        from .tasks import run_media
        job = claim_job(self.job().pk)
        directory = settings.DOWNLOADS_DIR/str(job.pk)/str(job.execution_token)
        directory.mkdir(parents=True)
        DownloadJob.objects.filter(pk=job.pk).update(status='cancelling')
        with patch('dynatube_app.tasks.subprocess.Popen') as spawn, patch('dynatube_app.tasks.kill_pipeline') as kill:
            spawn.return_value.poll.return_value = None
            with self.assertRaisesRegex(RuntimeError, 'detenida'):
                run_media(job, directory, job.reserved_bytes)
        kill.assert_called_once_with(spawn.return_value)

    def test_pipeline_supervisor_stops_disk_overrun(self):
        from .tasks import run_media
        job = claim_job(self.job().pk)
        directory = settings.DOWNLOADS_DIR/str(job.pk)/str(job.execution_token)
        directory.mkdir(parents=True)
        (directory/'media.mp4.part').write_bytes(b'x'*101)
        with patch('dynatube_app.tasks.subprocess.Popen') as spawn, patch('dynatube_app.tasks.kill_pipeline') as kill:
            spawn.return_value.poll.return_value = None
            with self.assertRaisesRegex(RuntimeError, 'presupuesto'):
                run_media(job, directory, 100)
        kill.assert_called_once_with(spawn.return_value)


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'], JOB_AUTOSTART=False)
class DistributedClaimTests(TransactionTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='dynatube-concurrency-')
        self.addCleanup(self.temp.cleanup)
        self.override = override_settings(DOWNLOADS_DIR=Path(self.temp.name), MAX_QUEUED_JOBS=2)
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.user = get_user_model().objects.create_user('concurrent')
        cfg = AppSettings.get_settings()
        cfg.parallel_jobs = 2
        cfg.save()

    def concurrent(self, function, count=6):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from django.db import connections
        barrier = Barrier(count)
        def wrapped(index):
            try:
                barrier.wait(timeout=10)
                return function(index)
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=count) as pool:
            return list(pool.map(wrapped, range(count)))

    @skipUnlessDBFeature('has_select_for_update')
    def test_concurrent_claims_respect_global_limit_and_are_unique(self):
        DownloadJob.objects.bulk_create([DownloadJob(user=self.user, titulo=str(i), url='https://youtu.be/jNQXAC9IVRw') for i in range(8)])
        claimed = self.concurrent(lambda _: claim_job())
        ids = [j.pk for j in claimed if j]
        self.assertEqual(len(ids), 2)
        self.assertEqual(len(set(ids)), 2)
        self.assertEqual(DownloadJob.objects.filter(status='downloading').count(), 2)

    @skipUnlessDBFeature('has_select_for_update')
    def test_concurrent_admission_respects_global_limit(self):
        def admit(index):
            try:
                return enqueue_job(user=self.user, titulo=str(index), url='https://youtu.be/jNQXAC9IVRw').pk
            except AdmissionError:
                return None
        result = self.concurrent(admit)
        self.assertEqual(len([value for value in result if value]), 2)
        self.assertEqual(DownloadJob.objects.count(), 2)

    @skipUnlessDBFeature('has_select_for_update')
    def test_concurrent_claims_cannot_overreserve_storage(self):
        cfg = AppSettings.get_settings()
        cfg.max_total_storage_mb = 1
        cfg.save()
        DownloadJob.objects.bulk_create([DownloadJob(user=self.user, titulo=str(i), url='https://youtu.be/jNQXAC9IVRw') for i in range(6)])
        self.concurrent(lambda _: claim_job())
        from django.db.models import Sum
        total = DownloadJob.objects.aggregate(n=Sum('reserved_bytes'))['n']
        self.assertLessEqual(total, 1048576)
        self.assertEqual(DownloadJob.objects.filter(status='downloading').count(), 1)
