const CACHE_NAME = "smart-home-pwa-v2010";
const STATIC_ASSETS = [
  "/",
  "/app.css",
  "/app.js",
  "/manifest.json",
  "/assets/images/ui_v2/all_lights.png",
  "/assets/images/ui_v2/bathroom_light.png",
  "/assets/images/ui_v2/bedroom_light.png",
  "/assets/images/ui_v2/door.png",
  "/assets/images/ui_v2/face.png",
  "/assets/images/ui_v2/fan.png",
  "/assets/images/ui_v2/home_control_bg.png",
  "/assets/images/ui_v2/living_light.png",
  "/assets/images/ui_v2/refresh.png",
  "/assets/images/ui_v2/register.png",
  "/assets/images/ui_v2/smart.png",
  "/assets/images/ui_v2/voice.png"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(STATIC_ASSETS))
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((names) => Promise.all(
      names.filter((name) => name !== CACHE_NAME).map((name) => caches.delete(name))
    ))
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (url.pathname.startsWith("/api/")) {
    return;
  }

  event.respondWith(
    caches.match(event.request).then((cached) => {
      if (cached) {
        return cached;
      }
      return fetch(event.request).then((response) => {
        const copy = response.clone();
        caches.open(CACHE_NAME).then((cache) => cache.put(event.request, copy));
        return response;
      });
    })
  );
});
