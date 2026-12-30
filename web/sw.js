const C="ultimate-fight-v2";
self.addEventListener("install",e=>self.skipWaiting());
self.addEventListener("activate",e=>e.waitUntil((async()=>{
  // Purge caches from older shells so stale main.js/fs-shim.js cannot
  // resurrect the eager/full-download boot path.
  for(const k of await caches.keys()) if(k!==C) await caches.delete(k);
  await clients.claim();
})()));
self.addEventListener("fetch",e=>{
  const u=new URL(e.request.url);
  if(e.request.headers.has("range"))return; // lazy content.zip streaming: never intercept
  if(/\.(wasm|js|html|txt)$/.test(u.pathname)||u.pathname.endsWith("/")){
    e.respondWith(fetch(e.request).then(r=>{
      const c=r.clone();caches.open(C).then(x=>x.put(e.request,c));return r;
    }).catch(()=>caches.match(e.request)));
  }
});
