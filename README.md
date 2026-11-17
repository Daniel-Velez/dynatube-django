# DynaTube Django

Versión re-arquitecturada y escalable de DynaTube sobre **Django 6 + Django REST Framework + Celery + Redis + Nginx**, diseñada para soportar alta concurrencia de descargas, transcodificación en background desacoplada y entrega acelerada de archivos.

---

## 🚀 Arquitectura de Escalamiento

```
Navegador Cliente
       │
       ▼ (Puerto 80 / 8000)
┌────────────────────────────────────────────────────────┐
│  Nginx Reverse Proxy                                   │
│  - Servidor de estáticos (/static/) en caché          │
│  - Descargas directas de alta velocidad con X-Accel    │
│  - Streaming en tiempo real (SSE)                      │
└─────────────────────────┬──────────────────────────────┘
                          │ (Proxy HTTP)
                          ▼
┌────────────────────────────────────────────────────────┐
│  Django Web (Gunicorn WSGI)                           │
│  - API REST, Autenticación JWT y Admin Django          │
│  - Caché de búsquedas compartida en Redis              │
└────────────┬─────────────────────────────┬─────────────┘
             │                             │
             ▼                             ▼
┌─────────────────────────┐   ┌──────────────────────────┐
│  PostgreSQL 15          │   │  Redis 7                 │
│  Base de Datos          │   │  Message Broker & Cache  │
└─────────────────────────┘   └────────────┬─────────────┘
                                           │
                                           ▼ (Tareas Celery)
                              ┌──────────────────────────┐
                              │  Celery Workers          │
                              │  (Escalable horizontal)  │
                              │  - Descargas yt-dlp      │
                              │  - Conversión FFmpeg     │
                              │  - Limpieza periódica    │
                              └────────────┬─────────────┘
                                           │
                                           ▼
                              ┌──────────────────────────┐
                              │  Volumen Compartido      │
                              │  (shared_downloads)      │
                              └──────────────────────────┘
```

---

## 🐳 Despliegue de Alta Concurrencia con Docker

Toda la infraestructura distribuida está orquestada mediante Docker Compose:

### 1. Iniciar el cluster completo

Copia `.env.example` a `.env` y configura `SECRET_KEY` (aleatoria, al menos 50 caracteres)
y `DB_PASSWORD`. Para generar una clave: `python -c "import secrets; print(secrets.token_urlsafe(64))"`.
Configura los dominios en `ALLOWED_HOSTS`, los orígenes en `CSRF_TRUSTED_ORIGINS` y
`COOKIE_SECURE=true` cuando publiques por HTTPS. `.env` lo consume Docker Compose;
para ejecución sin Docker, exporta las variables en el entorno.

```powershell
docker compose up -d --build
```

Esto levantará automáticamente 7 contenedores:
1. `db`: Base de datos PostgreSQL 15.
2. `redis`: Broker de mensajes en memoria y caché distribuida.
3. `web`: Servidor web Django ejecutándose en Gunicorn.
4. `celery_worker`: Worker dedicado para yt-dlp y FFmpeg.
5. `nginx`: Reverse Proxy optimizado con compresión Gzip y entrega directa de archivos.
6. `celery_beat`: planifica el despacho y la limpieza periódica. Mantén una sola réplica.
7. `celery_scheduler`: consume la cola de mantenimiento para que las descargas largas no bloqueen la limpieza.

No se crea un administrador con contraseña predeterminada. Puedes definir una contraseña
inicial fuerte en `DYNATUBE_ADMIN_PASSWORD` o ejecutar `docker compose exec web python manage.py createsuperuser`.

### 2. Escalar Workers bajo demanda
Si tienes muchos usuarios descargando al mismo tiempo y necesitas más potencia de CPU:
```powershell
docker compose up -d --scale celery_worker=3
```
Cada réplica tiene dos procesos. El límite global sigue siendo `parallel_jobs`, configurable
desde administración; añadir réplicas no aumenta ese límite. Las prioridades se resuelven
al reclamar trabajos en la base de datos. Este Compose comparte archivos entre contenedores
de un solo host; para varias máquinas necesitas almacenamiento realmente compartido.

---

## 💻 Desarrollo Local (Sin Docker)

Para desarrollar o probar cambios rápidos sin consumir recursos de Docker:

```powershell
# 1. Instalar dependencias y aplicar migraciones
python -m pip install -r requirements.txt
python manage.py migrate

# 2. Iniciar el servidor de desarrollo
python manage.py runserver 127.0.0.1:8000
```

Sin `REDIS_URL`, se utiliza el ejecutor local con la misma admisión y ejecución que Celery.
Para procesar trabajos pendientes tras reiniciar sin recibir peticiones web, ejecuta además
`python manage.py run_worker`. SQLite es para desarrollo; usa PostgreSQL al desplegar varias réplicas.

La conversión devuelve `202` y un `task_id`; consulta `/api/task/{id}` hasta recibir el enlace.
La SPA ya realiza ese seguimiento. SSE está retirado (`410`); `/api/tasks` permite consultar
el estado en lotes. Todas las escrituras desde navegador requieren el token CSRF obtenido
en `/api/config`. Los enlaces de archivo y los JWT están vinculados a una sesión revocable.

Consulta [CAMBIOS_AUDITORIA.md](CAMBIOS_AUDITORIA.md) antes de actualizar un despliegue existente.

---

## 🧪 Pruebas Automatizadas

```powershell
python manage.py test
```

Pruebas de interfaz sin dependencias: `node tests/frontend_audit.cjs`.
Para comprobar las carreras en PostgreSQL y Redis desechables:

```powershell
docker compose -p dynatube-check -f tests/compose.yml run --build --rm tests
docker compose -p dynatube-check -f tests/compose.yml run --rm pipeline
docker compose -p dynatube-check -f tests/compose.yml down --volumes
```

El segundo comando prueba FFmpeg, la pausa global y la recuperación de pendientes con Celery Beat.
