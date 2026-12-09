#!/usr/bin/env python3
"""Заполняет агрегаты аналитики предсказуемыми числами — под ручную проверку кабинета.

Зачем отдельный скрипт, а не прогон событий через Redis Streams: проверять надо
ЧТЕНИЕ (кабинет компании), а не приём. Пройдя через воркер, числа зависели бы от
антифрода, порогов и границы суток, и «на экране 412» нельзя было бы сверить ни с
чем, кроме самого воркера. Здесь ряд задаётся формулой, скрипт печатает ожидаемые
итоги, и любое расхождение с экраном — это дефект чтения.

Пишет ровно в те таблицы, из которых читает первый график кабинета
(«Показы» / «Открытия» / «В корзину»):

  * view_daily.card_impressions, view_daily.views — показы и открытия;
  * action_daily.count для action='add_to_cart' — корзина.

Заодно кладёт action_daily для 'view' и 'impression': воркер пишет их в одной
транзакции с view_daily, и инвариант «сумма action_daily.view по source равна
view_daily.views» держится и здесь — иначе топ товаров и разрез по source
показывали бы числа, несовместимые с графиком.

Идемпотентен: строки перезаписываются по первичному ключу (SET, не +=), так что
повторный прогон с теми же аргументами даёт тот же результат.

Соединение — через `docker exec` в контейнер postgres: у скрипта нет зависимостей
кроме psql внутри контейнера, а прод-БД аналитики наружу не опубликована вовсе.
Для другого контура есть --psql.

Примеры:

    python scripts/seed_test_data.py --company-id 27
    python scripts/seed_test_data.py --company-id 27 --clean
    python scripts/seed_test_data.py --company-id 27 --json expected.json
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone

# Сутки агрегатов режутся по Москве (миграция 013), и «сегодня» здесь обязано
# считаться так же — иначе после 21:00 UTC скрипт писал бы в день, который
# кабинет считает завтрашним. Фиксированный сдвиг, а не zoneinfo: в Москве нет
# перехода на летнее время, а tzdata на Windows пришлось бы тащить зависимостью.
MSK = timezone(timedelta(hours=3))

# Окно по умолчанию: 30 дней текущего периода кабинета + 30 предыдущего, чтобы
# было чем проверить сравнение «+N%» в шапке графика.
DEFAULT_DAYS = 60
DEFAULT_PRODUCTS = 5

# Ряд показов: линейный рост от старого дня к сегодняшнему. Рост, а не шум —
# на графике сразу видно, не перевёрнута ли ось.
IMPRESSIONS_BASE = 100
IMPRESSIONS_STEP = 20

# Всплеск ровно неделю назад: ориентир, по которому подпись дня на графике
# сверяется с датой в БД. Без него все дни одинаковой формы и промах на сутки
# незаметен.
SPIKE_DAYS_AGO = 7
SPIKE_FACTOR = 3

# Доли следующих шагов воронки. Целочисленное деление намеренно: агрегаты
# хранят целые, и «ожидаемое» не должно зависеть от округления.
VIEWS_PER_IMPRESSIONS = 4
CART_PER_VIEWS = 5
CHECKOUT_PER_CART = 4
ORDERS_PER_CHECKOUT = 3

# Раскладка по источникам. Сумма долей каждого действия обязана давать 1 —
# проверяется в _split_by_source.
IMPRESSION_SOURCES = {"feed": 0.6, "search": 0.3, "catalog": 0.1}
VIEW_SOURCES = {"feed": 0.5, "search": 0.35, "catalog": 0.15}
CART_SOURCES = {"product": 1.0}
# checkout_started висит на КОМПАНИИ, а не на товаре: заказа ещё нет, а корзина
# принадлежит одной компании (см. services/checkout_events.py). Поэтому четвёртый
# шаг воронки читается из другого entity_type, чем первые три.
CHECKOUT_SOURCES = {"cart": 1.0}

# ── Профиль компании ────────────────────────────────────────────────────────
#
# Отдельный путь, а не верх товарной воронки: к товару идут через его карточку в
# ленте, на профиль — через карточку компании. Поэтому и ряд свой, кратно меньше
# товарного: карточку компании видят реже, чем её товары.
PROFILE_IMPRESSIONS_PER_PRODUCT = 5   # показы профиля = товарные показы ÷ 5
PROFILE_VIEWS_PER_IMPRESSIONS = 4
CONTACTS_PER_VIEWS = 5
FAVORITES_PER_VIEWS = 10
SHARES_PER_VIEWS = 20
ACCOUNTS_PER_VIEWS = 3                # уникальные аккаунты приложения за день
DEVICES_PER_VIEWS = 2

# Источники открытий профиля — то, что рисует блок «Откуда приходят». Набор
# намеренно разнородный: пять строк с разными долями показывают и порядок
# сортировки, и то, что подписи берутся из справочника, а не из ключа.
PROFILE_IMPRESSION_SOURCES = {"feed": 0.7, "search": 0.3}
# `direct` в наборе нет намеренно: в приложении нет ни истории, ни адресной
# строки, и что за переход он бы означал — неизвестно. Записав его, мы бы
# проверяли экран на источнике, которого в жизни может не быть вовсе.
PROFILE_VIEW_SOURCES = {
    "feed": 0.4, "search": 0.25, "product": 0.2, "share": 0.15,
}
CONTACTS_SOURCES = {"company": 1.0}
FAVORITE_SOURCES = {"company": 1.0}
SHARE_SOURCES = {"company": 1.0}

# Сумма заказа в рублях: растёт по дню, чтобы выручка не была просто
# «количество × константа» и расхождение в один заказ было видно в рублях.
ORDER_AMOUNT_BASE = 990
ORDER_AMOUNT_STEP = 10
ORDER_AMOUNT_WITHIN_DAY = 100

# Метка синтетических заказов. Заказы живут в БОЕВОЙ схеме orders (в аналитику
# они сознательно не переезжают), и без метки отличить их от настоящих потом
# нечем. is_load_test заодно глушит уведомления, если по строке что-то сработает.
ORDER_MARKER = "seed:analytics-test"


# --------------------------------------------------------------------------- #
# Формулы ряда
# --------------------------------------------------------------------------- #

def day_totals(days_ago: int, days: int) -> tuple[int, int, int]:
    """Показы / открытия / корзина за один день — итог по всей компании.

    `days_ago` = 0 — сегодня. Индекс ряда считается от старого дня, поэтому
    длина окна меняет только его начало, а не форму хвоста у сегодняшнего дня.
    """
    index = days - 1 - days_ago
    impressions = IMPRESSIONS_BASE + IMPRESSIONS_STEP * index
    if days_ago == SPIKE_DAYS_AGO:
        impressions *= SPIKE_FACTOR
    views = impressions // VIEWS_PER_IMPRESSIONS
    cart = views // CART_PER_VIEWS
    return impressions, views, cart


def funnel_totals(cart: int) -> tuple[int, int]:
    """Два нижних шага воронки: начатых оформлений и заказов за день."""
    checkout = cart // CHECKOUT_PER_CART
    return checkout, checkout // ORDERS_PER_CHECKOUT


def profile_totals(impressions: int) -> dict[str, int]:
    """Ряд профиля компании за день — от товарных показов того же дня.

    Привязан к товарному ряду, а не задан отдельно: тогда всплеск 10 августа
    виден в обоих блоках, и «профиль живёт своей жизнью» нельзя списать на разные
    формулы.
    """
    p_impressions = impressions // PROFILE_IMPRESSIONS_PER_PRODUCT
    p_views = p_impressions // PROFILE_VIEWS_PER_IMPRESSIONS
    return {
        "profile_card_impressions": p_impressions,
        "profile_views": p_views,
        "contacts_click": p_views // CONTACTS_PER_VIEWS,
        "favorite_added": p_views // FAVORITES_PER_VIEWS,
        "share": p_views // SHARES_PER_VIEWS,
        "accounts": p_views // ACCOUNTS_PER_VIEWS,
        "devices": p_views // DEVICES_PER_VIEWS,
    }


def order_amount_rub(days_ago: int, days: int, index: int) -> int:
    """Сумма одного заказа в рублях — целыми, чтобы копейки не давали дробей."""
    return (ORDER_AMOUNT_BASE
            + ORDER_AMOUNT_STEP * (days - 1 - days_ago)
            + ORDER_AMOUNT_WITHIN_DAY * index)


def _split_evenly(total: int, parts: int) -> list[int]:
    """Раскладка целого по объектам без потери суммы: остаток уходит первым."""
    base, rest = divmod(total, parts)
    return [base + (1 if i < rest else 0) for i in range(parts)]


def _split_by_source(total: int, shares: dict[str, float]) -> dict[str, int]:
    """Раскладка по source с сохранением суммы.

    Дроби округляются вниз, а весь остаток отдаётся самому крупному источнику:
    иначе сумма по source разошлась бы с view_daily на единицы, а именно это
    расхождение отчёт и должен ловить.
    """
    if abs(sum(shares.values()) - 1.0) > 1e-9:
        raise ValueError(f"доли источников не дают единицу: {shares}")
    out = {name: int(total * share) for name, share in shares.items()}
    biggest = max(shares, key=lambda name: shares[name])
    out[biggest] += total - sum(out.values())
    return out


# --------------------------------------------------------------------------- #
# Доступ к БД
# --------------------------------------------------------------------------- #

def run_psql(psql: list[str], database: str, sql: str) -> str:
    """Выполняет SQL и возвращает stdout. ON_ERROR_STOP — чтобы частичная
    запись не выглядела успехом."""
    proc = subprocess.run(
        [*psql, "-d", database, "-v", "ON_ERROR_STOP=1", "-q", "-t", "-A", "-F", "\t", "-f", "-"],
        input=sql,
        text=True,
        encoding="utf-8",
        capture_output=True,
    )
    if proc.returncode != 0:
        sys.stderr.write(proc.stdout)
        sys.stderr.write(proc.stderr)
        raise SystemExit(f"psql вернул {proc.returncode}")
    return proc.stdout


def fetch_product_ids(psql: list[str], core_db: str, company_id: int, limit: int) -> list[int]:
    """id живых товаров компании — ровно тот же фильтр, что в
    CompanyAnalyticsRepository.get_product_ids: удалённые кабинет не спрашивает,
    и данные по ним на экран не попали бы."""
    out = run_psql(psql, core_db, f"""
        SELECT id FROM mydb.products
        WHERE company_id = {company_id} AND deleted_at IS NULL
        ORDER BY id
        LIMIT {limit};
    """)
    return [int(line) for line in out.split() if line.strip()]


# --------------------------------------------------------------------------- #
# Генерация SQL
# --------------------------------------------------------------------------- #

def build_sql(
    company_id: int, product_ids: list[int], today: date, days: int
) -> tuple[str, dict]:
    """SQL записи и ожидаемые числа — одной функцией, из одного ряда.

    Считать ожидаемое отдельным проходом значило бы завести второй источник
    правды: разойдясь с записью, он молча подтверждал бы неверный экран.
    """
    view_rows: list[str] = []
    action_rows: list[str] = []
    unique_rows: list[str] = []
    per_day: list[dict] = []

    for days_ago in range(days):
        day = today - timedelta(days=days_ago)
        impressions, views, cart = day_totals(days_ago, days)
        checkout, orders = funnel_totals(cart)
        profile = profile_totals(impressions)
        per_day.append({
            "day": day.isoformat(),
            "card_impressions": impressions,
            "views": views,
            "add_to_cart": cart,
            "checkout_started": checkout,
            "orders": orders,
            "orders_rub": sum(order_amount_rub(days_ago, days, i) for i in range(orders)),
            **profile,
        })

        # ── Профиль компании: своя карточка, свои открытия, свои контакты ──
        view_rows.append(
            f"('company', {company_id}, DATE '{day}', "
            f"{profile['profile_views']}, {profile['profile_card_impressions']})"
        )
        for action, shares, total in (
            ("impression", PROFILE_IMPRESSION_SOURCES, profile["profile_card_impressions"]),
            ("view", PROFILE_VIEW_SOURCES, profile["profile_views"]),
            ("contacts_click", CONTACTS_SOURCES, profile["contacts_click"]),
            ("favorite_added", FAVORITE_SOURCES, profile["favorite_added"]),
            ("share", SHARE_SOURCES, profile["share"]),
            ("checkout_started", CHECKOUT_SOURCES, checkout),
        ):
            for source, count in _split_by_source(total, shares).items():
                if count == 0:
                    continue
                action_rows.append(
                    f"('company', {company_id}, DATE '{day}', "
                    f"'{action}', '{source}', {count})"
                )
                if action == "view":
                    per_day[-1].setdefault("view_by_source", {})[source] = count

        # Охват: только аккаунты приложения. users = 0 намеренно — там id из
        # mydb (веб-кабинеты), и для трафика из приложения их не бывает.
        unique_rows.append(
            f"('company', {company_id}, DATE '{day}', 'view', "
            f"{profile['devices']}, 0, {profile['accounts']})"
        )

        by_product = zip(
            product_ids,
            _split_evenly(impressions, len(product_ids)),
            _split_evenly(views, len(product_ids)),
            _split_evenly(cart, len(product_ids)),
        )
        for product_id, p_impr, p_views, p_cart in by_product:
            view_rows.append(
                f"('product', {product_id}, DATE '{day}', {p_views}, {p_impr})"
            )
            for action, shares, total in (
                ("impression", IMPRESSION_SOURCES, p_impr),
                ("view", VIEW_SOURCES, p_views),
                ("add_to_cart", CART_SOURCES, p_cart),
            ):
                for source, count in _split_by_source(total, shares).items():
                    if count == 0:
                        continue
                    action_rows.append(
                        f"('product', {product_id}, DATE '{day}', "
                        f"'{action}', '{source}', {count})"
                    )

    view_values = ",\n".join(view_rows)
    action_values = ",\n".join(action_rows)
    unique_values = ",\n".join(unique_rows)
    oldest = today - timedelta(days=days - 1)
    sql = f"""
