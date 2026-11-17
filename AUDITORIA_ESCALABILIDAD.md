# Auditoría de DynaTube Django

Este informe recoge el estado previo a las correcciones. La implementación y las instrucciones
de actualización están en [CAMBIOS_AUDITORIA.md](CAMBIOS_AUDITORIA.md).

Fecha: 17 de noviembre de 2026. Alcance: código actual completo, con énfasis en concurrencia, crecimiento sostenido, aislamiento, almacenamiento y recuperación. No se modificó el código de la aplicación ni su base de datos existente.

## Dictamen

La separación Django/PostgreSQL/Celery/Nginx es una buena base, pero el sistema actual tiene fallos que impiden considerarlo preparado para crecer. Añadir réplicas de Celery aumenta la ejecución de descargas sin respetar el límite global configurado; también amplifica problemas de disco y de ejecución duplicada. Antes de medir capacidad o ampliar infraestructura, deben corregirse los límites de acceso, la ejecución de trabajos y el ciclo de vida de archivos.

Se documentan **16 hallazgos**. Doce comprobaciones adicionales reprodujeron comportamientos defectuosos con base de datos en memoria y archivos sintéticos. Los restantes hallazgos se sustentan en configuración y recorridos del código; no se presentan como resultados de una prueba de carga.

## Hallazgos por prioridad

### 1. Crítico: un visitante anónimo puede obtener archivos privados

**Ubicación:** `dynatube_app/views.py:562-578`, `views.py:89-93`, `views.py:526-535`.

Sin sesión de usuario ni identidad de invitado, `/api/tasks/stream` devuelve las últimas 20 tareas de cualquier propietario. Incluye tareas completadas y les genera enlaces firmados. La descarga comprueba la firma y el ID, pero no utiliza la identidad contenida en el ticket para autorizar al solicitante.

**Reproducción confirmada:** crear una tarea privada completada; abrir el stream con un cliente nuevo; extraer su `file_url`; descargar con otro cliente anónimo. Resultado: HTTP 200 y contenido privado. También se exponen títulos, URL e identidades de tareas.

**Corrección:** eliminar el acceso global anónimo al stream y aplicar el mismo filtro de propietario que al listado. Separar cualquier monitor administrativo con permisos explícitos. Definir si el enlace será una capacidad transferible o requerirá sesión; si requiere sesión, verificar propietario y vigencia de la sesión al entregar el archivo.

### 2. Crítico si se despliega con valores predeterminados: secretos y administrador conocidos

**Ubicación:** `docker-entrypoint.sh:16-18`, `docker-compose.yml:40,69`, `dynatube_django/settings.py:15`.

El arranque crea un superusuario con contraseña predeterminada y Compose admite una clave de firma fija. Además, Compose no transmite `DYNATUBE_ADMIN_PASSWORD` al contenedor: definirla solamente en el entorno del host o en `.env` no reemplaza la contraseña del script.

**Impacto:** un despliegue nuevo que siga el README puede quedar administrable con credenciales conocidas; una clave de firma conocida compromete la confianza en JWT y tickets. No se comprobó si existe un despliegue real que use estos valores.

**Corrección:** exigir secretos al arrancar y rechazar los predeterminados; propagar explícitamente la contraseña inicial o crear el administrador mediante un paso controlado. Rotar las credenciales si esos valores llegaron a producción.

### 3. Alto: tres streams pueden ocupar todos los procesos web

**Ubicación:** `Dockerfile:32`, `dynatube_app/views.py:562-578`.

Gunicorn arranca con tres workers y sin seleccionar un worker asíncrono. Cada stream mantiene el proceso ocupado durante unos 60 segundos con un generador síncrono y `time.sleep(1)`. Tres conexiones persistentes pueden ocupar los tres procesos y hacer esperar al resto de solicitudes. Nginx con buffering desactivado no libera el proceso Python.

