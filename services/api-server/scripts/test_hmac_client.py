#!/usr/bin/env python3
"""
Тест HMAC-подписи для GET /api/search/key

Использование:
    uv run python scripts/test_hmac_client.py [BASE_URL] [SECRET]

Аргументы (опциональные):
    BASE_URL  — например http://localhost:8000 (по умолчанию)
    SECRET    — MOBILE_HMAC_SECRET из .env или secrets/mobile_hmac_secret.txt
                (по умолчанию читается из файла secrets/mobile_hmac_secret.txt)

Примеры:
    uv run python scripts/test_hmac_client.py
    uv run python scripts/test_hmac_client.py http://localhost:8000 mysecret
    uv run python scripts/test_hmac_client.py https://erablaga.ru/api mysecret
"""

import hashlib
import hmac
import sys
import time
from pathlib import Path


def load_secret(secret_arg: str | None) -> str:
    if secret_arg:
        return secret_arg

    # Пытаемся прочитать из файла (как это делает сервер)
    # Сервер ищет secrets/ в корне монорепо: BuildShop/secrets/
    secret_file = Path(__file__).parent.parent.parent.parent / "secrets" / "mobile_hmac_secret.txt"
    if secret_file.exists():
        secret = secret_file.read_text().strip()
        if secret:
            print(f"[i] Секрет загружен из {secret_file}")
            return secret

    # Fallback на .env
    env_file = Path(__file__).parent.parent / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            if line.startswith("MOBILE_HMAC_SECRET="):
                secret = line.split("=", 1)[1].strip().strip('"').strip("'")
                if secret:
                    print("[i] Секрет загружен из .env")
                    return secret

    sys.exit(
        "Секрет не найден. Передайте его вторым аргументом "
        "или создайте secrets/mobile_hmac_secret.txt"
    )


def make_signature(secret: str, timestamp: int) -> str:
    return hmac.new(
        secret.encode(),
        str(timestamp).encode(),
        hashlib.sha256,
    ).hexdigest()


def request_search_key(base_url: str, secret: str) -> None:
    try:
        import urllib.request
        import json as _json
    except ImportError:
        sys.exit("Стандартная библиотека недоступна — это неожиданно")

    url = base_url.rstrip("/") + "/search/key"
    ts = int(time.time())
    sig = make_signature(secret, ts)

    print(f"\n{'='*55}")
    print(f"  URL        : {url}")
    print(f"  Timestamp  : {ts}")
    print(f"  Signature  : {sig[:16]}...{sig[-8:]}")
    print(f"{'='*55}")

    req = urllib.request.Request(url)
    req.add_header("X-Timestamp", str(ts))
    req.add_header("X-Signature", sig)

    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = _json.loads(resp.read())
            print(f"[OK] {resp.status} {resp.reason}")
            print(f"     key        : {body.get('key', '')[:40]}...")
            expires = body.get("expires_at") or body.get("ttl")
            print(f"     expires_at : {expires}")
    except urllib.error.HTTPError as e:
        body = e.read().decode()
        print(f"[FAIL] {e.code} {e.reason}")
        print(f"       {body}")

    # --- Тест повторной отправки той же подписи (replay protection) ---
    print(f"\n[>] Повторный запрос с той же подписью (ожидаем 401)...")
    req2 = urllib.request.Request(url)
    req2.add_header("X-Timestamp", str(ts))
    req2.add_header("X-Signature", sig)
    try:
        with urllib.request.urlopen(req2, timeout=10) as resp:
            print(f"[UNEXPECTED OK] {resp.status} — replay protection не работает!")
    except urllib.error.HTTPError as e:
        print(f"[OK] {e.code} — повтор отклонён (replay protection работает)")

    # --- Тест без заголовков ---
    print(f"\n[>] Запрос без заголовков (ожидаем 401)...")
    req3 = urllib.request.Request(url)
    try:
        with urllib.request.urlopen(req3, timeout=10) as resp:
            print(f"[UNEXPECTED OK] {resp.status} — эндпоинт не защищён!")
    except urllib.error.HTTPError as e:
        print(f"[OK] {e.code} — запрос без подписи отклонён")

    # --- Тест с устаревшим timestamp ---
    print(f"\n[>] Запрос с устаревшим timestamp (ts-30с, ожидаем 401)...")
    old_ts = ts - 30
    old_sig = make_signature(secret, old_ts)
    req4 = urllib.request.Request(url)
    req4.add_header("X-Timestamp", str(old_ts))
    req4.add_header("X-Signature", old_sig)
    try:
        with urllib.request.urlopen(req4, timeout=10) as resp:
            print(f"[UNEXPECTED OK] {resp.status} — окно времени не проверяется!")
    except urllib.error.HTTPError as e:
        print(f"[OK] {e.code} — устаревший timestamp отклонён")

    # --- Тест с неверной подписью ---
    print(f"\n[>] Запрос с неверной подписью (ожидаем 401)...")
    bad_sig = "a" * 64
    req5 = urllib.request.Request(url)
    req5.add_header("X-Timestamp", str(int(time.time())))
    req5.add_header("X-Signature", bad_sig)
    try:
        with urllib.request.urlopen(req5, timeout=10) as resp:
            print(f"[UNEXPECTED OK] {resp.status} — подпись не проверяется!")
    except urllib.error.HTTPError as e:
        print(f"[OK] {e.code} — неверная подпись отклонена")

    print(f"\n{'='*55}\n")


if __name__ == "__main__":
    base_url = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000/api"
    secret_arg = sys.argv[2] if len(sys.argv) > 2 else None
    secret = load_secret(secret_arg)
    request_search_key(base_url, secret)