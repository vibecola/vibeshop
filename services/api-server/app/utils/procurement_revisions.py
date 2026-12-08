"""Ревизии предложения комплектации: снимок, сравнение и строки «было → стало».

Чистые функции без базы: снимок пишет репозиторий в транзакции сохранения, читает сервис
дизайнера. Комментарий и контакт менеджера в снимок не входят: на выбор по цене не влияют.
"""

from __future__ import annotations

from decimal import Decimal

_PRICE_KEYS = ("price_kopecks", "discount_kind", "discount_value")


def item_key(item: dict) -> int | str:
    """Ключ позиции между ревизиями: товар по id, своя позиция по названию без регистра.

    У своей позиции нет id, переживающего пересохранение: строки переписываются целиком.
    Переименованная позиция поэтому читается как «убрали одну, добавили другую».
    """
    if item.get("product_id") is not None:
        return item["product_id"]
    return f"custom:{(item.get('name') or '').strip().casefold()}"


def _order(key: int | str) -> tuple:
    # Товары по id, как раньше, свои позиции после них.
    return (1, key) if isinstance(key, str) else (0, key)


def legacy_terms(data: dict) -> str | None:
    """Условия одним текстом: `terms`, иначе непустые старые поля через перевод строки."""
    terms = (data.get("terms") or "").strip()
    if terms:
        return terms
    parts = [(data.get(key) or "").strip() for key in ("delivery_terms", "service_terms", "comment")]
    joined = "\n".join(p for p in parts if p)
    return joined or None


def _date_iso(value) -> str | None:
    if value is None:
        return None
    return value if isinstance(value, str) else value.isoformat()


def format_quantity(value: Decimal, unit: str) -> str:
    """«24 м²», «1,5 м»: текст для писем и экрана компании, другого источника у него нет."""
    return f"{format(value.normalize(), 'f').replace('.', ',')} {unit}"


def fold_request_changes(rows: list[dict]) -> list[dict]:
    """Правки заявки от старых к новым свёрнуты по полю: самое раннее «было», самое позднее «стало».

    Поле, вернувшееся к исходному, не показывается: для компании в нём ничего не изменилось.
    """
    folded: dict[str, dict] = {}
    for row in rows:
        entry = folded.setdefault(row["field"], {"field": row["field"], "before": row["before_value"]})
        entry["after"] = row["after_value"]
        entry["changed_at"] = row["changed_at"]
    return [entry for entry in folded.values() if entry["before"] != entry["after"]]


def final_price(price_kopecks: int | None, kind: str | None, value: int | None) -> int | None:
    """Цена заказчику после скидки; без цены каталога считать нечего."""
    if price_kopecks is None:
        return None
    if kind == "percent" and value is not None:
        return round(price_kopecks * (100 - value) / 100)
    if kind == "amount" and value is not None:
        return max(price_kopecks - value, 0)
    return price_kopecks


def _snapshot_item(item: dict) -> dict:
    row = {
        "product_id": item.get("product_id"),
        "name": item.get("name"),
        "price_kopecks": item.get("price_kopecks"),
        "discount_kind": item.get("discount_kind"),
        "discount_value": item.get("discount_value"),
        "final_price_kopecks": final_price(
            item.get("price_kopecks"), item.get("discount_kind"), item.get("discount_value")
        ),
    }
    if item.get("product_id") is None:
        # Ключи только у своей позиции: снимки товаров каталога остаются прежними.
        row["custom"] = True
        row["price_from"] = bool(item.get("price_from"))
        row["description"] = item.get("custom_description")
        row["files"] = [f.get("url") for f in item.get("custom_files") or []]
    return row


def _content(item: dict) -> tuple:
    """Описание и файлы своей позиции: правка спецификации — тоже правка предложения."""
    return (item.get("description") or None, tuple(item.get("files") or ()))


def build_snapshot(data: dict, items: list[dict]) -> dict:
    """Позиции по ключу: перестановка товаров в форме изменением не считается."""
    return {
        "items": [_snapshot_item(item) for item in sorted(items, key=lambda i: _order(item_key(i)))],
        "reward_kind": data.get("reward_kind"),
        "reward_value": data.get("reward_value"),
        "terms": legacy_terms(data),
        "delivery_date": _date_iso(data.get("delivery_date")),
    }


def _prices(item: dict) -> tuple:
    # «от» — часть цены: «от 10 000» и «10 000» дизайнер читает по-разному.
    return (*(item.get(key) for key in _PRICE_KEYS), bool(item.get("price_from")))


