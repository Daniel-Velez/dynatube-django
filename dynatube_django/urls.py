"""
URL configuration for dynatube_django project.
"""
from pathlib import Path
from django.contrib import admin
from django.urls import path, include, re_path
from django.http import FileResponse, HttpResponse
from django.conf import settings
from django.views.static import serve

FRONTEND_DIR = settings.BASE_DIR / 'frontend'

def index_view(request):
    return FileResponse(open(FRONTEND_DIR / 'index.html', 'rb'))

def manifest_view(request):
    return FileResponse(open(FRONTEND_DIR / 'manifest.json', 'rb'), content_type='application/json')

def sw_view(request):
    return FileResponse(open(FRONTEND_DIR / 'sw.js', 'rb'), content_type='application/javascript')

urlpatterns = [
    # Django Admin site
    path('django-admin/', admin.site.urls),

    # DynaTube REST API
    path('api/', include('dynatube_app.urls')),

    # Root and Frontend Static Assets
    path('', index_view, name='index'),
    path('manifest.json', manifest_view, name='manifest'),
    path('sw.js', sw_view, name='service_worker'),

    # Direct static file routes to match frontend URLs (/css/..., /js/...)
    re_path(r'^(?P<path>(css|js)/.*)$', serve, {'document_root': FRONTEND_DIR}),
]