**Evidencia:** recorrido de configuración y código; no se ejecutó Gunicorn/Nginx bajo carga. La interfaz actual usa polling, por lo que este riesgo no implica que cada usuario abra un stream hoy; la ruta sigue siendo accesible.

**Corrección:** deshabilitar SSE mientras no se use, o implementarlo sobre una infraestructura que soporte conexiones persistentes sin bloquear los procesos de API. Añadir límites de conexión y comprobar latencia con varios streams abiertos.

### 4. Alto: Celery ignora pausa global, paralelismo y prioridades de la aplicación

**Ubicación:** `dynatube_app/tasks.py:19-35`, `views.py:418-424`, `queue_worker.py:69-114`, `docker-compose.yml:59`.

El worker local consulta `queue_paused`, `parallel_jobs` y `priority_at`. La ruta Celery ejecuta directamente lo que recibe sin esos controles. El número efectivo de descargas en Compose es dos por réplica; tres réplicas pueden ejecutar seis, aunque el panel indique dos. Cambiar la prioridad de una fila no reordena los mensajes ya publicados.

**Reproducción confirmada:** con pausa global activa, paralelismo cero y una tarea en estado `paused`, invocar la tarea Celery hizo la transferencia y terminó en `completed`.

**Corrección:** utilizar un único mecanismo de admisión y reclamación, con límite global distribuido y comprobación atómica del estado antes de ejecutar. Definir cómo se trasladan las prioridades al planificador real.

### 5. Alto: reanudar puede dejar la descarga detenida indefinidamente

**Ubicación:** `dynatube_app/views.py:508-523`, `views.py:1340`.

Reanudar cambia `paused` a `pending`, pero no publica otra tarea ni despierta un planificador. Si el mensaje original ya fue consumido y no está funcionando el worker local, nadie ejecutará esa fila.

**Reproducción confirmada:** PATCH de reanudación respondió 200 y dejó el estado `pending`, sin invocar ni el envío Celery ni el arranque del worker local.

**Corrección:** hacer que la transición publique mediante un mecanismo fiable, o mantener un despachador que recoja todas las tareas pendientes. Aplicar lo mismo al control administrativo.

### 6. Alto: ejecución duplicada y ausencia de recuperación tras perder un worker

**Ubicación:** `dynatube_app/tasks.py:19-35,115-142`, `views.py:418-424`, `views.py:663-671`, `queue_worker.py:69-114`, `dynatube_django/settings.py:133-141`.

Celery no reclama la fila mediante una transición atómica: admite tareas que ya están `downloading`. El worker local también puede reclamar filas `pending` cuyos mensajes ya esperan en Celery. El reintento desde historial arranca ese worker local incluso en el despliegue con Celery. Ambos pueden escribir y borrar el mismo directorio.

**Reproducción confirmada:** simular una segunda entrega antes de finalizar la primera produjo dos transferencias y dos entradas de historial para una sola tarea.

La configuración efectiva usa `task_acks_late=False`, no fija un tiempo máximo y no tiene recuperación de trabajos en ejecución. Un proceso perdido después de consumir su mensaje puede dejar la fila atascada. La limpieza mantuvo una tarea de tres días en `downloading`. El decorador `max_retries=2` no activa reintentos por sí solo: las excepciones se capturan y no se llama a `self.retry`.

**Corrección:** reclamación atómica, identificador de ejecución, operaciones idempotentes, heartbeat y recuperación de trabajos abandonados. Unificar los workers. Resolver el intervalo entre crear la fila y publicar el mensaje, por ejemplo con un outbox y un despachador. Evaluar acknowledgements y redelivery solamente después de garantizar idempotencia.

### 7. Alto: la limpieza periódica no está programada en Compose

**Ubicación:** `dynatube_app/tasks.py:145-171`, `dynatube_django/celery.py`, `docker-compose.yml`.

Existe `cleanup_storage_task`, pero no hay programación de Celery Beat ni un servicio que la ejecute periódicamente. `beat_schedule` fue `{}` en la configuración efectiva. La limpieza automática del worker local no se activa en el recorrido normal de Celery.

