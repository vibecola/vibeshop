"""Генератор хеша пин-кода для админского раздела «Платежи».

    python scripts/gen_payments_pin.py 123456

Печатает argon2-хеш. Его нужно положить в secrets/payments_admin_pin.txt
(локально) или в docker-secret, на который смотрит PAYMENTS_ADMIN_PIN_HASH_FILE.
Сам пин нигде не хранится — потеряли, сгенерируйте новый.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.utils.security import hash_password  # noqa: E402

EXPECTED_LENGTH = 6


def main() -> int:
    if len(sys.argv) != 2:
        print("Использование: python scripts/gen_payments_pin.py <пин>")
        return 1

    pin = sys.argv[1].strip()
    if not pin.isdigit():
        print("Пин должен состоять только из цифр")
        return 1
    if len(pin) != EXPECTED_LENGTH:
        # Не запрещаем: длину можно поменять через PAYMENTS_ADMIN_PIN_LENGTH,
        # но расхождение с дефолтом стоит заметить сразу, а не на форме входа.
        print(
            f"⚠️  Длина {len(pin)}, а раздел по умолчанию ждёт {EXPECTED_LENGTH} цифр — "
            f"не забудьте выставить PAYMENTS_ADMIN_PIN_LENGTH={len(pin)}"
        )

    print(hash_password(pin))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
