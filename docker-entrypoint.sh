#!/bin/sh
set -e

echo "==> Aplicando migraciones de base de datos..."
python manage.py migrate --noinput

echo "==> Recopilando archivos estáticos para Nginx..."
python manage.py collectstatic --noinput

echo "==> Verificando usuario administrador y configuración inicial..."
python manage.py shell -c "
from django.contrib.auth import get_user_model
from dynatube_app.models import AppSettings
import os
User = get_user_model()
admin_pass = os.getenv('DYNATUBE_ADMIN_PASSWORD', 'admin1234')
if not User.objects.filter(username='admin').exists():
    User.objects.create_superuser('admin', 'admin@dynatube.local', admin_pass)
    print('Usuario admin creado.')
AppSettings.get_settings()
print('Configuración inicial lista.')
"

echo "==> Iniciando DynaTube Web Server..."
exec "$@"
