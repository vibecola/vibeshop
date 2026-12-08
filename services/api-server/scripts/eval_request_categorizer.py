"""Прогон качества категоризации заявок: справляется ли grom-1.5-pro (NEC-615).

    uv run python -m scripts.eval_request_categorizer [результат.json]

Промпт тот же, что у прода (build_catalog/build_messages из сервиса), категории
берутся из базы (is_verified). Нужны доступная БД и ключ secrets/GPT_token.txt.
Верных ответов меньше THRESHOLD из 42 — код возврата 1.
"""
from __future__ import annotations

import asyncio
import json
import re
import sys
import time

from app.clients.gptunnel import GptunnelError, chat_completion
from app.database import connect_db
from app.repositories.categories import CategoryRepository
from app.services.procurement_categorizer import (
    SYSTEM_PROMPT_HEAD,
    build_catalog,
    build_messages,
    parse_category_answer,
)

THRESHOLD = 40

# (текст заявки, допустимые id); 0 — «категории нет», разбор отдаёт для него None
CASES = [
    ("Люстра в гостиную, латунь или состаренное золото, 6–8 рожков, диаметр до 90 см, потолок 3,1 м", {260}),
    ("Споты накладные чёрные под GU10, 8 шт на кухню", {266}),
    ("Керамогранит под камень 60×120 матовый, 40 м² в санузел", {81}),
    ("Диван угловой 2400×900, ткань букле, светлый", {412}),
    ("Смесители для раковины, 3 шт, чёрный матовый", {31}),
    ("Паркетная доска дуб натур, 70 м²", {526}),
    ("Унитаз подвесной безободковый с инсталляцией", {29, 445}),
    ("Трековая система чёрная: 24 м шинопровода и 18 светильников в кофейню", {261}),
    ("Обеденный стол на 6 персон, дуб, 180 см", {577}),
    ("Стулья обеденные 6 шт, велюр зелёный", {321}),
    ("Кровать 160×200 с мягким изголовьем в ткани", {397}),
    ("Матрас 160×200 средней жёсткости", {476}),
    ("Обои флизелиновые в спальню, 5 рулонов, пыльно-розовые", {572, 24}),
    ("Краска для стен моющаяся, RAL 9010, 30 литров", {105}),
    ("Входная дверь металлическая с терморазрывом", {38}),
    ("Межкомнатные двери скрытого монтажа, 5 шт, высота 2300", {37}),
    ("Радиаторы дизайнерские вертикальные 1800 мм, 4 шт, белые", {447}),
    ("Полотенцесушитель электрический чёрный 500×1000", {580}),
    ("Душевой трап линейный 90 см", {444}),
    ("Ванна отдельностоящая акрил 170 см", {18}),
    ("Зеркало круглое с подсветкой 80 см в ванную", {64}),
    ("Шторы блэкаут в спальню, два окна, высота 2,8 м", {395, 595}),
    ("Ковёр шерстяной 200×300 бежевый", {452}),
    ("Светодиодная лента 3000K для подсветки кухни, 6 м", {265}),
    ("Розетки и выключатели одной серии в чёрном цвете, около 60 постов", {589}),
    ("Кухня угловая под заказ 3,2 м, МДФ эмаль", {494, 61}),
    ("Шкаф-купе в прихожую 2,4 м", {488, 408, 523}),
    ("Садовая мебель: стол и четыре кресла, искусственный ротанг", {73}),
    ("Уличные фонари-столбики 60–80 см, IP65, тёплый свет, 12 шт вдоль дорожки", {53}),
    ("Фасадные панели под дерево на дом, 180 м²", {77}),
    ("Торшер в стиле мид-сенчури, латунь", {52}),
    ("Бра у кровати с выключателем, 2 шт", {305}),
    ("Реечные панели МДФ дуб на стену за ТВ, 6 м²", {123}),
    ("Кварцвинил замковый под дерево, 45 м²", {90}),
    ("Тумба под телевизор 200 см, орех", {475}),
    ("Карниз потолочный скрытый, 6 м", {592}),
    ("Декоративная штукатурка травертин на стену, 25 м²", {109}),
    ("Кондиционер сплит-система в спальню 20 м²", {35}),
    ("Постельное бельё сатин евро, 2 комплекта", {390}),
    ("Кресло-качалка в гостиную", {372}),
    ("Мойка кухонная гранитная 60 см", {30, 61}),
    ("Ремонт квартиры под ключ 92 м²", {0, 11}),
]


def raw_int(answer: str) -> int | None:
    m = re.search(r"-?\d+", answer)
    return int(m.group()) if m else None


def is_hit(got: int | None, raw: int | None, gold: set[int]) -> bool:
    """got — разобранная категория (None для 0 и невалидного id), raw — число из ответа.

    Ноль засчитывается только как литеральный 0; невалидный id — промах.
    """
    if got is not None:
        return got in gold
    return raw == 0 and 0 in gold


async def main() -> int:
    pool = await connect_db()
    try:
        rows = await CategoryRepository(pool).get_all(verified_only=False)
    finally:
        await pool.close()
    catalog, valid_ids = build_catalog(rows)
    names = {r["id"]: r["name"] for r in rows}
    sem = asyncio.Semaphore(4)

    async def one(i: int, text: str, gold: set[int]):
        async with sem:
            t0 = time.perf_counter()
            try:
                answer = (await chat_completion(build_messages(catalog, text, None, retry=False))).strip()
            except GptunnelError as e:
                return i, text, gold, None, f"ERR {e}", 0.0
            return i, text, gold, parse_category_answer(answer, valid_ids), answer, time.perf_counter() - t0

    results = sorted(await asyncio.gather(*(one(i, t, g) for i, (t, g) in enumerate(CASES))), key=lambda r: r[0])
    ok = 0
    out = []
    for _, text, gold, got, raw, dt in results:
        hit = is_hit(got, None if raw.startswith("ERR ") else raw_int(raw), gold)
        ok += hit
        got_s = "—" if got is None else f"{got} {names.get(got, '')}"
        gold_s = ", ".join("0 (нет категории)" if g == 0 else f"{g} {names.get(g, '')}" for g in sorted(gold))
        out.append({"ok": hit, "text": text, "got": got_s, "gold": gold_s, "raw": raw, "sec": round(dt, 1)})
        print(f"{'✓' if hit else '✗'} {dt:>4.1f}s  {text}\n      → {got_s}"
              + ("" if hit else f"\n      ожидал: {gold_s}  (сырой ответ: {raw!r})"))
    print(f"\nТочность: {ok}/{len(CASES)}")
    print(f"Длина системного промпта: {len(SYSTEM_PROMPT_HEAD) + len(catalog)} символов")
    if len(sys.argv) > 1:
        with open(sys.argv[1], "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
    return 0 if ok >= THRESHOLD else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
