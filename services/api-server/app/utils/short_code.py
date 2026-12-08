"""
Короткие буквенные share-коды для товаров (как ozon.ru/c/{code}).

Кодируем целочисленный id товара в 7-буквенный код a–z и обратно —
взаимно-однозначно, без коллизий и без хранения в БД.

Схема:
    M = 26**7                    — всё пространство 7-буквенных кодов
    code_int = (id * A + B) mod M
    id       = ((code_int - B) * A_inv) mod M

A взаимно просто с M (M = 2**7 * 13**7, поэтому A нечётное и не кратно 13),
значит умножение по модулю M — перестановка на [0, M), т.е. биекция.
Смещение B убирает «неподвижные» коды вроде id=0 -> aaaaaaa и делает код
менее похожим на порядковый id. Это обфускация, а не шифрование: код
обратим, что для публичной карточки товара допустимо.

Алфавит — только a–z (26 символов), коды регистронезависимы: декодер
приводит вход к нижнему регистру, поэтому искажение регистра в ссылке
(автокапитализация клавиатуры, нормализация URL) не ломает резолв.

Длина 7: M = 26**7 ≈ 8.03 млрд > max int32 (~2.15 млрд) в 3.7 раза,
поэтому кодируется любой возможный id товара — потолка нет. Для id вне
диапазона encode всё же вернёт None (вызывающий код отдаст числовой id).
"""

CODE_LENGTH = 7
_ALPHABET = "abcdefghijklmnopqrstuvwxyz"
_BASE = len(_ALPHABET)  # 26
_INDEX = {ch: i for i, ch in enumerate(_ALPHABET)}

M = _BASE ** CODE_LENGTH  # 8_031_810_176

# ВНИМАНИЕ: _A и _B — неизменяемая часть формата ссылок. Менять их (или
# алфавит / длину) после того, как ссылки разошлись пользователям, НЕЛЬЗЯ:
# старые коды начнут декодироваться в другие id. Это не секрет (обфускация,
# не шифрование) — прятать в env/secrets смысла нет.
#
# _A — простое у точки золотого сечения M (Fibonacci hashing: соседние id
#      разлетаются максимально далеко), поэтому gcd(_A, M) == 1.
# _B — простое у точки 1/pi, аддитивное смещение.
# M = 26**7 = 2**7 * 13**7.
_A = 4_963_931_759          # множитель, gcd(_A, M) == 1
_B = 2_556_604_601          # аддитивное смещение
_A_INV = pow(_A, -1, M)     # мультипликативный обратный к _A по модулю M


def _int_to_code(n: int) -> str:
    chars = []
    for _ in range(CODE_LENGTH):
        n, r = divmod(n, _BASE)
        chars.append(_ALPHABET[r])
    return "".join(reversed(chars))


def _code_to_int(code: str) -> int:
    n = 0
    for ch in code:
        n = n * _BASE + _INDEX[ch]
    return n


def encode_id(entity_id: int) -> str | None:
    """id сущности -> 7-буквенный код. None, если id вне кодируемого диапазона."""
    if entity_id is None or entity_id < 0 or entity_id >= M:
        return None
    return _int_to_code((entity_id * _A + _B) % M)


def decode_code(code: str) -> int | None:
    """7-буквенный код -> id сущности. None, если код невалиден.

    Регистронезависимо: код приводится к нижнему регистру.
    """
    if not code or len(code) != CODE_LENGTH:
        return None
    code = code.lower()
    if any(ch not in _INDEX for ch in code):
        return None
    return ((_code_to_int(code) - _B) * _A_INV) % M


# id сущностей в БД — int4. Всё, что больше, гарантированно не существует
# (и роняло бы asyncpg DataError при подстановке в запрос).
_INT32_MAX = 2_147_483_647


def resolve_id(ref: str) -> int | None:
    """Разрешить path-параметр детального эндпоинта в числовой id.

    Числовая строка -> int как есть; иначе трактуем как 7-буквенный
    share-код и декодируем. None -> ссылка/код невалидны (роутер отдаёт 404).
    Так мобилка шлёт код на тот же эндпоинт, а декодирование делает сервер.

    Значения вне диапазона int4 (в т.ч. коды, декодирующиеся в id > 2^31-1)
    отбрасываются как несуществующие — иначе запрос упал бы DataError.
    """
    entity_id = int(ref) if ref.isdigit() else decode_code(ref)
    if entity_id is None or entity_id > _INT32_MAX:
        return None
    return entity_id


def account_qr_code(oauth_account_id: int | None) -> str:
    """Код покупателя в QR — id `customer.oauth_accounts`, закодированный кодеком выше.

    Одна функция на обе стороны: приложение получает код в профиле
    (`OAuthService._qr_code`) и рисует его QR-кодом как есть, а кабинет
    компании получает тот же код у каждого заказа (`orders.customer_id` — это
    тот же id аккаунта) и сверяет со сканом у себя. Две записи формулы
    разошлись бы, и сканер перестал бы находить заказы молча.

    Пустая строка — id вне кодируемого диапазона: QR у такого аккаунта нет.
    """
    if oauth_account_id is None:
        return ""
    return encode_id(oauth_account_id) or ""


# Обратно совместимые псевдонимы (кодек не зависит от типа сущности).
encode_product_id = encode_id
decode_product_code = decode_code

# Префикс share-ссылки по типу сущности. Namespace различается префиксом,
# поэтому один и тот же код у товара и компании — это ок (id-пространства
# разных таблиц).
SHARE_PREFIXES = {
    "product": "p",     # erablaga.ru/p/{code}
    "company": "c",     # erablaga.ru/c/{code}
    "specialist": "e",  # erablaga.ru/e/{code}  (эксперт/мастер)
    "interior": "i",    # erablaga.ru/i/{code}  (интерьер/проект)
    "article": "a",     # erablaga.ru/a/{code}  (статья)
    "video": "v",       # erablaga.ru/v/{code}  (видео-пост)
    "service": "s",     # erablaga.ru/s/{code}  (услуга компании)
}


def build_share_url(kind: str, entity_id: int) -> str | None:
    """Полная share-ссылка вида {SITE_URL}/{prefix}/{code}. None, если id
    не кодируется. `kind` — ключ из SHARE_PREFIXES."""
    code = encode_id(entity_id)
    if code is None:
        return None
    from app.config import settings
    return f"{settings.SITE_URL}/{SHARE_PREFIXES[kind]}/{code}"
