// TaskFlow service worker: Web Push notifications, a page to show when there is no internet (1.4), and in the
// launch part of 1.4 the board works offline: the last board you opened is kept, and moves you make wait in
// the page (app.js) until the internet is back.
const CACHE = 'taskflow-1.4b';
const BOARD = 'taskflow-board';
const OFFLINE = '/offline';
self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll([OFFLINE, '/static/img/logo.png'])).catch(() => {})
    .then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => e.waitUntil(
  caches.keys().then(keys => Promise.all(keys.filter(k => k !== CACHE && k !== BOARD).map(k => caches.delete(k))))
    .then(() => self.clients.claim())
));

self.addEventListener('fetch', e => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  // static files with a version (?v=...) never change: cache first, so the offline board still has its look
  if (url.pathname.startsWith('/static/') && url.searchParams.has('v')) {
    e.respondWith(caches.match(req).then(hit => hit || fetch(req).then(resp => {
      if (resp.ok) { const copy = resp.clone(); caches.open(CACHE).then(c => c.put(req, copy)); }
      return resp;
    })));
    return;
  }
  if (req.mode !== 'navigate') return;
  // signing out removes the kept board from this device
  if (url.pathname === '/logout' || url.pathname === '/login') {
    caches.delete(BOARD);
    return;
  }
  // the board: network first; a fresh copy is kept for the next time there is no internet
  if (url.pathname === '/board') {
    e.respondWith(fetch(req).then(resp => {
      if (resp.ok && !resp.redirected) { const copy = resp.clone(); caches.open(BOARD).then(c => c.put('/board', copy)); }
      return resp;
    }).catch(() => caches.open(BOARD).then(c => c.match('/board')).then(hit => hit || caches.match(OFFLINE))));
    return;
  }
  // every other page always comes from the network; without it the offline page is shown
  e.respondWith(fetch(req).catch(() => caches.match(OFFLINE)));
});

self.addEventListener('push', e => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch (err) { d = { title: 'TaskFlow', body: e.data ? e.data.text() : '' }; }
  e.waitUntil(self.registration.showNotification(d.title || 'TaskFlow', {
    body: d.body || '', icon: '/brand/logo.png', badge: '/static/img/icon-192.png',
    data: { url: d.url || '/' }, tag: d.url || 'taskflow'
  }));
});

self.addEventListener('notificationclick', e => {
  e.notification.close();
  const url = new URL((e.notification.data && e.notification.data.url) || '/', self.location.origin).href;
  e.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(list => {
    for (const c of list) { if (c.url === url && 'focus' in c) return c.focus(); }
    return self.clients.openWindow(url);
  }));
});