BEGIN;

-- Строки компании за окно сносятся целиком, а не переписываются по ключу:
-- разрез по source задаётся здесь, и старая строка с источником, которого нет в
-- нынешнем наборе, пережила бы UPSERT и молча добавилась к итогу. У товаров
-- такой проблемы нет — там ключ полный.
DELETE FROM view_daily
 WHERE entity_type = 'company' AND entity_id = {company_id}
   AND day BETWEEN DATE '{oldest}' AND DATE '{today}';
DELETE FROM action_daily
 WHERE entity_type = 'company' AND entity_id = {company_id}
   AND day BETWEEN DATE '{oldest}' AND DATE '{today}';
DELETE FROM unique_daily
 WHERE entity_type = 'company' AND entity_id = {company_id}
   AND day BETWEEN DATE '{oldest}' AND DATE '{today}';

INSERT INTO view_daily (entity_type, entity_id, day, views, card_impressions)
VALUES
{view_values}
ON CONFLICT (entity_type, entity_id, day) DO UPDATE
SET views = EXCLUDED.views,
    card_impressions = EXCLUDED.card_impressions;

INSERT INTO action_daily (entity_type, entity_id, day, action, source, count)
VALUES
{action_values}
ON CONFLICT (entity_type, entity_id, day, action, source) DO UPDATE
SET count = EXCLUDED.count;