**Impacto:** los plazos de 10 minutos para invitados y de retención para cuentas no se cumplen automáticamente en el despliegue descrito. Los archivos crecen hasta requerir intervención o agotar el almacenamiento.

**Corrección:** desplegar un programador único con tareas periódicas verificables; monitorizar última ejecución, espacio recuperado y errores. Incluir expiración de pausados, huérfanos y temporales, sin borrar archivos de trabajos vivos.

### 8. Alto: el conversor bloquea la API y conserva los archivos exitosos

**Ubicación:** `dynatube_app/views.py:589-603`, `services/converter.py:24-59`, `Dockerfile:32`, `nginx/nginx.conf:12`.

Una petición pública ejecuta FFmpeg dentro del proceso web. La conversión admite hasta 180 segundos, frente al timeout de 120 segundos de Gunicorn. Varias conversiones ocupan los procesos que atienden autenticación y API. El límite de carga de Nginx limita una petición, no la concurrencia ni el espacio acumulado.

Tras una conversión exitosa se conservan tanto `input` como `output.mp3`; la limpieza periódica de Celery solamente recorre descargas.

**Reproducción confirmada:** con FFmpeg simulado, ambos archivos permanecieron después de ejecutar la limpieza. La saturación y el corte por timeout se deducen de la configuración, sin benchmark real.

**Corrección:** convertir en una cola con concurrencia propia, límites de admisión y tamaño; entregar el resultado fuera del proceso de conversión y limpiar tras su consumo o vencimiento, incluyendo ejecuciones interrumpidas.

### 9. Alto: las cuotas de disco se superan incluso sin concurrencia

**Ubicación:** `dynatube_app/tasks.py:35-40,65-78`, `services/storage.py:61-83`, `services/transfer.py:32-40`.

La cuota total y la cuota de usuario se comprueban antes de iniciar la descarga. Durante la transferencia solamente se aplica un límite de bytes individual; no se reserva espacio ni se vuelve a verificar el presupuesto acumulado. El hook individual tampoco cuenta conjuntamente todas las pistas y archivos temporales de postprocesamiento.

**Reproducción confirmada:** con cuota de usuario y global de 1 MiB, dos trabajos de 0,75 MiB terminaron correctamente, acumulando 1,5 MiB para el usuario. Al admitir el segundo, el consumo todavía estaba por debajo del límite.

**Corrección:** reservar presupuesto con coordinación transaccional, controlar bytes reales de todos los archivos del trabajo durante descarga y conversión, y liberar reservas al finalizar o fallar. Mantener un margen físico independiente de las excepciones para administradores.

### 10. Alto: los reintentos evitan los límites de admisión

**Ubicación:** `dynatube_app/views.py:390-409,489-506,651-671`.

La creación inicial comprueba límites, pero el reintento de tarea y el de historial crean trabajos directamente. Además, los conteos y la creación inicial no son una operación atómica, por lo que solicitudes concurrentes pueden observar el mismo espacio disponible.

**Reproducción confirmada:** con máximo de una tarea activa y una pendiente existente, reintentar otra tarea respondió 202 y dejó dos pendientes. La carrera del conteo se identificó por código; no se ensayó bajo PostgreSQL.

**Corrección:** centralizar la admisión para todos los puntos de entrada y aplicar límites mediante un mecanismo atómico compartido, incluyendo límites globales y de invitados.

### 11. Alto: las sesiones revocadas siguen disponibles en la caché

**Ubicación:** `dynatube_django/settings.py:107`, `dynatube_app/views.py:1199-1232`.

El backend `cached_db` lee sesiones de la caché. Las rutas de revocación borran directamente filas de `Session`, sin eliminar la entrada cacheada. Con Redis compartido, el problema se propaga entre las réplicas.

