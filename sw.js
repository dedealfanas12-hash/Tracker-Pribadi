// PUNDI service worker — caches the app shell so it still opens without internet.
// Bump CACHE_NAME whenever this file or index.html changes meaningfully so old caches get cleared.
var CACHE_NAME = 'pundi-cache-v2';
var APP_SHELL = ['./', './index.html', './manifest.json'];

self.addEventListener('install', function (event) {
  event.waitUntil(
    caches.open(CACHE_NAME).then(function (cache) {
      return cache.addAll(APP_SHELL);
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
  // Only manage same-origin GET requests (the app shell itself). Everything else —
  // CoinGecko price lookups, Firebase/Firestore calls, Google sign-in — needs a real
  // live network round-trip anyway, so let those pass straight through untouched.
  if (req.method !== 'GET' || url.origin !== self.location.origin) {
    return;
  }
  // Network-first: always prefer the freshest copy of the app when online (this app
  // gets updated often), and only fall back to the cached copy when there's truly no
  // network — that's the one case offline caching exists for in the first place.
  event.respondWith(
    fetch(req).then(function (res) {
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