INSERT INTO unique_daily (entity_type, entity_id, day, action, devices, users, accounts)
VALUES
{unique_values}
ON CONFLICT (entity_type, entity_id, day, action) DO UPDATE
SET devices = EXCLUDED.devices,
    users = EXCLUDED.users,
    accounts = EXCLUDED.accounts;

COMMIT;
"""
    return sql, {"per_day": per_day}


def build_clean_sql(company_id: int, product_ids: list[int], today: date, days: int) -> str:
    ids = ",".join(str(i) for i in product_ids)
    oldest = today - timedelta(days=days - 1)
    return f"""
BEGIN;
DELETE FROM view_daily
 WHERE entity_type = 'product' AND entity_id IN ({ids})
   AND day BETWEEN DATE '{oldest}' AND DATE '{today}';
DELETE FROM action_daily
 WHERE entity_type = 'product' AND entity_id IN ({ids})
   AND day BETWEEN DATE '{oldest}' AND DATE '{today}';
DELETE FROM view_daily
 WHERE entity_type = 'company' AND entity_id = {company_id}
   AND day BETWEEN DATE '{oldest}' AND DATE '{today}';
DELETE FROM action_daily
 WHERE entity_type = 'company' AND entity_id = {company_id}
   AND day BETWEEN DATE '{oldest}' AND DATE '{today}';
