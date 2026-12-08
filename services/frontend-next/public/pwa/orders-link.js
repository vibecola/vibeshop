// Кнопка «Открыть заказы»: показывается, когда в era-orders-shell есть копия
// /orders, по клику ставит отметку недоступности и уходит на неё. Общий файл
// для offline.html и need-network.html — script src, а не вторая копия;
// start.html держит свою копию инлайном, потому что там нельзя грузить файл
// скриптом (заставка холодного старта не должна ждать сеть).
// Имена совпадают с src/lib/offline-pages.ts, это сторожит npm run test:offline.
(function () {
    var SHELL_CACHE = 'era-orders-shell';
    var OFFLINE_PAGE = '/orders';
    var UNREACHABLE_MARK = '/__offline/unreachable';
    var link = document.getElementById('orders');
    if (!link || typeof caches === 'undefined') return;
    caches.open(SHELL_CACHE)
        .then(function (cache) { return cache.match(OFFLINE_PAGE); })
        .then(function (copy) { if (copy) link.hidden = false; })
        .catch(function () {});
    // Сервер только что молчал: отметка избавляет от второго таймаута.
    link.addEventListener('click', function (event) {
        event.preventDefault();
        caches.open(SHELL_CACHE)
            .then(function (cache) { return cache.put(UNREACHABLE_MARK, new Response(String(Date.now()))); })
            .catch(function () {})
            .then(function () { location.href = OFFLINE_PAGE; });
    });
})();
