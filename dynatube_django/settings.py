"""
Django settings for dynatube_django project.
"""

from pathlib import Path
import os
import sys
from datetime import timedelta

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

# Security & environment
DEBUG = os.getenv('DEBUG', 'True').lower() == 'true'
SECRET_KEY = os.getenv('SECRET_KEY', '')
if not SECRET_KEY:
    if not DEBUG:
        raise RuntimeError('SECRET_KEY es obligatoria en producción')
    SECRET_KEY = 'development-only-dynatube-key-not-for-production'
if not DEBUG and (len(SECRET_KEY) < 50 or SECRET_KEY.startswith(('django-insecure', 'dynatube-', 'development-', 'cambia-'))):
    raise RuntimeError('Configura una SECRET_KEY aleatoria de al menos 50 caracteres')

ALLOWED_HOSTS = os.getenv('ALLOWED_HOSTS', 'localhost,127.0.0.1,testserver' if DEBUG else '').split(',')
if not DEBUG and (not any(ALLOWED_HOSTS) or '*' in ALLOWED_HOSTS):
    raise RuntimeError('Configura ALLOWED_HOSTS con los dominios de producción')

CSRF_TRUSTED_ORIGINS = [
    origin.strip() for origin in os.getenv(
        'CSRF_TRUSTED_ORIGINS',
        'http://localhost,http://localhost:8000,http://127.0.0.1,http://127.0.0.1:8000,http://0.0.0.0:8000'
    ).split(',') if origin.strip()
]
USE_X_FORWARDED_HOST = False
USE_X_FORWARDED_PORT = False

# Application definition
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    # Third-party apps
    'rest_framework',
    'rest_framework_simplejwt',
    # Local apps
    'dynatube_app',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'dynatube_django.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'frontend'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'dynatube_django.wsgi.application'

# Database
# Default to SQLite for easy zero-setup local execution, with PostgreSQL ready when DB_HOST / POSTGRES_DB is configured
if os.getenv('DB_NAME') and os.getenv('DB_HOST'):
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': os.getenv('DB_NAME', 'postgres'),
            'USER': os.getenv('DB_USER', 'postgres'),
            'PASSWORD': os.getenv('DB_PASSWORD', ''),
            'HOST': os.getenv('DB_HOST', 'localhost'),
            'PORT': os.getenv('DB_PORT', '5432'),
            'CONN_MAX_AGE': 60,
            'OPTIONS': {'connect_timeout': 5},
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }

# Password validation & Native Django Authentication Backends
AUTHENTICATION_BACKENDS = [
    'dynatube_app.authentication.EmailOrUsernameModelBackend',
    'django.contrib.auth.backends.ModelBackend',
]

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# Native Django Session Engine (Hybrid Redis Cache + Database for horizontal scaling)
SESSION_ENGINE = 'dynatube_app.session_backend'
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
SESSION_COOKIE_AGE = 60 * 60 * 24 * 14  # 14 días por defecto
SESSION_COOKIE_SECURE = os.getenv('COOKIE_SECURE', 'false' if DEBUG else 'true').lower() == 'true'
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE

# REST Framework Configuration
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'dynatube_app.authentication.DjangoSessionAuthentication',
        'dynatube_app.authentication.SessionBoundJWTAuthentication',
    ),
    'DEFAULT_PERMISSION_CLASSES': (
        'rest_framework.permissions.AllowAny',
    ),
}

# Simple JWT Configuration
SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(minutes=int(os.getenv('JWT_ACCESS_MINUTES', 60))),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=int(os.getenv('JWT_REFRESH_DAYS', 30))),
    'ROTATE_REFRESH_TOKENS': True,
    'BLACKLIST_AFTER_ROTATION': False,
    'AUTH_HEADER_TYPES': ('Bearer',),
}