DELETE FROM unique_daily
 WHERE entity_type = 'company' AND entity_id = {company_id}
   AND day BETWEEN DATE '{oldest}' AND DATE '{today}';
COMMIT;
"""


def build_orders_sql(
    company_id: int, customer_id: int, today: date, days: int
) -> tuple[str, int, int]:
    """Заказы — последний шаг воронки, и единственная запись ВНЕ аналитики.

    Кабинет берёт этот шаг из orders.orders намеренно: заказы в аналитику не
    переезжают, чтобы не заводить второе число про выручку. Значит, проверить
    шаг, не тронув боевую схему, нечем.

    Время — полдень по Москве: кабинет режет сутки в Europe/Moscow, и заказ,
    поставленный на полночь, попадал бы в соседний день от часового пояса
    сессии Postgres. Тип 'pickup' — при нём delivery_address может быть пустым
    (ограничение orders_delivery_location_check).
    """
    rows: list[str] = []
    count = 0
    total_rub = 0
    for days_ago in range(days):
        day = today - timedelta(days=days_ago)
        _, _, cart = day_totals(days_ago, days)
        _, orders = funnel_totals(cart)
        for i in range(orders):
            amount = order_amount_rub(days_ago, days, i)
            count += 1
            total_rub += amount
            rows.append(
                f"({customer_id}, {company_id}, 'new', 'pickup', '+70000000000', "
                f"{amount}.00, TIMESTAMPTZ '{day} 12:00:00+03', '{ORDER_MARKER}', true)"
            )

    values = ",\n".join(rows)
    oldest = today - timedelta(days=days - 1)
    sql = f"""
