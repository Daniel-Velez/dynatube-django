# DynaTube Django

Versión re-arquitecturada de DynaTube sobre el framework **Django 6 + Django REST Framework**, diseñada para reemplazar la versión basada en Flask con un ORM robusto, migraciones automáticas, panel administrativo integrado, autenticación nativa y cola asíncrona desacoplada.

---

## 🚀 Comparativa: Flask (`DynaTube-web`) vs Django (`dynatube_django`)

| Característica | Versión Flask (`DynaTube-web`) | Versión Django (`dynatube_django`) |
| :--- | :--- | :--- |
| **Base de Datos y ORM** | Consultas SQL directas con `psycopg2`. Sin ORM. | **Django ORM** con soporte para SQLite (desarrollo rápido) y PostgreSQL (producción). |
| **Migraciones** | Manuales en código (`queue.migrate()`), propensas a errores. | **Migraciones automáticas de Django** (`makemigrations` / `migrate`). |
| **Panel de Administración** | Creado a mano (~300 líneas de endpoints y vistas JS). | **Django Admin** nativo (`/django-admin/`) + API REST compatible (`/api/admin/`). |
| **Autenticación y Seguridad** | JWT personalizado con tabla de sesiones manual en PostgreSQL. | **Django Auth + SimpleJWT**, protección CSRF, sanitización y permisos granulares. |
| **Gestión de Archivos y Binarios** | Dependiente de que `ffmpeg` esté en el PATH global del sistema. | Incluye `bin/` local con auto-inyección en el `PATH` de ejecución. |
| **Cola de Descargas** | Hilo demonio acoplado a Gunicorn (frágil ante múltiples workers). | **QueueWorker desacoplable** con `python manage.py run_worker` o hilo integrado. |
| **Pruebas Automatizadas** | Sin suite de pruebas nativa automatizada. | Suite de tests Django nativa (`python manage.py test`) con 100% de éxito. |

---

## 🛠️ Instalación y Ejecución Local

### 1. Requisitos
- Python 3.12+ (o 3.13)
- Node.js (opcional, para JavaScript de yt-dlp)
- FFmpeg (ya incluido en la carpeta `bin/` para Windows, o instalado en el sistema)

### 2. Configuración
1. Clona o ubícate en el directorio del proyecto:
   ```powershell
   cd dynatube_django
   ```

2. Configura las dependencias:
   ```powershell
   python -m pip install -r requirements.txt
   ```

3. Aplica las migraciones:
   ```powershell
   python manage.py migrate
   ```

4. Crea o usa el superusuario administrador (se inicializa por defecto con `admin` / `admin1234`):
   ```powershell
   python manage.py createsuperuser
   ```

### 3. Iniciar la Aplicación
Inicia el servidor web Django:
```powershell
python manage.py runserver 127.0.0.1:8000
```

Abre tu navegador en [http://localhost:8000](http://localhost:8000).

*(Opcional)* Si deseas ejecutar el worker de descargas en un proceso independiente:
```powershell
python manage.py run_worker
```

---

## 🐳 Ejecución con Docker Compose

```powershell
docker compose up -d --build
```
La aplicación se levantará en el puerto 8000 con base de datos PostgreSQL 15 y dependencias completas.

---

## 🧪 Pruebas Unitarias

Ejecuta el conjunto de pruebas con:
```powershell
python manage.py test
```
