from django.test import TestCase, Client
from django.contrib.auth import get_user_model
from django.urls import reverse
from dynatube_app.models import AppSettings, DownloadJob, DownloadHistory, AdminEvent
from dynatube_app.services.media import youtube_url
import uuid

User = get_user_model()


class DynaTubeTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.admin_user = User.objects.create_superuser('admin', 'admin@dynatube.local', 'admin1234')
        self.normal_user = User.objects.create_user('john_doe', 'john@example.com', 'password123', first_name='John Doe')
        self.settings = AppSettings.get_settings()

    def test_youtube_url_parser(self):
        self.assertEqual(
            youtube_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ"),
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        )
        self.assertEqual(
            youtube_url("https://youtu.be/dQw4w9WgXcQ"),
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        )
        self.assertEqual(
            youtube_url("https://www.youtube.com/shorts/dQw4w9WgXcQ"),
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        )
        # Invalid URLs
        self.assertIsNone(youtube_url("https://vimeo.com/123456"))
        self.assertIsNone(youtube_url("invalid text"))

    def test_auth_flow(self):
        # Register
        res = self.client.post('/api/auth/register', {
            'username': 'newuser',
            'email': 'newuser@example.com',
            'password': 'strongpassword123',
            'full_name': 'New User'
        }, content_type='application/json')
        self.assertEqual(res.status_code, 201)
        self.assertTrue(res.json()['success'])
        self.assertIn('access_token', res.json())

        # Login
        res_login = self.client.post('/api/auth/login', {
            'username': 'newuser',
            'password': 'strongpassword123'
        }, content_type='application/json')
        self.assertEqual(res_login.status_code, 200)
        access_token = res_login.json()['access_token']

        # Me endpoint with JWT
        res_me = self.client.get('/api/auth/me', HTTP_AUTHORIZATION=f'Bearer {access_token}')
        self.assertEqual(res_me.status_code, 200)
        self.assertEqual(res_me.json()['user']['username'], 'newuser')

    def test_queue_and_task_management(self):
        # Enqueue download
        res = self.client.post('/api/download', {
            'url': 'https://www.youtube.com/watch?v=jNQXAC9IVRw',
            'tipo': 'video',
            'titulo': 'First video'
        }, content_type='application/json')
        self.assertEqual(res.status_code, 202)
        task_id = res.json()['task_id']

        # Check list tasks
        res_tasks = self.client.get('/api/tasks')
        self.assertEqual(res_tasks.status_code, 200)
        self.assertTrue(any(t['id'] == task_id for t in res_tasks.json()))

        # Detail
        res_detail = self.client.get(f'/api/task/{task_id}')
        self.assertEqual(res_detail.status_code, 200)
        self.assertEqual(res_detail.json()['titulo'], 'First video')

        # Prioritize
        res_pri = self.client.patch(f'/api/task/{task_id}', {'action': 'prioritize'}, content_type='application/json')
        self.assertEqual(res_pri.status_code, 200)
        self.assertIsNotNone(res_pri.json()['priority_at'])

        # Pause
        res_pause = self.client.patch(f'/api/task/{task_id}', {'action': 'pause'}, content_type='application/json')
        self.assertEqual(res_pause.status_code, 200)
        self.assertEqual(res_pause.json()['status'], 'paused')

        # Resume
        res_resume = self.client.patch(f'/api/task/{task_id}', {'action': 'resume'}, content_type='application/json')
        self.assertEqual(res_resume.status_code, 200)
        self.assertEqual(res_resume.json()['status'], 'pending')

        # Cancel
        res_cancel = self.client.delete(f'/api/task/{task_id}')
        self.assertEqual(res_cancel.status_code, 200)
        self.assertEqual(res_cancel.json()['status'], 'cancelled')

    def test_admin_endpoints(self):
        # Login as admin to get token
        res_login = self.client.post('/api/auth/login', {
            'username': 'admin',
            'password': 'admin1234'
        }, content_type='application/json')
        admin_token = res_login.json()['access_token']
        headers = {'HTTP_AUTHORIZATION': f'Bearer {admin_token}'}

        # Stats
        res_stats = self.client.get('/api/admin/stats', **headers)
        self.assertEqual(res_stats.status_code, 200)
        self.assertIn('users', res_stats.json())
        self.assertIn('system', res_stats.json())

        # Settings GET and PUT
        res_set = self.client.get('/api/admin/settings', **headers)
        self.assertEqual(res_set.status_code, 200)
        self.assertEqual(res_set.json()['parallel_jobs'], 2)

        res_put_set = self.client.put('/api/admin/settings', {'parallel_jobs': 3}, content_type='application/json', **headers)
        self.assertEqual(res_put_set.status_code, 200)
        self.assertEqual(res_put_set.json()['parallel_jobs'], 3)
