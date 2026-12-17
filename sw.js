// PUNDI service worker — caches the app shell so it still opens without internet.
// Bump CACHE_NAME whenever this file or index.html changes meaningfully so old caches get cleared.
var CACHE_NAME = 'pundi-cache-v3';
var APP_SHELL = ['./', './index.html', './manifest.json'];

self.addEventListener('install', function (event) {
  event.waitUntil(
    caches.open(CACHE_NAME).then(function (cache) {
      // Fetch each file fresh from the server (skipping the browser's HTTP cache) so we never pre-cache an
      // out-of-date copy. A single failed file must not block installing the worker.
      return Promise.all(APP_SHELL.map(function (url) {
        return fetch(new Request(url, { cache: 'reload' })).then(function (res) {
          if (res && res.ok) return cache.put(url, res);
        }).catch(function () { /* offline during install: runtime caching fills it in later */ });
      }));
    })
  );
  self.skipWaiting();
});

self.addEventListener('activate', function (event) {
  event.waitUntil(
    caches.keys().then(function (names) {
      return Promise.all(
        names.filter(function (n) { return n !== CACHE_NAME; })
             .map(function (n) { return caches.delete(n); })
      );
    })
  );
  self.clients.claim();
});

self.addEventListener('fetch', function (event) {
  var req = event.request;
  var url = new URL(req.url);
  // Only manage same-origin GET requests (the app shell itself). Everything else — CoinGecko price lookups,
  // Firebase/Firestore calls, Google sign-in — needs a live network round-trip anyway, so let those through.
  if (req.method !== 'GET' || url.origin !== self.location.origin) {
    return;
  }
  // Network-first: always prefer the freshest copy of the app when online (this app gets updated often).
  // 'no-cache' makes the browser re-check with the server instead of trusting a copy it fetched up to 10 minutes
  // ago (GitHub Pages' default). The cached copy is only used when there is truly no network.
  event.respondWith(
    fetch(req, { cache: 'no-cache' }).then(function (res) {
      if (res && res.ok) {
        var copy = res.clone();
        caches.open(CACHE_NAME).then(function (cache) { cache.put(req, copy); });
      }
      return res;
    }).catch(function () {
      return caches.match(req);
    })
  );
});
