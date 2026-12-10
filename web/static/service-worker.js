// Prahaar LMS PWA Lightweight Shell ServiceWorker
const CACHE_NAME = 'prahaar-shell-v22';

self.addEventListener('install', (event) => {
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) => {
      return Promise.all(
        keys.map((key) => {
          if (key !== CACHE_NAME) {
            console.log('Purging legacy cache:', key);
            return caches.delete(key);
          }
        })
      );
    }).then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  // Never intercept non-GET requests (POST uploads, PATCH edits, etc.) or Range requests
  if (event.request.method !== 'GET' || event.request.headers.has('range')) {
    return;
  }

  const url = new URL(event.request.url);

  // 1. Never intercept streaming, media, or CBT upload/status requests
  if (
    url.pathname.startsWith('/api/stream') ||
    url.pathname.startsWith('/api/audio') ||
    url.pathname.startsWith('/api/pdf') ||
    url.pathname.startsWith('/api/cbt/upload') ||
    url.pathname.startsWith('/api/cbt/status')
  ) {
    return;
  }

  // 2. Network-first fetch for all other requests (satisfies Chrome PWA install criteria)
  event.respondWith(
    fetch(event.request).catch(async () => {
      const cached = await caches.match(event.request);
      return cached || Response.error();
    })
  );
});

// 3. Persistent Playback Notification -> Tap always focuses/opens GyanOVA at exact lecture
self.addEventListener('message', (event) => {
  const data = event.data || {};
  if (data.type === 'SHOW_PLAYBACK_NOTIF' && self.registration && self.registration.showNotification) {
    const targetUrl = data.messageId ? `/?v=${encodeURIComponent(data.messageId)}` : '/';
    event.waitUntil(
      self.registration.showNotification(data.title || 'GyanOVA Lecture', {
        body: data.body || 'Tap to return to lecture',
        icon: data.icon || '/static/icon-192.png?v=5',
        badge: '/static/icon-192.png?v=5',
        tag: 'gyanova-playback',
        renotify: false,
        silent: true,
        requireInteraction: false,
        data: { url: targetUrl, messageId: data.messageId || null }
      }).catch(() => {})
    );
  } else if (data.type === 'CLEAR_PLAYBACK_NOTIF' && self.registration && self.registration.getNotifications) {
    event.waitUntil(
      self.registration.getNotifications({ tag: 'gyanova-playback' })
        .then((list) => list.forEach((n) => n.close()))
        .catch(() => {})
    );
  }
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const targetUrl = (event.notification.data && event.notification.data.url) || '/';
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((clientList) => {
      for (const client of clientList) {
        if (client.url && client.url.startsWith(self.location.origin)) {
          return client.focus();
        }
      }
      if (self.clients.openWindow) {
        return self.clients.openWindow(targetUrl);
      }
    })
  );
});