**Reproducción confirmada:** iniciar sesión, borrar su fila como hace la ruta administrativa y consultar `/api/auth/me` con la cookie original: HTTP 200. La reproducción utilizó caché local, con el mismo backend de sesión; no requirió Redis real.

**Corrección:** invalidar cada sesión a través de su `SessionStore` para borrar base y caché; comprobar revocación entre procesos y no limitar la validación a que la fila desaparezca.

### 12. Alto: se desactiva la comprobación CSRF para sesiones

**Ubicación:** `dynatube_app/authentication.py:31-38`.

`enforce_csrf()` retorna sin comprobar el token. Las operaciones administrativas y de cuenta aceptan autenticación por cookie sin esta defensa.

**Reproducción confirmada:** un cliente de pruebas con comprobación CSRF activada y sesión de administrador modificó ajustes sin token y con `Origin` ajeno; respondió 200. Esto comprueba la omisión del servidor, no un ataque completo desde un navegador: SameSite y las reglas de CORS/preflight restringen algunos escenarios. Un origen no confiable dentro del mismo sitio sigue siendo especialmente relevante.

**Corrección:** restaurar la validación CSRF del backend de sesión y enviar el token desde la SPA. Comprobar formularios y operaciones administrativas desde orígenes permitidos y no permitidos.

### 13. Medio: cerrar sesión no revoca los JWT

**Ubicación:** `dynatube_app/views.py:289-309`, `dynatube_django/settings.py:124-130`.

Logout elimina la sesión Django, pero los JWT siguen aceptándose. Tampoco existe un mecanismo de revocación de tokens por sesión. Un refresh token puede continuar emitiendo access tokens conforme a su vigencia, aunque la sesión de navegador se haya cerrado.

**Reproducción confirmada:** después de logout, `/api/auth/me` aceptó el access token anterior y respondió 200.

**Corrección:** definir explícitamente el contrato de revocación; utilizar sesiones para la SPA o vincular tokens a un registro revocable. Si se conservan JWT, incorporar revocación de refresh y access tokens según la garantía requerida. Una blacklist de refresh por sí sola no invalida los access ya emitidos.

### 14. Medio: las claves de caché varían entre procesos

**Ubicación:** `dynatube_app/services/media.py:42-43`.

La caché distribuida utiliza `hash(key)`, que contiene cadenas y no produce una clave estable entre procesos Python con semillas distintas. Dos arranques independientes produjeron valores diferentes para la misma URL. Por ello, réplicas o reinicios pueden repetir búsquedas y extracción de metadatos en vez de compartir resultados.

**Corrección:** serializar la clave de forma canónica y aplicar un digest estable. Añadir coordinación de cargas concurrentes para evitar que muchas solicitudes ejecuten a la vez el mismo fallo de caché. No se cuantificó la tasa de aciertos real; procesos heredados por fork pueden compartir semilla.

### 15. Medio: el coste de administrar y comprobar almacenamiento crece con todo el historial

**Ubicación:** `dynatube_app/views.py:713-748,837`, `tasks.py:39`, `services/storage.py:10-22,73-82`, `services/transfer.py:34-46`, `frontend/js/script.js:325-329,650-679`.

Las estadísticas recorren descargas y temporales, cargan todos los trabajos en un diccionario y vuelven a recorrer algunas carpetas. El panel puede repetirlo cada tres segundos. El listado administrativo de usuarios no pagina. Cada nueva descarga materializa todos los IDs históricos de su propietario y escanea el árbol global para cuotas; eliminar archivos no elimina esas filas.

El frontend consulta cada tarea cada dos segundos: 100 tareas rastreadas equivalen aproximadamente a 50 solicitudes de estado por segundo, antes de otras llamadas y posibles pestañas duplicadas. Es una estimación por configuración, no capacidad medida. El chequeo de cancelación también consulta la base antes de aplicar el throttle del progreso en cada hook.

**Impacto:** el trabajo por petición aumenta con meses de uso aunque la concurrencia no cambie. Añadir workers puede aumentar las consultas y la contención de disco.