def _comparable(snapshot: dict) -> tuple:
    # Название не сравнивается: переименование товара в каталоге не правка предложения.
    return (
        {item_key(item): (_prices(item), _content(item)) for item in snapshot.get("items", [])},
        snapshot.get("reward_kind"),
        snapshot.get("reward_value"),
        legacy_terms(snapshot),
        snapshot.get("delivery_date"),
    )


def same_offer(before: dict, after: dict) -> bool:
    """Те же товары, цены, скидка, вознаграждение, условия и срок; менеджер и названия не в счёт."""
    return _comparable(before) == _comparable(after)


def rejected_snapshot(prev_status: str | None, last: dict | None) -> dict | None:
    """Снимок предложения, которое дизайнер отклонил, если компания отвечает поверх отказа.

    Отклонённое лежит строкой со статусом `rejected` (его снимок — последняя ревизия) или уже
    отозвано: тогда ревизия `withdrawn` несёт пометку `rejected`, иначе «отозвать и отправить
    то же самое» обходило бы отказ.
    """
    if last is None:
        return None
    if prev_status == "rejected":
        return last["snapshot"]
    if prev_status is None and last["kind"] == "withdrawn" and last["snapshot"].get("rejected"):
        return last["snapshot"]
    return None


def revision_kind(last: dict | None, snapshot: dict) -> str | None:
    """Вид новой ревизии; None — сохранили то же самое, писать нечего."""
    if last is None or last["kind"] == "withdrawn":
        return "sent"
    return None if _comparable(last["snapshot"]) == _comparable(snapshot) else "updated"


def diff_snapshots(before: dict, after: dict) -> list[dict]:
    """Что изменилось между соседними ревизиями: товары, вознаграждение, условия."""
    old = {item_key(item): item for item in before.get("items", [])}
    new = {item_key(item): item for item in after.get("items", [])}
    changes: list[dict] = []
    for key in sorted(old.keys() | new.keys(), key=_order):
        was, now = old.get(key), new.get(key)
        if was is None:
            changes.append({"type": "item_added", "before": None, "after": now})
        elif now is None:
            changes.append({"type": "item_removed", "before": was, "after": None})
        elif _prices(was) != _prices(now):
            changes.append({"type": "item_changed", "before": was, "after": now})
        elif _content(was) != _content(now):
            changes.append({"type": "item_details_changed", "before": was, "after": now})

    reward_was = (before.get("reward_kind"), before.get("reward_value"))
    reward_now = (after.get("reward_kind"), after.get("reward_value"))
    if reward_was != reward_now:
        changes.append({
            "type": "reward_changed",
            "before": None if reward_was[0] is None else {"kind": reward_was[0], "value": reward_was[1]},
            "after": None if reward_now[0] is None else {"kind": reward_now[0], "value": reward_now[1]},
        })

    terms_was, terms_now = legacy_terms(before), legacy_terms(after)
    if terms_was != terms_now:
        changes.append({"type": "terms_changed", "before": terms_was, "after": terms_now})
    if before.get("delivery_date") != after.get("delivery_date"):
        changes.append({"type": "delivery_date_changed", "before": before.get("delivery_date"),
                        "after": after.get("delivery_date")})
    return changes


def previous_prices(revisions: list[dict]) -> dict[int | str, dict]:
    """Цена позиции до последнего её изменения: {item_key: позиция}.

    Ревизии от старых к новым. Ищем назад, а не берём соседнюю: правка сроков доставки
    не должна стирать с карточки «было 12 000 ₽».
    """
    if not revisions:
        return {}
    current = {item_key(item): item for item in revisions[-1]["snapshot"].get("items", [])}
    found: dict[int | str, dict] = {}
    for revision in reversed(revisions[:-1]):
        for item in revision["snapshot"].get("items", []):
            key = item_key(item)
            now = current.get(key)
            if now is not None and key not in found and _prices(item) != _prices(now):
                found[key] = item
    return found


def history_entries(revisions: list[dict]) -> list[dict]:
    """Ревизии от новых к старым, каждая со своими изменениями относительно предыдущей."""
    entries = []
    previous = None
    for revision in revisions:
        snapshot = revision["snapshot"]
        changes = [] if previous is None or revision["kind"] == "withdrawn" else diff_snapshots(previous, snapshot)
        entries.append({**snapshot, "id": revision["id"], "kind": revision["kind"],
                        "created_at": revision["created_at"], "changes": changes})
        previous = snapshot
    return entries[::-1]


def changes_count(revisions: list[dict]) -> int:
    """Сколько раз предложение меняли: снятие не считается, первая отправка тоже."""
    return max(sum(1 for r in revisions if r["kind"] != "withdrawn") - 1, 0)
