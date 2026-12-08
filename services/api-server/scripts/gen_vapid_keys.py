"""Выпустить пару VAPID-ключей для уведомлений о заказах на сайте (NEC-456).

    uv run python -m scripts.gen_vapid_keys

Печатает приватный и публичный ключ в base64url: приватный кладётся в
secrets/vapid_private_key.txt, публичный — в secrets/vapid_public_key.txt.

Ротация пары делает недействительными ВСЕ подписки: браузер привязывает
подписку к публичному ключу, и после смены каждому устройству придётся включить
уведомления заново.
"""

import base64

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def generate() -> tuple[str, str]:
    key = ec.generate_private_key(ec.SECP256R1())
    private_raw = key.private_numbers().private_value.to_bytes(32, "big")
    public_raw = key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    return _b64url(private_raw), _b64url(public_raw)


def main() -> None:
    private_key, public_key = generate()
    print(f"secrets/vapid_private_key.txt: {private_key}")
    print(f"secrets/vapid_public_key.txt:  {public_key}")


if __name__ == "__main__":
    main()
