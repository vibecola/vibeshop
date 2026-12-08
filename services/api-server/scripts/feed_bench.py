"""Замер лент глазами приложения: подпись HMAC как у мобилки, время ответа сервера.

    uv run python -m scripts.feed_bench --secret-file /path/to/mobile_hmac_secret.txt
    MOBILE_HMAC_SECRET=... uv run python -m scripts.feed_bench --base https://erablaga.ru
    uv run python -m scripts.feed_bench --secret-file ... --category 42 --city 1 --rounds 5

Ходит в настоящие /api/v1/products/feed и /api/v1/projects/feed, как приложение:
без админской сессии и без прокси экрана предпросмотра, поэтому цифры здесь —
то, что получит мобилка, а не админка.

Время сервера отделяется от сети так: /api/health ничего не делает, значит её
время до первого байта (TTFB) — это чистая дорога туда и обратно (сеть, TLS
уже прогрет, nginx, uvicorn). Разница «TTFB ленты − медиана TTFB health» —
сколько сервер думал над лентой. Все запросы идут по одному keep-alive
соединению, установка TCP/TLS меряется отдельно и в статистику не входит.

Секрет не печатается нигде и не уходит никуда, кроме подписи. Лимит ручек лент —
60 запросов в минуту на IP (slowapi): скрипт сам держит темп ниже, иначе
замер упёрся бы в 429 и лёг бы на ту же минуту, что и живые пользователи с
этого адреса.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import os
import secrets
import statistics
import sys
import time
from collections import deque
from email.utils import parsedate_to_datetime

import httpx

_PER_PATH_PER_MINUTE = 50  # ниже лимита 60/minute с запасом
_DEVICE_ID = "feed-bench"  # видно в логе ленты: по нему отличить замер от людей


class Client:
    def __init__(self, base: str, secret: str, timeout: float):
        self._secret = secret.encode()
        self._http = httpx.Client(base_url=base.rstrip("/"), timeout=timeout,
                                  headers={"User-Agent": "feed-bench", "X-Device-Id": _DEVICE_ID})
        self._clock_offset = 0.0
        self._sent: dict[str, deque[float]] = {}

    def close(self) -> None:
        self._http.close()

    def _pace(self, path: str) -> None:
        window = self._sent.setdefault(path, deque())
        now = time.monotonic()
        while window and now - window[0] > 60:
            window.popleft()
        if len(window) >= _PER_PATH_PER_MINUTE:
            wait = 60 - (now - window[0]) + 0.5
            print(f"    (пауза {wait:.0f} с — лимит {path})", flush=True)
            time.sleep(wait)
        window.append(time.monotonic())

    def _signed_headers(self) -> dict[str, str]:
        ts = str(int(time.time() + self._clock_offset))
        nonce = secrets.token_hex(8)
        sig = hmac.new(self._secret, f"{ts}:{nonce}".encode(), hashlib.sha256).hexdigest()
        return {"X-Timestamp": ts, "X-Nonce": nonce, "X-Signature": sig}

    def get(self, path: str, params: dict | None = None, *, signed: bool = True):
        """(статус, TTFB мс, всего мс, байт, json|None)."""
        if signed:
            self._pace(path)
        headers = self._signed_headers() if signed else {}
        started = time.perf_counter()
        with self._http.stream("GET", path, params=params, headers=headers) as r:
            ttfb = time.perf_counter() - started
            body = r.read()
            total = time.perf_counter() - started
            date = r.headers.get("date")
        data = None
        if r.headers.get("content-type", "").startswith("application/json"):
            try:
                data = r.json()
            except ValueError:
                data = None
        return r.status_code, ttfb * 1000, total * 1000, len(body), data, date

    def sync_clock(self) -> None:
        """Подпись живёт ±10 с по часам сервера: разошедшиеся часы машины — это 401
        на каждом запросе. Сдвиг берём из заголовка Date (точность — секунда)."""
        _, _, _, _, _, date = self.get("/api/health", signed=False)
        if date:
            self._clock_offset = parsedate_to_datetime(date).timestamp() - time.time()
            if abs(self._clock_offset) > 2:
                print(f"  часы машины расходятся с сервером на {self._clock_offset:+.0f} с — учтено в подписи")


def _stats(values: list[float]) -> str:
    if not values:
        return "—"
    ordered = sorted(values)
    p90 = ordered[min(len(ordered) - 1, int(round(0.9 * (len(ordered) - 1))))]
    return (f"мин {ordered[0]:6.0f}  медиана {statistics.median(ordered):6.0f}  "
            f"p90 {p90:6.0f}  макс {ordered[-1]:6.0f}  (n={len(ordered)})")


def _row(label: str, status: int, ttfb: float, total: float, size: int, base_rtt: float, extra: str = "") -> None:
    server = max(ttfb - base_rtt, 0.0)
    print(f"    {label:<24} {status}  TTFB {ttfb:6.0f} мс  всего {total:6.0f} мс  "
          f"сервер≈{server:5.0f} мс  {size / 1024:5.1f} КБ  {extra}", flush=True)


def run_feed(client: Client, title: str, path: str, first_params: dict, rounds: int, pages: int,
             limit: int, base_rtt: float) -> dict[str, list[float]]:
    print(f"\n{title}")
    first: list[float] = []
    cursor: list[float] = []
    for i in range(rounds):
        status, ttfb, total, size, data, _ = client.get(path, {**first_params, "limit": limit})
        if status != 200:
            print(f"    первая страница: {status} {data}")
            if status == 429:
                break
            continue
        first.append(ttfb)
        items = len(data.get("items", [])) if data else 0
        _row(f"#{i + 1} первая", status, ttfb, total, size, base_rtt,
             f"карточек {items}  feed_id={data.get('feed_id') if data else '?'}")
        next_cursor = data.get("next_cursor") if data else None
        for page in range(pages):
            if not next_cursor:
                break
            status, ttfb, total, size, data, _ = client.get(path, {"cursor": next_cursor, "limit": limit})
            if status != 200:
                print(f"    курсор: {status} {data}")
                break
            cursor.append(ttfb)
            _row(f"#{i + 1} курсор {page + 2}", status, ttfb, total, size, base_rtt,
                 f"карточек {len(data.get('items', []))}")
            next_cursor = data.get("next_cursor")
    return {"first": first, "cursor": cursor}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="https://erablaga.ru", help="адрес сервера (по умолчанию прод)")
    ap.add_argument("--secret-file", help="файл с MOBILE_HMAC_SECRET; иначе берётся из переменной окружения")
    ap.add_argument("--rounds", type=int, default=3, help="сколько раз открыть каждую ленту заново")
    ap.add_argument("--pages", type=int, default=2, help="сколько страниц по курсору за каждое открытие")
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--city", type=int, help="city_id для ленты товаров")
    ap.add_argument("--category", type=int, help="ещё и листинг категории")
    ap.add_argument("--room", type=int, help="ещё и листинг комнаты")
    ap.add_argument("--skip-projects", action="store_true")
    ap.add_argument("--timeout", type=float, default=30.0)
    args = ap.parse_args()

    if args.secret_file:
        with open(args.secret_file, encoding="utf-8") as fh:
            secret = fh.read().strip()
    else:
        secret = os.environ.get("MOBILE_HMAC_SECRET", "").strip()
    if not secret:
        print("Нет секрета: --secret-file или MOBILE_HMAC_SECRET", file=sys.stderr)
        return 2

    client = Client(args.base, secret, args.timeout)
    try:
        print(f"Сервер: {args.base}")
        started = time.perf_counter()
        client.sync_clock()
        setup_ms = (time.perf_counter() - started) * 1000
        print(f"  установка соединения (DNS + TCP + TLS + первый ответ): {setup_ms:.0f} мс")

        health = []
        for _ in range(10):
            status, ttfb, _, _, _, _ = client.get("/api/health", signed=False)
            if status == 200:
                health.append(ttfb)
        if not health:
            print("  /api/health не отвечает 200 — дальше мерить нечего", file=sys.stderr)
            return 1
        base_rtt = statistics.median(health)
        print(f"  /api/health (дорога туда-обратно, без работы): {_stats(health)} мс")

        results: dict[str, dict[str, list[float]]] = {}
        city = {"city_id": args.city} if args.city else {}
        scenarios = [("Товары: рекомендуем", {"scope": "recommended", **city})]
        if args.category:
            scenarios.append((f"Товары: категория {args.category}",
                              {"scope": "category", "category_id": args.category, **city}))
        if args.room:
            scenarios.append((f"Товары: комната {args.room}", {"scope": "room", "room_id": args.room, **city}))
        for title, params in scenarios:
            results[title] = run_feed(client, title, "/api/v1/products/feed", params,
                                      args.rounds, args.pages, args.limit, base_rtt)
        if not args.skip_projects:
            for kind in ("design", "architecture", "landscape", "interior"):
                title = f"Проекты: {kind}"
                results[title] = run_feed(client, title, "/api/v1/projects/feed", {"kind": kind},
                                          args.rounds, args.pages, args.limit, base_rtt)

        print(f"\nИтог, TTFB в мс (сервер ≈ TTFB − {base_rtt:.0f} мс сети):")
        for title, r in results.items():
            print(f"  {title}")
            print(f"    первая страница: {_stats(r['first'])}")
            print(f"    по курсору:      {_stats(r['cursor'])}")
    finally:
        client.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
