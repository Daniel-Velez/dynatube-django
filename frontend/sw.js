// ==========================================
// SERVICE WORKER - DYNATUBE PRO
// ==========================================

const CACHE_VERSION = '2.4.3';
const CACHE_NAME = 'dynatube-v' + CACHE_VERSION;

// Assets estáticos a cachear
const STATIC_ASSETS = [
    '/',
    '/index.html',
    '/css/style.css',
    '/css/auth.css',
    '/css/admin.css',
    '/js/script.js',
    '/js/api.js',
    '/js/auth.js',
    '/manifest.json'
];

// ==========================================
// INSTALACIÓN
// ==========================================
self.addEventListener('install', event => {
    console.log('[SW] Instalando Service Worker v' + CACHE_VERSION);

    event.waitUntil(
        caches.open(CACHE_NAME)
            .then(cache => {
                console.log('[SW] Cacheando assets estáticos');
                return cache.addAll(STATIC_ASSETS);
            })
            .then(() => {
                console.log('[SW] Assets cacheados exitosamente');
                return self.skipWaiting(); // Activa inmediatamente
            })
            .catch(err => {
                console.error('[SW] Error cacheando assets:', err);
            })
    );
});

// ==========================================
// ACTIVACIÓN
// ==========================================
self.addEventListener('activate', event => {
    console.log('[SW] Activando Service Worker v' + CACHE_VERSION);

    event.waitUntil(
        Promise.all([
            // Limpiar cachés antiguas
            caches.keys().then(cacheNames => {
                return Promise.all(
                    cacheNames.map(cacheName => {
                        if (cacheName.startsWith('dynatube-v') && cacheName !== CACHE_NAME) {
                            console.log('[SW] Eliminando caché antigua:', cacheName);
                            return caches.delete(cacheName);
                        }
                    })
                );
            }),
            // Tomar control inmediato
            self.clients.claim()
        ]).then(() => {
            console.log('[SW] Service Worker activado y controlando clientes');
        })
    );
});

// ==========================================
// FETCH - ESTRATEGIA DE CACHÉ
// ==========================================
self.addEventListener('fetch', event => {
    const { request } = event;
    const url = new URL(request.url);
    if (request.method !== 'GET' || url.origin !== self.location.origin || url.pathname.startsWith('/api/')) return;
    if (request.mode !== 'navigate' && !STATIC_ASSETS.includes(url.pathname)) return;

    event.respondWith(networkFirst(request));
});

async function networkFirst(request) {
    let response;
    try {
        response = await fetch(request, { cache: 'no-cache' });
    } catch {
        const cache = await caches.open(CACHE_NAME);
        return await cache.match(request) || createOfflineResponse(request);
    }

    if (response.ok) {
        try {
            const cache = await caches.open(CACHE_NAME);
            await cache.put(request, response.clone());
        } catch (error) {
            console.warn('[SW] No se pudo guardar el recurso:', error);
        }
    }
    return response;
}

/**
 * Crea una respuesta offline personalizada
 */
function createOfflineResponse(request) {
    const isHTML = request.mode === 'navigate' || request.headers.get('Accept')?.includes('text/html');

    if (isHTML) {
        return new Response(`
      <!DOCTYPE html>
      <html lang="es">
      <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Sin conexión - Dynatube</title>
        <style>
          body {
            font-family: 'Segoe UI', sans-serif;
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            min-height: 100vh;
            margin: 0;
            background: linear-gradient(135deg, #0d0d12 0%, #1a1a24 100%);
            color: #e2e2e5;
          }
          .container {
            text-align: center;
            padding: 40px;
          }
          .emoji {
            font-size: 80px;
            margin-bottom: 20px;
            animation: bounce 2s infinite;
          }
          h1 {
            font-size: 32px;
            margin-bottom: 10px;
            color: #00e5ff;
          }
          p {
            font-size: 16px;
            color: #8080a0;
            margin-bottom: 30px;
          }
          button {
            background: linear-gradient(to right, #00c8e0, #0099bb);
            color: #050a0c;
            border: none;
            padding: 12px 24px;
            border-radius: 8px;
            font-weight: 700;
            font-size: 14px;
            cursor: pointer;
            transition: transform 0.2s;
          }
          button:hover {
            transform: scale(1.05);
          }
          @keyframes bounce {
            0%, 100% { transform: translateY(0); }
            50% { transform: translateY(-20px); }
          }
        </style>
      </head>
      <body>
        <div class="container">
          <div class="emoji">📡</div>
          <h1>Sin conexión</h1>
          <p>No se pudo conectar al servidor. Verifica tu conexión a internet.</p>
          <button onclick="window.location.reload()">Reintentar</button>
        </div>
      </body>
      </html>
    `, {
            status: 503,
            statusText: 'Service Unavailable',
            headers: { 'Content-Type': 'text/html' }
        });
    }

    return new Response('Sin conexión', {
        status: 503,
        statusText: 'Service Unavailable'
    });
}

// ==========================================
// MENSAJES
// ==========================================
self.addEventListener('message', event => {
    const { type, payload } = event.data;

    switch (type) {
        case 'SKIP_WAITING':
            self.skipWaiting();
            break;

        case 'CACHE_URLS':
            if (payload && payload.urls) {
                caches.open(CACHE_NAME).then(cache => {
                    cache.addAll(payload.urls);
                });
            }
            break;

        case 'CLEAR_CACHE':
            caches.delete(CACHE_NAME).then(() => {
                console.log('[SW] Caché limpiada');
            });
            break;

        case 'GET_VERSION':
            event.ports[0].postMessage({ version: CACHE_VERSION });
            break;

        default:
            console.log('[SW] Mensaje no reconocido:', type);
    }
});

// ==========================================
// PUSH NOTIFICATIONS (Opcional)
// ==========================================
self.addEventListener('push', event => {
    const options = {
        body: event.data ? event.data.text() : 'Nueva notificación',
        icon: '/icons/icon-192.png',
        badge: '/icons/badge-72.png',
        vibrate: [200, 100, 200],
        tag: 'dynatube-notification',
        requireInteraction: false
    };

    event.waitUntil(
        self.registration.showNotification('Dynatube Pro', options)
    );
});

self.addEventListener('notificationclick', event => {
    event.notification.close();

    event.waitUntil(
        clients.openWindow('/')
    );
});

// ==========================================
// SYNC (Background Sync - Opcional)
// ==========================================
self.addEventListener('sync', event => {
    if (event.tag === 'sync-downloads') {
        event.waitUntil(syncDownloads());
    }
});

async function syncDownloads() {
    console.log('[SW] Sincronizando descargas...');
    // Implementar lógica de sincronización si es necesario
}

// ==========================================
// LOGGING
// ==========================================
console.log('[SW] Service Worker cargado - Versión:', CACHE_VERSION);
