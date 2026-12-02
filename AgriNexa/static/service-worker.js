const CACHE_NAME = 'AgriNexa-shell-v3';
const CORE_ASSETS = [
  '/static/offline.html',
  '/static/css/theme.css',
  '/static/js/i18n.js',
  '/static/js/frontend_navigation.js',
  '/static/img/agri_logo.jpg',
  '/static/img/1.png',
  '/static/img/2.jpg',
  '/static/img/3.png',
  '/static/img/4.png',
  '/static/manifest.webmanifest'
];

self.addEventListener('install', event => {
  event.waitUntil(caches.open(CACHE_NAME).then(cache => cache.addAll(CORE_ASSETS)));
  self.skipWaiting();
});

self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys.filter(key => key !== CACHE_NAME).map(key => caches.delete(key))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', event => {
  if (event.request.method !== 'GET') return;

  const requestUrl = new URL(event.request.url);
  if (requestUrl.origin !== self.location.origin) return;

  if (event.request.mode === 'navigate') {
    event.respondWith(fetch(event.request).catch(() => caches.match('/static/offline.html')));
    return;
  }

  // Auction feeds, dashboards, and other authenticated GET endpoints must
  // always reflect the database. Only immutable static assets are cached.
  if (!requestUrl.pathname.startsWith('/static/')) {
    event.respondWith(fetch(event.request));
    return;
  }

  event.respondWith(
    caches.match(event.request).then(cached => cached || fetch(event.request).then(response => {
      if (response.ok) {
        const copy = response.clone();
        caches.open(CACHE_NAME).then(cache => cache.put(event.request, copy));
      }
      return response;
    }))
  );
});


