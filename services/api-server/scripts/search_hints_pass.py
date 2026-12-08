"""Проходы «значения только для поиска» (NEC-627): разбор и запись.

Что делает: читает публичные товары из Typesense (тот же scoped-ключ, что у
приложения, — значит, только то, что видно на витрине), находит размер или цвет
там, где производитель не дал их отдельной характеристикой, и пишет в
`PUT /internal/search-hints`. Значения попадают только в фильтры поиска —
карточка, кабинет и выгрузка их не видят. В прод-базу скрипт не ходит.

Правило Руслана (2026-11-08): в характеристиках — только слова производителя,
наша ошибка может задеть максимум поиск. Отсюда и границы разбора:
* берётся только то, где единица или значение написаны явно: «-15mm», «мм:
  600×127×2,5», «(WH, …)»; числа без единицы («R600», ковёр «0.8х1.5») —
  пропуск, это уже толкование;
* сомнительные коды цвета (GR, TN, OG, DG, BR) — пропуск;
* компании, по которым решено ждать фида (Обойкин ЮГ, 62), не трогаются.

Повторный запуск заменяет значения прохода у всех его кандидатов (сервер
меняет только разницу и переиндексирует только изменившиеся товары), так что
исправленный разбор или изменившийся фид просто перезаписываются. Новые товары
подсказок сами не получают — проход надо повторять.

Есть ли у товара значение от производителя, скрипт не смотрит: по индексу его не
отличить от нашей подсказки (обе лежат в f_*/fn_*), а приоритет производителя и
так держит индексатор — подсказка не попадает в документ, если у товара есть
своя характеристика.

Запуск (туннель на прод: 18000 → 127.0.0.1:8000):
    uv run python -m scripts.search_hints_pass                 # отчёт, ничего не пишет
    uv run python -m scripts.search_hints_pass --apply         # записать
    uv run python -m scripts.search_hints_pass --only tape-width --apply
На сервере, внутри контейнера (токен берётся из docker secret сам):
    docker exec api-server python -m scripts.search_hints_pass --api http://127.0.0.1:8000 --apply
Откат прохода: DELETE /internal/search-hints/{origin} (X-Admin-Token).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.parse
import urllib.request
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

# id характеристик на проде (mydb.attributes).
COLOR = 53
WIDTH = 959
LENGTH = 981
SLEEP_WIDTH = 1337   # «Ширина спального места», мм
SLEEP_LENGTH = 1325  # «Длина спального места», мм
BEDS, SOFAS = 397, 412

ARLIGHT = 78
SKIP_COMPANIES = frozenset({62})  # Обойкин ЮГ — ждём их фид (решение 2026-10-16)

# Коды цвета корпуса Арлайта — только однозначные.
_COLOR_CODES = {
    "WH": "Белый",
    "BK": "Черный",
    "GD": "Золотой",
    "SL": "Серебристый",
}
# Русские слова в той же скобке → канон «Цвета».
_COLOR_WORDS = {
    "белый": "Белый",
    "черный": "Черный",
    "чёрный": "Черный",
    "графит": "Графитовый",
    "графитовый": "Графитовый",
    "серый": "Серый",
    "золото": "Золотой",
    "золотой": "Золотой",
    "серебро": "Серебристый",
    "серебристый": "Серебристый",
    "красный": "Красный",
    "синий": "Синий",
    "зеленый": "Зеленый",
    "зелёный": "Зеленый",
    "бронза": "Бронза",
    "латунь": "Латунь",
    "медь": "Медь",
    "хром": "Хром",
}

_FIRST_GROUP = re.compile(r"\(([^()]*)\)")
_TAPE_WIDTH = re.compile(r"-(\d{1,2}(?:\.\d)?)mm\b")
_TAPE_TWO_DIMS = re.compile(r"\d(?:\.\d+)?x\d+(?:\.\d+)?mm\b")
_SLEEP_CONTEXT = re.compile(r"(спальн\w*\s+мест\w*|доступные\s+размеры|размеры?\s+спальн\w*)", re.I)
_SLEEP_PAIR = re.compile(r"(\d{2,4})\s*[xх×*]\s*(\d{2,4})\s*(см|мм)(?![а-яё])", re.I)
_COMPOUND = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*[xх×*]\s*(\d+(?:[.,]\d+)?)(?:\s*[xх×*]\s*\d+(?:[.,]\d+)?)?\s*$", re.I)


@dataclass(frozen=True)
class Hint:
    product_id: int
    attribute_id: int
    value: str


def _num(text: str) -> str:
    value = float(text.replace(",", "."))
    return str(int(value)) if value == int(value) else f"{value:g}"


# ─── Разбор: чистые функции ──────────────────────────────────────────────────


def arlight_colors(name: str) -> list[str]:
    """Цвет корпуса из первой скобки названия Арлайта: «(BK, 36 deg, 230V)»,
    «(WH-BK, …)», «(Белый RAL9003, …)». Неизвестный код — ничего."""
    m = _FIRST_GROUP.search(name)
    if not m:
        return []
    token = m.group(1).split(",")[0].strip()
    colors: list[str] = []
    if re.fullmatch(r"[A-Z]{2}(?:-[A-Z]{2})*", token):
        parts = token.split("-")
        if not all(p in _COLOR_CODES for p in parts):
            return []
        for p in parts:
            if _COLOR_CODES[p] not in colors:
                colors.append(_COLOR_CODES[p])
        return colors
    word = token.split()[0].lower() if token else ""
    color = _COLOR_WORDS.get(word)
    return [color] if color else []


def tape_width_mm(name: str) -> str | None:
    """Ширина ленты Арлайта: «RT-B120-15mm» → «15». Две величины
    («2.5x6mm» — профиль) — не ширина ленты, пропуск."""
    if _TAPE_TWO_DIMS.search(name):
        return None
    found = _TAPE_WIDTH.findall(name)
    if len(found) != 1:
        return None
    return _num(found[0])


def compound_length_width(value: str) -> tuple[str, str] | None:
    """«600×127×2,5» (подпись «Размер, мм:») → длина 600, ширина 127.
    Длина — большее из первых двух чисел: у плитки ПВХ порядок не всегда тот."""
    m = _COMPOUND.match(value)
    if not m:
        return None
    a, b = float(m.group(1).replace(",", ".")), float(m.group(2).replace(",", "."))
    if a <= 0 or b <= 0:
        return None
    length, width = max(a, b), min(a, b)
    return _num(str(length)), _num(str(width))


def sleeping_sizes(text: str) -> list[tuple[str, str]]:
    """Размеры спального места в мм: «Доступные размеры: 140 × 200 см 160 × 200 см»
    → [("1400", "2000"), ("1600", "2000")]. Только рядом со словами «спальное
    место» / «доступные размеры» (габариты кровати — другая величина) и только с
    написанной единицей. Ширина — меньшее число пары, длина — большее."""
    out: list[tuple[str, str]] = []
    for ctx in _SLEEP_CONTEXT.finditer(text or ""):
        window = text[ctx.end(): ctx.end() + 200]
        for a, b, unit in _SLEEP_PAIR.findall(window):
            k = 10 if unit.lower() == "см" else 1
            x, y = int(a) * k, int(b) * k
            if not (500 <= min(x, y) <= 2500 and 1500 <= max(x, y) <= 2500):
                continue  # не похоже на спальное место
            pair = (str(min(x, y)), str(max(x, y)))
            if pair not in out:
                out.append(pair)
    return out


# ─── Проходы ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Pass:
    key: str
    origin: str
    title: str
    applies: Callable[[dict], bool]
    hints: Callable[[dict], list[Hint]]
    # Нужно описание: его нет в индексе, берётся из карточки GET /products/{id}.
    needs_description: bool = False


def _arlight_color_hints(doc: dict) -> list[Hint]:
    return [Hint(int(doc["id"]), COLOR, c) for c in arlight_colors(doc["name"])]


def _tape_width_hints(doc: dict) -> list[Hint]:
    width = tape_width_mm(doc["name"])
    return [Hint(int(doc["id"]), WIDTH, width)] if width else []


def _compound_hints(doc: dict) -> list[Hint]:
    out: list[Hint] = []
    for value in doc.get("f_razmer_mm") or []:
        parsed = compound_length_width(value)
        if parsed:
            length, width = parsed
            out += [Hint(int(doc["id"]), LENGTH, length), Hint(int(doc["id"]), WIDTH, width)]
            break
    return out


def _sleeping_hints(doc: dict) -> list[Hint]:
    sources = [*(f"спальное место {v}" for v in doc.get("f_razmer_spalnogo_mesta") or []), doc.get("description") or ""]
    widths: list[str] = []
    lengths: list[str] = []
    for text in sources:
        for w, ln in sleeping_sizes(text):
            if w not in widths:
                widths.append(w)
            if ln not in lengths:
                lengths.append(ln)
    pid = int(doc["id"])
    return [Hint(pid, SLEEP_WIDTH, w) for w in widths] + [Hint(pid, SLEEP_LENGTH, ln) for ln in lengths]


PASSES = [
    Pass(
        "arlight-color", "name:arlight-color", "Цвет корпуса из названия (Арлайт)",
        lambda d: d.get("company_id") == ARLIGHT,
        _arlight_color_hints,
    ),
    Pass(
        "tape-width", "name:tape-width", "Ширина ленты из названия (Арлайт)",
        lambda d: d.get("company_id") == ARLIGHT and d.get("category_id") == 265,
        _tape_width_hints,
    ),
    Pass(
        "compound-size", "compound:razmer-mm", "Длина и ширина из «Размер, мм:»",
        lambda d: bool(d.get("f_razmer_mm")),
        _compound_hints,
    ),
    Pass(
        "sleeping-size", "text:sleeping-size", "Размер спального места из описания (кровати, диваны)",
        lambda d: d.get("category_id") in (BEDS, SOFAS),
        _sleeping_hints,
        needs_description=True,
    ),
]


def run_pass(p: Pass, docs: Iterable[dict]) -> tuple[list[int], list[Hint]]:
    """(кандидаты — их значения прохода заменяются, найденные значения)."""
    candidates, hints = [], []
    for doc in docs:
        if doc.get("company_id") in SKIP_COMPANIES or not p.applies(doc):
            continue
        candidates.append(int(doc["id"]))
        hints.extend(p.hints(doc))
    return candidates, hints


# ─── Ввод-вывод ──────────────────────────────────────────────────────────────


def _get_json(url: str, headers: dict | None = None):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def fetch_public_products(api: str) -> list[dict]:
    key = _get_json(f"{api}/api/search/key")
    node = key["node_url"]
    docs: dict[str, dict] = {}
    page = 1
    while True:
        q = urllib.parse.urlencode({
            "q": "*", "query_by": "name", "per_page": 250, "page": page,
            "include_fields": "id,name,company_id,category_id,f_razmer_mm,f_razmer_spalnogo_mesta",
        })
        d = _get_json(f"{node}/collections/products/documents/search?{q}", {"X-TYPESENSE-API-KEY": key["key"]})
        for h in d["hits"]:
            docs[h["document"]["id"]] = h["document"]
        if page * 250 >= d["found"] or not d["hits"]:
            break
        page += 1
    return list(docs.values())


def fill_descriptions(api: str, docs: list[dict]) -> None:
    """Описание — из публичной карточки: в индексе его нет."""
    for doc in docs:
        try:
            card = _get_json(f"{api}/api/v1/products/{doc['id']}")
        except Exception as e:  # снятый с витрины между чтениями — просто без описания
            print(f"   карточка {doc['id']} не прочитана: {e}")
            continue
        doc["description"] = card.get("description") or ""


def put_hints(api: str, token: str, origin: str, candidates: list[int], hints: list[Hint]) -> dict:
    """Пачками по ≤5000: каждая пачка — свой набор товаров с их значениями."""
    by_product: dict[int, list[Hint]] = {}
    for h in hints:
        by_product.setdefault(h.product_id, []).append(h)
    total = Counter()
    chunk: list[int] = []

    def flush() -> None:
        if not chunk:
            return
        items = [h for pid in chunk for h in by_product.get(pid, [])]
        body = json.dumps({
            "origin": origin,
            "product_ids": chunk,
            "items": [{"product_id": h.product_id, "attribute_id": h.attribute_id, "value": h.value} for h in items],
        }).encode()
        req = urllib.request.Request(
            f"{api}/internal/search-hints", data=body, method="PUT",
            headers={"X-Admin-Token": token, "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=120) as r:
            total.update(json.load(r))
        chunk.clear()

    size = 0
    for pid in candidates:
        n = max(1, len(by_product.get(pid, [])))
        if len(chunk) + 1 > 5000 or size + n > 5000:
            flush()
            size = 0
        chunk.append(pid)
        size += n
    flush()
    return dict(total)


def report(p: Pass, docs_by_id: dict[int, dict], candidates: list[int], hints: list[Hint]) -> None:
    with_hint = {h.product_id for h in hints}
    print(f"\n== {p.title} [{p.origin}]: кандидатов {len(candidates)}, со значением {len(with_hint)}, "
          f"значений {len(hints)}")
    print("   значения:", Counter(h.value for h in hints).most_common(12))
    shown = 0
    for pid in candidates:
        if shown >= 8:
            break
        doc = docs_by_id[pid]
        got = [h.value for h in hints if h.product_id == pid]
        print(f"   {pid}: {doc['name'][:95]} → {got or '—'}")
        shown += 1


def default_token_file() -> Path:
    """В контейнере api-server токен — docker secret; локально — файл в корне репозитория.

    Считается только при --apply и без обращения к несуществующим уровням пути:
    в образе скрипт лежит в /app/scripts, и parents[3] там нет.
    """
    secret = Path("/run/secrets/admin_token")
    if secret.exists():
        return secret
    here = Path(__file__).resolve()
    root = here.parents[3] if len(here.parents) > 3 else here.parent
    return root / "secrets" / "admin_token.txt"


def main(argv: list[str] | None = None) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--api", default="http://127.0.0.1:18000", help="api-server (туннель на прод)")
    ap.add_argument("--token-file", default=None,
                    help="файл с ADMIN_TOKEN; по умолчанию /run/secrets/admin_token в контейнере, "
                         "иначе secrets/admin_token.txt в корне репозитория")
    ap.add_argument("--only", choices=[p.key for p in PASSES], action="append")
    ap.add_argument("--apply", action="store_true", help="записать (без флага — только отчёт)")
    args = ap.parse_args(argv)

    docs = fetch_public_products(args.api)
    docs_by_id = {int(d["id"]): d for d in docs}
    print(f"Публичных товаров: {len(docs)}")
    token = Path(args.token_file or default_token_file()).read_text(encoding="utf-8").strip() if args.apply else ""
    for p in PASSES:
        if args.only and p.key not in args.only:
            continue
        if p.needs_description:
            fill_descriptions(args.api, [d for d in docs if d.get("company_id") not in SKIP_COMPANIES and p.applies(d)])
        candidates, hints = run_pass(p, docs)
        report(p, docs_by_id, candidates, hints)
        if args.apply:
            print("   записано:", put_hints(args.api, token, p.origin, candidates, hints))


if __name__ == "__main__":
    main()
