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
```powershell
docker compose up -d --build
```

Esto levantará automáticamente 5 contenedores:
1. `db`: Base de datos PostgreSQL 15.
2. `redis`: Broker de mensajes en memoria y caché distribuida.
3. `web`: Servidor web Django ejecutándose en Gunicorn.
4. `celery_worker`: Worker dedicado para yt-dlp y FFmpeg.
5. `nginx`: Reverse Proxy optimizado con compresión Gzip y entrega directa de archivos.

### 2. Escalar Workers bajo demanda
Si tienes muchos usuarios descargando al mismo tiempo y necesitas más potencia de CPU:
```powershell
docker compose up -d --scale celery_worker=3
```
¡Ahora tendrás 3 procesos de descarga simultáneos en paralelo sin saturar el servidor web!

---

## 💻 Desarrollo Local (Sin Docker)

Para desarrollar o probar cambios rápidos sin consumir recursos de Docker:

```powershell
# 1. Aplicar migraciones
python manage.py migrate

# 2. Iniciar el servidor de desarrollo
python manage.py runserver 127.0.0.1:8000
```

---

## 🧪 Pruebas Automatizadas

```powershell
python manage.py test
```