BEGIN;
-- Идемпотентность: помеченные прошлым прогоном строки удаляются целиком, иначе
-- повторный запуск удваивал бы воронку. Настоящие заказы метки не имеют.
DELETE FROM orders.orders
 WHERE company_id = {company_id} AND customer_comment = '{ORDER_MARKER}'
   AND (created_at AT TIME ZONE 'Europe/Moscow')::date
       BETWEEN DATE '{oldest}' AND DATE '{today}';
INSERT INTO orders.orders
  (customer_id, company_id, status, type, phone, total_amount, created_at,
   customer_comment, is_load_test)
VALUES
{values};
COMMIT;
"""
    return sql, count, total_rub


def build_orders_clean_sql(company_id: int) -> str:
    return f"""
DELETE FROM orders.orders
 WHERE company_id = {company_id} AND customer_comment = '{ORDER_MARKER}';
"""


def pick_customer_id(psql: list[str], core_db: str) -> int:
    """Любой живой аккаунт покупателя: у orders.customer_id внешний ключ на
    customer.oauth_accounts, выдумать id нельзя."""
    out = run_psql(psql, core_db,
                   "SELECT id FROM customer.oauth_accounts "
                   "WHERE deleted_at IS NULL ORDER BY id LIMIT 1;")
    ids = [int(x) for x in out.split() if x.strip()]
    if not ids:
        raise SystemExit("нет ни одного аккаунта покупателя — заказ привязать не к кому")
    return ids[0]


def summarize(per_day: list[dict], window: int) -> dict:
    """Итоги текущего и предыдущего окна — ровно то, что кабинет показывает в
    шапке графика (сводка приходит с ?compare=previous)."""
    def total(rows: list[dict], key: str) -> int:
        return sum(row[key] for row in rows)

    current = per_day[:window]
    previous = per_day[window:window * 2]
    out: dict = {"window_days": window, "current": {}, "previous": {}, "delta_percent": {}}
    for key in ("card_impressions", "views", "add_to_cart",
                "checkout_started", "orders", "orders_rub",
                "profile_card_impressions", "profile_views",
                "contacts_click", "favorite_added", "share"):
        cur, prev = total(current, key), total(previous, key)
        out["current"][key] = cur
        out["previous"][key] = prev
        # Так же, как считает Hero.tsx: доля от предыдущего, округление до целых
        # процентов. Пустой предыдущий период сравнивать не с чем.
        out["delta_percent"][key] = round((cur - prev) / prev * 100) if prev else None

    # Доли переходов воронки — ровно как их считает _funnel в api-server: от
    # ПРЕДЫДУЩЕГО шага, а не от первого.
    steps = ("card_impressions", "views", "add_to_cart", "checkout_started", "orders")
    out["funnel_rate_percent"] = {}
    for previous, key in zip(steps, steps[1:]):
        base = out["current"][previous]
        out["funnel_rate_percent"][key] = (
            round(out["current"][key] / base * 100, 1) if base else None
        )

    # «Доля открытий» профиля — то же _rate, но со своим знаменателем: показы
    # карточки компании, а не товаров.
    impressions = out["current"]["profile_card_impressions"]
    out["profile_ctr_percent"] = (
        round(out["current"]["profile_views"] / impressions * 100, 1)
        if impressions else None
    )

    # «Откуда приходят»: сумма по источникам за окно, по убыванию — ровно в том
    # порядке, в каком их рисует BarList.
    sources: dict[str, int] = {}
    for row in current:
        for source, count in (row.get("view_by_source") or {}).items():
            sources[source] = sources.get(source, 0) + count
    out["profile_view_sources"] = dict(
        sorted(sources.items(), key=lambda kv: (-kv[1], kv[0]))
    )

    # Охват. uniquesSQL берёт avg по СТРОКАМ unique_daily за период, а строку мы
    # пишем на каждый день окна — значит знаменатель здесь длина окна, включая
    # дни с нулём. Считать среднее «по дням с событиями» было бы другим числом.
    accounts = [row["accounts"] for row in current]
    out["accounts_per_day_avg"] = round(sum(accounts) / len(accounts), 1)
    out["accounts_per_day_max"] = max(accounts)
    return out


# --------------------------------------------------------------------------- #

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--company-id", type=int, required=True)
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS,
                        help=f"глубина окна в днях, включая сегодня (по умолчанию {DEFAULT_DAYS})")
    parser.add_argument("--products", type=int, default=DEFAULT_PRODUCTS,
                        help="сколько товаров компании задействовать")
    parser.add_argument("--product-ids", type=str, default=None,
                        help="явный список id через запятую вместо выборки из mydb")
    parser.add_argument("--window", type=int, default=30,
                        help="период кабинета для расчёта итогов и сравнения")
    parser.add_argument("--orders", action="store_true",
                        help="записать ещё и заказы — ВНЕ аналитики, в боевую схему orders")
    parser.add_argument("--customer-id", type=int, default=None,
                        help="аккаунт покупателя для синтетических заказов")
    parser.add_argument("--clean", action="store_true",
                        help="удалить строки за окно и выйти (с --orders — и заказы)")
    parser.add_argument("--dry-run", action="store_true", help="только напечатать SQL")
    parser.add_argument("--json", type=str, default=None,
                        help="файл, куда сложить ожидаемые числа")
    parser.add_argument("--psql", type=str,
                        default="docker exec -i buildshop-postgres psql -U analytics_user",
                        help="команда psql (без -d)")
    parser.add_argument("--analytics-db", type=str, default="analytics")
    parser.add_argument("--core-db", type=str, default="buildshop_db")
    parser.add_argument("--core-psql", type=str,
                        default="docker exec -i buildshop-postgres psql -U buildshop_user",
                        help="команда psql для mydb (другая роль)")
    args = parser.parse_args()

    psql = args.psql.split()
    core_psql = args.core_psql.split()

    if args.product_ids:
        product_ids = [int(x) for x in args.product_ids.split(",")]
    else:
        product_ids = fetch_product_ids(core_psql, args.core_db, args.company_id, args.products)
    if not product_ids:
        raise SystemExit(f"у компании {args.company_id} нет живых товаров")

    today = datetime.now(MSK).date()

    if args.clean:
        run_psql(psql, args.analytics_db,
                 build_clean_sql(args.company_id, product_ids, today, args.days))
        print(f"удалено из аналитики: {len(product_ids)} товаров × {args.days} дней по {today}")
        if args.orders:
            run_psql(core_psql, args.core_db, build_orders_clean_sql(args.company_id))
            print(f"удалены синтетические заказы компании {args.company_id}")
        return

    sql, data = build_sql(args.company_id, product_ids, today, args.days)

    orders_sql = orders_count = orders_rub = None
    if args.orders:
        customer_id = args.customer_id or pick_customer_id(core_psql, args.core_db)
        orders_sql, orders_count, orders_rub = build_orders_sql(
            args.company_id, customer_id, today, args.days
        )

    if args.dry_run:
        print(sql)
        if orders_sql:
            print(orders_sql)
        return

    run_psql(psql, args.analytics_db, sql)
    if orders_sql:
        run_psql(core_psql, args.core_db, orders_sql)

    expected = {
        "company_id": args.company_id,
        "product_ids": product_ids,
        "today_msk": today.isoformat(),
        "days": args.days,
        "summary": summarize(data["per_day"], args.window),
        # Порядок — от сегодня в прошлое, как их отдаёт формула. График рисует
        # наоборот, и сверять удобнее по дате, а не по позиции.
        "per_day": data["per_day"],
    }
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(expected, fh, ensure_ascii=False, indent=2)

    s = expected["summary"]
    print(f"компания {args.company_id}: {len(product_ids)} товаров, {args.days} дней по {today} (МСК)")
    print(f"товары: {', '.join(str(i) for i in product_ids)}")
    print(f"\nОжидаемое за последние {s['window_days']} дней:")
    for key in ("card_impressions", "views", "add_to_cart", "checkout_started", "orders"):
        rate = s["funnel_rate_percent"].get(key)
        tail = f"   {rate}% от предыдущего шага" if rate is not None else ""
        print(f"  {key:<18} {s['current'][key]:>8}   "
              f"было {s['previous'][key]:>8}   {s['delta_percent'][key]:+}%{tail}")
    print(f"  {'выручка, руб':<18} {s['current']['orders_rub']:>8}")
    if args.orders:
        print(f"\nзаписано заказов: {orders_count} на {orders_rub} руб "
              f"за все {args.days} дней (метка customer_comment='{ORDER_MARKER}')")
    print("\nПрофиль компании (свой путь, до контактов):")
    for key, label in (("profile_card_impressions", "показы карточки"),
                       ("profile_views", "открытия профиля"),
                       ("contacts_click", "показать контакты"),
                       ("favorite_added", "в избранное"),
                       ("share", "поделиться")):
        print(f"  {label:<20} {s['current'][key]:>7}")
    print(f"  {'доля открытий':<20} {s['profile_ctr_percent']}%")
    print(f"  {'аккаунтов в день':<20} {s['accounts_per_day_avg']} "
          f"(в лучший день {s['accounts_per_day_max']})")
    print("\nОткуда приходят (открытия профиля по источникам):")
    total_views = s["current"]["profile_views"]
    for source, count in s["profile_view_sources"].items():
        print(f"  {source:<20} {count:>7}  {round(count / total_views * 100)}%")

    print("\nПоследние 7 точек графика:")
    for row in expected["per_day"][:7]:
        print(f"  {row['day']}  показы {row['card_impressions']:>6}  "
              f"открытия {row['views']:>5}  корзина {row['add_to_cart']:>4}  "
              f"оформление {row['checkout_started']:>3}  заказы {row['orders']:>2}")
    if args.json:
        print(f"\nожидаемые числа: {args.json}")


if __name__ == "__main__":
    main()