# Celery & Redis Configuration
REDIS_URL = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
CELERY_BROKER_URL = REDIS_URL
CELERY_RESULT_BACKEND = REDIS_URL
CELERY_ACCEPT_CONTENT = ['json']
CELERY_TASK_SERIALIZER = 'json'
CELERY_RESULT_SERIALIZER = 'json'
CELERY_TIMEZONE = 'UTC'
CELERY_TASK_ALWAYS_EAGER = os.getenv('CELERY_ALWAYS_EAGER', 'true' if 'test' in sys.argv else 'false').lower() == 'true'
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_IGNORE_RESULT = True
CELERY_TASK_ROUTES = {
    'dynatube_app.tasks.execute_download_task': {'queue': 'downloads'},
    'dynatube_app.tasks.dispatch_downloads_task': {'queue': 'maintenance'},
    'dynatube_app.tasks.cleanup_storage_task': {'queue': 'maintenance'},
}
CELERY_BROKER_CONNECTION_TIMEOUT = 2
CELERY_TASK_PUBLISH_RETRY = False
CELERY_BROKER_TRANSPORT_OPTIONS = {'visibility_timeout': 7200, 'socket_timeout': 2, 'socket_connect_timeout': 2}
CELERY_BEAT_SCHEDULE = {
    'dispatch-downloads': {'task': 'dynatube_app.tasks.dispatch_downloads_task', 'schedule': 5.0, 'options': {'expires': 10}},
    'cleanup-storage': {'task': 'dynatube_app.tasks.cleanup_storage_task', 'schedule': 60.0, 'options': {'expires': 60}},
}
JOB_EXECUTOR = os.getenv('JOB_EXECUTOR', 'celery' if os.getenv('REDIS_URL') else 'local')
JOB_AUTOSTART = 'test' not in sys.argv
LOCAL_WORKERS = 4
MAX_QUEUED_JOBS = 100
JOB_TIMEOUT_SECONDS = int(os.getenv('JOB_TIMEOUT_SECONDS', '3600'))
JOB_LEASE_SECONDS = 120
MAX_EXECUTION_BYTES = int(os.getenv('MAX_EXECUTION_BYTES', str(10 * 1024**3)))
MAX_UPLOAD_BYTES = 256 * 1024**2
DISK_SAFETY_BYTES = 500 * 1024**2
RECORD_RETENTION_DAYS = int(os.getenv('RECORD_RETENTION_DAYS', '365'))
FILE_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024**2

# Distributed Caching
if os.getenv('REDIS_URL') or os.getenv('USE_REDIS_CACHE', 'false').lower() == 'true':
    CACHES = {
        'default': {
            'BACKEND': 'django_redis.cache.RedisCache',
            'LOCATION': os.getenv('REDIS_CACHE_URL', 'redis://localhost:6379/1'),
            'OPTIONS': {
                'CLIENT_CLASS': 'django_redis.client.DefaultClient',
                'IGNORE_EXCEPTIONS': True,
                'SOCKET_CONNECT_TIMEOUT': 2,
                'SOCKET_TIMEOUT': 2,
            }
        }
    }
else:
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
            'LOCATION': 'dynatube-local-cache',
        }
    }

# Internationalization
LANGUAGE_CODE = 'es-es'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

# Static files (CSS, JavaScript, Images)
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_DIRS = [
    BASE_DIR / 'frontend',
]

# Media, Directories & External Binaries
BIN_DIR = BASE_DIR / 'bin'
if BIN_DIR.is_dir() and str(BIN_DIR) not in os.environ.get("PATH", ""):
    os.environ["PATH"] = f"{BIN_DIR}{os.pathsep}{os.environ.get('PATH', '')}"

DOWNLOADS_DIR = Path(os.getenv('DOWNLOADS_DIR', str(BASE_DIR / 'downloads')))
TEMP_DIR = Path(os.getenv('TEMP_DIR', str(BASE_DIR / 'temp')))
DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
TEMP_DIR.mkdir(parents=True, exist_ok=True)

# Nginx X-Accel-Redirect (Direct high-speed delivery)
USE_X_ACCEL_REDIRECT = os.getenv('USE_X_ACCEL_REDIRECT', 'false').lower() == 'true'

# Cookie options for yt-dlp
COOKIES_FILE = os.getenv('COOKIES_FILE', '')
YTDLP_BROWSER = os.getenv('YTDLP_BROWSER', '')

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
