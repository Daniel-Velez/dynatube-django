# Correcciones de auditoría

Se cerró el acceso anónimo a tareas privadas; los archivos exigen propietario y sesión original,
sin recuperar archivos parciales como alternativa. SSE responde `410`, evitando ocupar los workers WSGI.
Se restauró CSRF en escrituras, incluidos login e invitados, y la SPA envía el token.
JWT y refresh tokens ahora dependen de una sesión existente y revocable; las sesiones cacheadas
no pueden sobrevivir al borrado de su registro, incluso tras una caída de Redis.

El planificador reclama trabajos por prioridad desde PostgreSQL, con un bloqueo compartido para
admisión, paralelismo y reservas de disco. Todos los reintentos y reanudaciones usan ese recorrido.
Un fallo del broker conserva la fila pendiente para Beat, sin iniciar workers dentro de Gunicorn.
El ejecutor local usa exactamente el mismo pipeline.

Cada intento tiene un identificador y directorio propios. Solo el intento vigente puede publicar
el resultado. Un proceso aislado ejecuta yt-dlp/FFmpeg; supervisores controlan cancelación,
heartbeat, tiempo, consumo agregado y espacio físico, y detienen el árbol de procesos.
El resultado se verifica con ffprobe. Los trabajos cuyo ejecutor desaparece pasan a error con
posibilidad de reintento; no se vuelven a ejecutar automáticamente sin límite.

La conversión de archivos usa la cola y elimina entrada y temporales tras finalizar. Se reservan
cuotas antes de ejecutar, incluyendo archivos parciales, pistas y postprocesamiento. Esto puede
reducir la concurrencia cuando queda poco presupuesto: se prioriza no sobreasignar el disco.
El control por supervisión tiene un intervalo de 250 ms; puede existir un exceso transitorio entre
comprobaciones. Para un límite físico estricto, añade cuotas de filesystem o volúmenes dedicados.

Beat despacha cada 5 segundos y limpia cada minuto, con un worker de mantenimiento separado
para evitar que las conversiones largas bloqueen esas tareas. Los plazos de retención de archivos existentes
se mantienen; los trabajos perdidos conservan su reserva durante un período de seguridad antes de
la limpieza. Se limpian también conversiones antiguas y carpetas huérfanas envejecidas.
`RECORD_RETENTION_DAYS` limita trabajos sin archivos, historial y eventos (365 días por defecto,
0 para desactivar el archivo automático de registros). La eliminación se realiza en lotes.

Las cuotas y las estadísticas usan contadores de bytes en base de datos. Las estadísticas se cachean
15 segundos y la interfaz agrupa el polling con backoff. Usuarios y almacenamiento se consultan
en páginas de 100; la tabla de usuarios incluye búsqueda en servidor y navegación.
Las claves de metadatos son estables entre procesos; vaciar esa caché no vacía las sesiones.

## Actualizar un despliegue

1. Respalda la base y los archivos; detén web y todos los ejecutores antiguos antes de migrar.
2. Configura secretos propios en `.env`. Si se usaron credenciales predeterminadas, cambia la
   contraseña del administrador existente y rota `SECRET_KEY`. Cambiar la variable de contraseña
   inicial no modifica una cuenta ya creada.
3. Ejecuta `docker compose up -d --build`. El servicio web aplica `0004_job_execution_budget`,
   que contabiliza archivos existentes, y `0005_token_session`, que vincula los JWT a sesiones
   mediante identificadores opacos. Workers y Beat esperan a que web esté sano. Mantén una
   sola réplica de Beat. La primera migración puede tardar si hay muchos archivos.
4. Inicia sesión otra vez: los JWT anteriores no contienen el vínculo de sesión requerido.
   Verifica una descarga, una conversión y la limpieza en tu entorno.

Para despliegues sin Docker: instala las dependencias, ejecuta `python manage.py migrate`,
actualiza variables y reinicia los procesos. No ejecutes la migración con los workers anteriores activos.
Redis usa AOF y política `noeviction`; supervisa su memoria. La fila pendiente permite recuperar
el despacho aunque se pierda un mensaje; los resultados de tareas no se acumulan en Redis.

La distribución entre hosts, las copias de seguridad y el ajuste final de capacidad siguen siendo
decisiones de despliegue. No se asigna una capacidad de usuarios sin una prueba de carga con medios reales.

## Verificación realizada

- Suite de 43 pruebas aprobada con PostgreSQL y Redis, incluyendo conexiones concurrentes independientes.
- Suite en SQLite aprobada; se omiten las tres pruebas que requieren bloqueos de PostgreSQL.
- Comprobaciones de JavaScript y prueba de CSRF, polling agrupado y cambio de sesión aprobadas.
- Conversión real de un WAV sintético con FFmpeg, fallo controlado de un archivo inválido y recuperación
  de tareas pendientes mediante Celery Beat comprobados en contenedores desechables.
- Recorrido HTTP por Nginx y Gunicorn comprobado: escritura sin CSRF rechazada, conversión en cola,
  entrega privada por X-Accel y rechazo del enlace desde otra sesión.
- Imagen Docker construida; comprobaciones de Django y sincronización de migraciones sin errores.

La base SQLite local se migró tras crear una copia mediante la API de respaldo de SQLite en
`temp/db-before-audit-bef70a846e37405da276918d5dad962e.sqlite3`.
Las pruebas de contenedores se aislaron del despliegue existente. No se descargaron videos reales
ni se realizó una prueba de carga para estimar capacidad.
