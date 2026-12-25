// Chỉ lo một việc: mất mạng thì hiện trang báo thay vì màn hình lỗi của trình duyệt. Không lưu đệm dữ liệu kho.
const KHO = 'mat-mang-1', TEP = ['/img/mat-mang.html', '/img/icon-192.png'];
addEventListener('install', e => { skipWaiting(); e.waitUntil(caches.open(KHO).then(c => c.addAll(TEP))); });
addEventListener('activate', e => e.waitUntil(clients.claim()));
addEventListener('fetch', e => {
  if (e.request.mode === 'navigate') e.respondWith(fetch(e.request).catch(() => caches.match(TEP[0])));
});