**Corrección:** mantener contadores de bytes y métricas agregadas, reconciliarlos periódicamente, paginar listados, definir archivo/retención de filas y consultar el estado en lotes con backoff. Limitar también la frecuencia de consultas de cancelación.

### 16. Medio: un archivo parcial puede publicarse como completado

**Ubicación:** `dynatube_app/tasks.py:91-104`, `dynatube_app/queue_worker.py:185-197`.

Si falta `media.mp4` o `media.mp3`, se toma el primer `media.*` y se renombra sin distinguir un parcial, una miniatura o un contenedor distinto. Tampoco se comprueba el resultado de `transfer()` antes de esta recuperación.

**Reproducción confirmada:** una transferencia simulada que dejó únicamente `media.mp4.part` terminó con tarea `completed` y el parcial renombrado a `media.mp4`. Esta prueba confirma el fallo de la validación final; no demuestra que una descarga concreta de YouTube produzca esa combinación.

**Corrección:** utilizar la ruta final reportada por el pipeline, comprobar resultado y extensión, rechazar temporales y validar el contenedor antes de publicar el archivo.

## Orden de trabajo recomendado

1. Cerrar la filtración anónima y eliminar secretos y credenciales predeterminados. Corregir CSRF y revocación de sesiones.
2. Unificar admisión, planificación y ejecución; añadir reclamación atómica, idempotencia, reanudación fiable y recuperación de ejecuciones abandonadas.
3. Hacer efectivas las cuotas y la limpieza programada; desacoplar el conversor de los procesos web y limpiar sus archivos.
4. Corregir caché, consultas repetidas y operaciones que recorren todo el historial. Después realizar pruebas de carga con el volumen de datos esperado.

Para escalar a varias máquinas también debe resolverse el almacenamiento: los volúmenes nombrados de Compose comparten archivos entre contenedores de un host, pero no constituyen almacenamiento compartido entre hosts. La entrega por Nginx presupone que ve el mismo archivo que generó el worker. La estrategia de almacenamiento y entrega debe decidirse antes de repartir workers entre nodos.

## Validación realizada y límites

- Suite existente: **4/4 pruebas aprobadas**; base de pruebas en memoria.
- Reproducciones adicionales: **12/12 comportamientos defectuosos confirmados**, más comprobación de claves hash entre procesos y de configuración efectiva Celery.
- Script reproducible: `temp/audit_reproduce.py`; dependencias aisladas en `temp/audit-deps`. No incorpora tokens ni contraseñas reales.
- Entorno de prueba: Python 3.13, Django 6.1.3, Celery 5.7.0, DRF 3.18.3 y yt-dlp 2026.10.26. Se instalaron dependencias temporales porque el entorno virtual existente no contenía Django. Son versiones admitidas por los rangos del proyecto; no se presume que sean las de un despliegue existente.
- No se accedió a datos de producción ni se descargaron videos reales. FFmpeg/transferencias se simularon para aislar los fallos. La prueba de parciales y la de concurrencia duplicada son reproducciones controladas, no mediciones de frecuencia en producción.
- No se levantó el stack Docker, PostgreSQL ni Redis. El acceso inicial al daemon Docker fue denegado por el entorno. No se ejecutó una prueba de capacidad ni de recuperación real de contenedores; no puede asignarse un número fiable de usuarios soportados.
- Pendientes de medir tras las correcciones: p95/p99 de API con SSE y conversiones simultáneas; reserva concurrente de cuotas y reclamación bajo PostgreSQL; redelivery tras detener workers; persistencia del broker; tareas pendientes tras fallos al publicar; retención y revocación con Redis; consumo de CPU/RAM/disco con archivos grandes y almacenamiento en varios nodos.

Los tests actuales comprueban contratos básicos de API, pero omiten el despacho al detectar `test` en `sys.argv`. Por ello, que aprueben no valida el recorrido real de Celery, la reanudación ni la recuperación distribuida.
