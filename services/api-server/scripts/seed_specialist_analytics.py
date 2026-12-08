"""Тестовые данные аналитики специалиста: показы, открытия, клики, досмотры.

Зачем скрипт, а не INSERT в базу аналитики. Агрегаты (`view_daily`,
`action_daily`, `breakdown_daily`) считает воркер `services/analytics` по своим
правилам: день режется в поясе Москвы, показы складываются из `count` внутри
события, кривая удержания собирается из `max_position_ms/duration_ms`, глубина
чтения — из `engagement`. Написав строки агрегатов руками, мы получили бы числа,
которые в проде так не сложились бы, и любая ошибка чтения кабинета осталась бы
незамеченной. Поэтому скрипт публикует **события** ровно в тех же полях, в каких
их кладёт api-server, а всю арифметику делает настоящий воркер.

Мимо HTTP-ручек `/api/analytics/*` — намеренно: у них HMAC-подпись, дедуп
корзины и, главное, `ts = now()` в `/track`, то есть историю за месяц через них
не налить. Формат полей копируется с продюсеров:

    app/routers/analytics.py        — view / contacts_click / favorite / share
    app/services/impressions.py     — impression
    app/services/video_views.py     — video_view
    app/services/article_reads.py   — article_read

Объекты берутся из `mydb` по `specialist_id`: портфолио и идеи (`projects`),
ролики (`video_posts`, только `ready` — у незалитого не бывает ни показов, ни
досмотров), статьи (`articles`). Кабинет специалиста сегодня читает только
визитку и проекты, но события по видео и статьям собираются теми же потоками и
нужны экранам, которых ещё нет.

Что скрипт делает после публикации:

  * ждёт, пока воркер разберёт стримы (следит за числом строк в `events`);
  * пересчитывает `unique_daily` за весь период тем же запросом, что крутит
    `internal/rollup`. Сам воркер считает охват с оглядкой на трое суток
    (`UNIQUE_ROLLUP_LOOKBACK_DAYS`), и без этого шага у месячной истории охват
    был бы только за последние три дня.

Запуск (dev, всё поднято в docker-compose):

    uv run python scripts/seed_specialist_analytics.py --specialist 17
    uv run python scripts/seed_specialist_analytics.py --specialist 17 --days 60
    uv run python scripts/seed_specialist_analytics.py --specialist 17 --dry-run
    uv run python scripts/seed_specialist_analytics.py --specialist 17 --wipe

`--wipe` удаляет из базы аналитики всё, что относится к объектам этого
специалиста, и только потом сеет. Без него повторный запуск ДОЛИВАЕТ: агрегаты
инкрементные, и второй прогон удвоит числа.

Подключение к `mydb` берётся из `app.config.settings`, к базе `analytics` — тот
же хост и порт, имя базы `analytics`, логин/пароль из
`secrets/analytics_db_user.txt` / `analytics_db_password.txt` (переопределяются
`--analytics-dsn`).
"""

import argparse
import asyncio
import json
import logging
import random
import sys
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import asyncpg
import redis.asyncio as aioredis

# Запуск как `python scripts/seed_specialist_analytics.py` кладёт в sys.path саму
# scripts/, а не корень сервиса — без этого `app` не импортируется.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("seed_specialist_analytics")

# Пояс, в котором сервис аналитики режет сутки (internal/aggday). Время события
# генерируется в нём же: иначе вечерние показы уезжали бы во вчерашний день
# отчёта, и «сегодня» на экране не совпадало бы с «сегодня» у человека.
MSK = ZoneInfo("Europe/Moscow")

SECRETS_DIR = Path(__file__).resolve().parents[3] / "secrets"

# Подрезка стрима — как у продюсера (`_STREAM_MAXLEN`), только с запасом: за один
# прогон в стрим уезжает несколько тысяч записей, и потолок в 10 000 мог бы
# срезать непрочитанное, пока воркер разбирает предыдущую пачку.
STREAM_MAXLEN = 100_000

# Города для разреза `city`. Значения — id из `mydb.cities`; None означает
# сборку, которая заголовок X-City-Id не шлёт (такие в проде есть, и разрез
# обязан их переживать).
CITIES: list[tuple[int | None, int]] = [
    (605, 30),   # Москва
    (827, 16),   # Санкт-Петербург
    (466, 9),    # Краснодар
    (353, 8),    # Казань
    (276, 7),    # Екатеринбург
    (673, 6),    # Новосибирск
    (809, 5),    # Ростов-на-Дону
    (None, 19),  # заголовка нет
]

PLATFORMS: list[tuple[str | None, int]] = [
    ("android", 52),
    ("ios", 41),
    (None, 7),
]

APP_VERSIONS = ["1.12.0", "1.13.1", "1.14.0", "1.14.2"]

# Способы связи и что с ними делают. Пара (method, action) описывает клик
# целиком: «раскрыл телефон» и «нажал позвонить» — разные ступени.
CONTACT_METHODS: list[tuple[str, int]] = [
    ("phone", 45), ("whatsapp", 20), ("telegram", 18), ("max", 7), ("email", 5),
    ("website", 5),
]
CONTACT_ACTIONS: list[tuple[str, int]] = [
    ("reveal", 45), ("call", 30), ("open", 15), ("copy", 10),
]
SHARE_CHANNELS: list[tuple[str, int]] = [
    ("telegram", 30), ("whatsapp", 25), ("copy_link", 18), ("system", 12),
    ("max", 8), ("vk", 7),
]


def times(rng: random.Random, expected: float) -> int:
    """Сколько раз произошло редкое действие при ожидании `expected` за день.

    Дробная часть разыгрывается, а не округляется. `round(4 * 0.05)` — это ноль
    каждый день и ноль за месяц: у визитки со средними тремя открытиями в сутки
    так пропадали и репосты, и избранное целиком, хотя за период их должно быть
    несколько.
    """
    n = int(expected)
    if rng.random() < expected - n:
        n += 1
    return n


def weighted(rng: random.Random, options: list[tuple]) -> object:
    values = [v for v, _ in options]
    weights = [w for _, w in options]
    return rng.choices(values, weights=weights, k=1)[0]


# --------------------------------------------------------------------------- #
# Объекты специалиста
# --------------------------------------------------------------------------- #

@dataclass
class Targets:
    specialist_id: int
    projects: list[int] = field(default_factory=list)
    ideas: list[int] = field(default_factory=list)
    videos: list[tuple[int, int]] = field(default_factory=list)  # (id, duration_ms)
    articles: list[tuple[int, int]] = field(default_factory=list)  # (id, total_words)
    contacts: list[int] = field(default_factory=list)
    user_ids: list[int] = field(default_factory=list)
    account_ids: list[int] = field(default_factory=list)

    def entity_ids(self) -> dict[str, list[int]]:
        return {
            "specialist": [self.specialist_id],
            "project": self.projects + self.ideas,
            "video_post": [v for v, _ in self.videos],
            "article": [a for a, _ in self.articles],
        }


async def load_targets(pool: asyncpg.Pool, specialist_id: int) -> Targets:
    exists = await pool.fetchval(
        "SELECT 1 FROM mydb.specialists WHERE id = $1 AND deleted_at IS NULL",
        specialist_id,
    )
    if not exists:
        raise SystemExit(f"Специалиста {specialist_id} нет (или он удалён)")

    t = Targets(specialist_id=specialist_id)

    rows = await pool.fetch(
        """
        SELECT id, is_idea FROM mydb.projects
        WHERE specialist_id = $1 AND deleted_at IS NULL ORDER BY id
        """,
        specialist_id,
    )
    for r in rows:
        (t.ideas if r["is_idea"] else t.projects).append(r["id"])

    # Только ready: у ролика в pending_upload нет ни файла, ни длительности —
    # показывать его в ленте нечем, и досмотры по нему были бы выдумкой.
    rows = await pool.fetch(
        """
        SELECT id, COALESCE(duration_seconds, 0) AS d FROM mydb.video_posts
        WHERE author_type = 'specialist' AND author_id = $1
          AND deleted_at IS NULL AND status = 'ready'
        ORDER BY id
        """,
        specialist_id,
    )
    t.videos = [(r["id"], max(int(r["d"]), 1) * 1000) for r in rows]

    rows = await pool.fetch(
        "SELECT id FROM mydb.articles WHERE specialist_id = $1 ORDER BY id",
        specialist_id,
    )
    # Длина статьи нужна только как правдоподобное число в attributes: сама
    # глубина едет готовой (её на приёме считает api-server по карте статьи).
    t.articles = [(r["id"], 400 + (r["id"] * 137) % 1200) for r in rows]

    rows = await pool.fetch(
        "SELECT id FROM mydb.specialist_contacts WHERE specialist_id = $1 ORDER BY id",
        specialist_id,
    )
    t.contacts = [r["id"] for r in rows]

    # Зрители с аккаунтами: id из mydb (колонка user_id) и id мобильных
    # аккаунтов (attributes.account_id) — это РАЗНЫЕ последовательности, и
    # уникальные по ним считаются раздельно (миграция 019).
    rows = await pool.fetch(
        "SELECT id FROM mydb.users WHERE id <> $1 ORDER BY id LIMIT 40",
        specialist_id,
    )
    t.user_ids = [r["id"] for r in rows]

    try:
        rows = await pool.fetch(
            "SELECT id FROM customer.oauth_accounts WHERE deleted_at IS NULL"
            " ORDER BY id LIMIT 60"
        )
        t.account_ids = [r["id"] for r in rows]
    except asyncpg.PostgresError:
        t.account_ids = []

    return t


# --------------------------------------------------------------------------- #
# Генератор событий
# --------------------------------------------------------------------------- #

class Seeder:
    """Собирает записи стримов. Ничего не публикует — это делает вызывающий."""

    def __init__(self, rng: random.Random, targets: Targets, devices: list[str]):
        self.rng = rng
        self.t = targets
        self.devices = devices
        self.records: list[tuple[str, dict[str, str]]] = []

    # -- общее ---------------------------------------------------------- #

    def _client_attrs(self) -> dict:
        """Свойства приложения: платформа, город, версия сборки.

        Приезжают заголовками (`app/utils/client_meta.py`) и оседают в
        attributes — из платформы и города собираются разрезы, версия остаётся
        только в сырье.
        """
        attrs: dict = {}
        platform = weighted(self.rng, PLATFORMS)
        if platform:
            attrs["platform"] = platform
        city = weighted(self.rng, CITIES)
        if city:
            attrs["city_id"] = city
        if self.rng.random() < 0.9:
            attrs["app_version"] = self.rng.choice(APP_VERSIONS)
        return attrs

    def _viewer(self) -> tuple[str, int | None, int | None]:
        """Устройство и, с некоторой вероятностью, кто за ним сидит.

        Устройства берутся из пула с перекосом (часть зрителей возвращается) —
        иначе охват совпал бы с числом событий, а так он ведёт себя как живой.
        """
        device = self.rng.choice(self.devices)
        user_id = None
        account_id = None
        if self.t.account_ids and self.rng.random() < 0.35:
            account_id = self.rng.choice(self.t.account_ids)
        if self.t.user_ids and self.rng.random() < 0.12:
            user_id = self.rng.choice(self.t.user_ids)
        return device, user_id, account_id

    def _ts(self, day: date, now_ms: int) -> int:
        """Момент внутри дня — с дневным горбом и не позже «сейчас».

        Сутки считаются в поясе Москвы: событие, сгенерированное в UTC, легло бы
        в соседний день агрегата.
        """
        hour = weighted(self.rng, [
            (h, w) for h, w in zip(
                range(24),
                [1, 1, 1, 1, 1, 2, 3, 5, 7, 9, 10, 11, 11, 10, 10, 11, 13,
                 15, 16, 15, 13, 9, 5, 2],
            )
        ])
        moment = datetime(
            day.year, day.month, day.day, hour,
            self.rng.randrange(60), self.rng.randrange(60), tzinfo=MSK,
        )
        return min(int(moment.timestamp() * 1000), now_ms)

    def _add(self, stream: str, fields: dict[str, str]) -> None:
        self.records.append((stream, fields))

    # -- отдельные события ---------------------------------------------- #

    def impression(
        self, entity_type: str, entity_id: int, ts: int, source: str,
        *, position: int | None = None,
    ) -> None:
        """Показ карточки: одна строка = один объект за окно накопления.

        `count` — сколько раз карточка появлялась на экране за это окно, и
        агрегат обязан вырасти на него, а не на единицу.
        """
        device, user_id, account_id = self._viewer()
        count = weighted(self.rng, [(1, 70), (2, 20), (3, 7), (4, 3)])
        attrs = {
            "count": count,
            "visible_ms": count * self.rng.randrange(1100, 6500),
            **self._client_attrs(),
        }
        if position is not None:
            attrs["position"] = position
        if account_id is not None:
            attrs["account_id"] = account_id
        fields = {
            "event_id": str(uuid.uuid4()),
            "entity_type": entity_type,
            "entity_id": str(entity_id),
            "action": "impression",
            "ts": str(ts),
            "device_id": device,
            "source": source,
            "attributes": json.dumps(attrs, ensure_ascii=False),
        }
        if user_id is not None:
            fields["user_id"] = str(user_id)
        self._add("analytics:impression", fields)

    def view(
        self, entity_type: str, entity_id: int, ts: int, source: str,
        *, position: int | None = None,
    ) -> None:
        """Открытие карточки. Стрим — по имени сущности, action по умолчанию."""
        device, user_id, account_id = self._viewer()
        attrs = self._client_attrs()
        if position is not None:
            attrs["position"] = position
        if account_id is not None:
            attrs["account_id"] = account_id
        fields = {
            "entity_id": str(entity_id),
            "ts": str(ts),
            "device_id": device,
            "source": source,
            "attributes": json.dumps(attrs, ensure_ascii=False),
        }
        if user_id is not None:
            fields["user_id"] = str(user_id)
        self._add(f"analytics:{entity_type}_view", fields)

    def action(
        self, stream: str, action: str, entity_type: str, entity_id: int,
        ts: int, source: str, extra: dict | None = None,
    ) -> None:
        device, user_id, account_id = self._viewer()
        attrs = {**(extra or {}), **self._client_attrs()}
        if account_id is not None:
            attrs["account_id"] = account_id
        fields = {
            "entity_type": entity_type,
            "entity_id": str(entity_id),
            "action": action,
            "ts": str(ts),
            "device_id": device,
            "source": source,
            "attributes": json.dumps(attrs, ensure_ascii=False),
        }
        if user_id is not None:
            fields["user_id"] = str(user_id)
        self._add(stream, fields)

    def contacts_click(self, ts: int, source: str) -> None:
        extra: dict = {
            "contact_method": weighted(self.rng, CONTACT_METHODS),
            "contact_action": weighted(self.rng, CONTACT_ACTIONS),
        }
        if self.t.contacts:
            # id строки контакта, а не подпись: подпись подставляется на чтении.
            extra["contact_id"] = self.rng.choice(self.t.contacts)
        self.action(
            "analytics:contacts_click", "contacts_click", "specialist",
            self.t.specialist_id, ts, source, extra,
        )

    def video_view(self, video_id: int, duration_ms: int, ts: int, source: str) -> None:
        """Сессия просмотра ролика вместе с вердиктом антинакрутки.

        `counted`/`weight`/`engagement` считает api-server и кладёт в событие
        готовыми — воркер их только сохраняет. Здесь они имитируются: доля
        незачтённых сессий (пересмотры, свежие устройства) держит агрегат
        похожим на живой, где `impressions >= views`.
        """
        device, user_id, account_id = self._viewer()
        completed = self.rng.random() < 0.34
        if completed:
            max_position = duration_ms
        else:
            max_position = int(duration_ms * self.rng.uniform(0.05, 0.95))
        loops = weighted(self.rng, [(0, 82), (1, 13), (2, 4), (3, 1)])
        watched = int(max_position + loops * duration_ms * self.rng.uniform(0.6, 1.0))
        engagement = min(1.0, watched / duration_ms)
        counted = self.rng.random() < 0.86
        weight = 1.0 if user_id or account_id else weighted(
            self.rng, [(1.0, 30), (0.2, 70)]
        )
        attrs = {
            "watched_ms": watched,
            "max_position_ms": max_position,
            "duration_ms": duration_ms,
            "loops": loops,
            "completed": completed,
            "anchor_type": "user" if (user_id or account_id) else "device",
            "sound_on": self.rng.random() < 0.42,
            "received_ms": ts + self.rng.randrange(200, 30_000),
            **self._client_attrs(),
        }
        if account_id is not None:
            attrs["account_id"] = account_id
        fields = {
            "event_id": str(uuid.uuid4()),
            "entity_id": str(video_id),
            "action": "video_view",
            "ts": str(ts),
            "source": source,
            "counted": "1" if counted else "0",
            "weight": f"{weight:.3f}",
            "engagement": f"{engagement:.3f}",
            "device_id": device,
            "attributes": json.dumps(attrs, ensure_ascii=False),
        }
        if user_id is not None:
            fields["user_id"] = str(user_id)
        self._add("analytics:video_post_view", fields)

    def article_read(
        self, article_id: int, total_words: int, ts: int, source: str
    ) -> None:
        """Дочитывание: глубина в долях ТЕКСТА, посчитанная сервером.

        `counted=0` — сессия, не прошедшая проверку правдоподобия (пролистал за
        секунды): она остаётся в сырье, но среднюю глубину не двигает.
        """
        device, user_id, account_id = self._viewer()
        depth = min(1.0, max(0.03, self.rng.betavariate(2.0, 1.6)))
        active_ms = int(total_words * depth / 200 * 60_000 * self.rng.uniform(0.7, 1.6))
        counted = active_ms >= 3_000 and self.rng.random() < 0.93
        completed = counted and depth >= 0.9
        attrs = {
            "active_ms": active_ms,
            "max_block_index": max(1, int(depth * 24)),
            "total_words": total_words,
            "words_read": round(depth * total_words),
            "completed": completed,
            "received_ms": ts + active_ms + self.rng.randrange(200, 20_000),
            "scroll_percent": round(min(1.0, depth * self.rng.uniform(0.95, 1.15)), 3),
            **self._client_attrs(),
        }
        if account_id is not None:
            attrs["account_id"] = account_id
        fields = {
            "event_id": str(uuid.uuid4()),
            "entity_type": "article",
            "entity_id": str(article_id),
            "action": "article_read",
            "ts": str(ts),
            "device_id": device,
            "counted": "1" if counted else "0",
            "engagement": f"{depth:.4f}",
            "source": source,
            "attributes": json.dumps(attrs, ensure_ascii=False),
        }
        if user_id is not None:
            fields["user_id"] = str(user_id)
        self._add("analytics:article_read", fields)

    # -- дневная порция --------------------------------------------------- #

    def day(self, day: date, trend: float, now_ms: int) -> None:
        rng = self.rng
        # Выходные тише буднего дня, но не вдвое: ремонт смотрят и по субботам.
        weekday = [1.0, 1.05, 1.05, 1.0, 0.95, 0.8, 0.75][day.weekday()]
        factor = trend * weekday * rng.uniform(0.85, 1.15)

        self._profile_day(day, factor, now_ms)
        for pid in self.t.projects:
            self._project_day(pid, day, factor * rng.uniform(0.7, 1.3), now_ms)
        for pid in self.t.ideas:
            # Идея — соседний раздел с меньшей аудиторией.
            self._project_day(pid, day, factor * rng.uniform(0.25, 0.5), now_ms)
        for vid, duration in self.t.videos:
            self._video_day(vid, duration, day, factor, now_ms)
        for aid, words in self.t.articles:
            # Популярность статей разная и устойчивая: id как зерно даёт
            # одному материалу стабильно больше показов, чем другому.
            share = 0.35 + ((aid * 37) % 100) / 100
            self._article_day(aid, words, day, factor * share, now_ms)

    def _profile_day(self, day: date, factor: float, now_ms: int) -> None:
        rng = self.rng
        rows = max(1, int(rng.uniform(26, 48) * factor))
        views = 0
        for _ in range(rows):
            source = weighted(rng, [
                ("search", 34), ("feed", 24), ("project", 14), ("article", 8),
                ("recommendations", 8), ("catalog", 6), ("similar", 6),
            ])
            ts = self._ts(day, now_ms)
            position = rng.randrange(1, 40) if source in ("search", "feed") else None
            self.impression("specialist", self.t.specialist_id, ts, source, position=position)
            if rng.random() < 0.09:
                views += 1
                self.view(
                    "specialist", self.t.specialist_id, ts + rng.randrange(500, 9000),
                    source, position=position,
                )

        # Прямые заходы: по ссылке, из избранного — показа перед ними не было,
        # и привязывать их к ленте нечем.
        for _ in range(int(views * rng.uniform(0.2, 0.5)) + rng.randrange(0, 2)):
            views += 1
            self.view(
                "specialist", self.t.specialist_id, self._ts(day, now_ms),
                weighted(rng, [("share", 35), ("deeplink", 25), ("favorites", 22),
                               ("direct", 18)]),
            )

        for _ in range(times(rng, views * rng.uniform(0.12, 0.24))):
            self.contacts_click(
                self._ts(day, now_ms),
                weighted(rng, [("specialist", 70), ("search", 15), ("project", 15)]),
            )
        added = times(rng, views * rng.uniform(0.08, 0.15))
        for _ in range(added):
            self.action("analytics:favorite", "favorite_added", "specialist",
                        self.t.specialist_id, self._ts(day, now_ms), "specialist")
        # Снятие избранного — доля от добавлений, а не независимый бросок: иначе
        # за месяц выходит, что карточку убирали чаще, чем сохраняли.
        for _ in range(times(rng, added * 0.2)):
            self.action("analytics:favorite", "favorite_removed", "specialist",
                        self.t.specialist_id, self._ts(day, now_ms), "favorites")
        for _ in range(times(rng, views * rng.uniform(0.05, 0.10))):
            self.action("analytics:share", "share", "specialist",
                        self.t.specialist_id, self._ts(day, now_ms), "specialist",
                        {"share_channel": weighted(rng, SHARE_CHANNELS)})

    def _project_day(self, pid: int, day: date, factor: float, now_ms: int) -> None:
        rng = self.rng
        rows = max(1, int(rng.uniform(14, 30) * factor))
        views = 0
        for _ in range(rows):
            source = weighted(rng, [
                ("feed", 38), ("search", 22), ("specialist", 16), ("similar", 10),
                ("catalog", 8), ("recommendations", 6),
            ])
            ts = self._ts(day, now_ms)
            position = rng.randrange(1, 30) if source in ("feed", "search") else None
            self.impression("project", pid, ts, source, position=position)
            if rng.random() < 0.11:
                views += 1
                self.view("project", pid, ts + rng.randrange(500, 9000), source,
                          position=position)

        added = times(rng, views * rng.uniform(0.10, 0.20))
        for _ in range(added):
            self.action("analytics:favorite", "favorite_added", "project", pid,
                        self._ts(day, now_ms), "project")
        for _ in range(times(rng, added * 0.15)):
            self.action("analytics:favorite", "favorite_removed", "project", pid,
                        self._ts(day, now_ms), "favorites")
        for _ in range(times(rng, views * rng.uniform(0.04, 0.10))):
            self.action("analytics:share", "share", "project", pid,
                        self._ts(day, now_ms), "project",
                        {"share_channel": weighted(rng, SHARE_CHANNELS)})

    def _video_day(
        self, vid: int, duration_ms: int, day: date, factor: float, now_ms: int
    ) -> None:
        rng = self.rng
        rows = max(1, int(rng.uniform(12, 26) * factor))
        for _ in range(rows):
            source = weighted(rng, [
                ("feed", 55), ("specialist", 18), ("search", 12), ("share", 8),
                ("recommendations", 7),
            ])
            ts = self._ts(day, now_ms)
            position = rng.randrange(1, 25) if source == "feed" else None
            self.impression("video_post", vid, ts, source, position=position)
            # Лента с автовоспроизведением: плеер стартует у большинства
            # показанных карточек, и удержание считается как views/impressions.
            if rng.random() < 0.62:
                self.video_view(vid, duration_ms, ts + rng.randrange(300, 4000), source)
        if rng.random() < 0.5:
            self.action("analytics:share", "share", "video_post", vid,
                        self._ts(day, now_ms), "feed",
                        {"share_channel": weighted(rng, SHARE_CHANNELS)})

    def _article_day(
        self, aid: int, words: int, day: date, factor: float, now_ms: int
    ) -> None:
        rng = self.rng
        rows = max(1, int(rng.uniform(6, 16) * factor))
        views = 0
        for _ in range(rows):
            source = weighted(rng, [
                ("feed", 40), ("search", 24), ("specialist", 14), ("article", 10),
                ("recommendations", 12),
            ])
            ts = self._ts(day, now_ms)
            position = rng.randrange(1, 25) if source in ("feed", "search") else None
            self.impression("article", aid, ts, source, position=position)
            if rng.random() < 0.13:
                views += 1
                view_ts = ts + rng.randrange(500, 9000)
                self.view("article", aid, view_ts, source, position=position)
                # Дочитывание приходит отдельной сессией и только после
                # открытия: инвариант reads <= views держится по построению.
                if rng.random() < 0.55:
                    self.article_read(aid, words, view_ts + rng.randrange(1000, 5000),
                                      source)
        if views and rng.random() < 0.3:
            self.action("analytics:share", "share", "article", aid,
                        self._ts(day, now_ms), "article",
                        {"share_channel": weighted(rng, SHARE_CHANNELS)})


# --------------------------------------------------------------------------- #
# Публикация и досчёт
# --------------------------------------------------------------------------- #

async def publish(redis: aioredis.Redis, records: list[tuple[str, dict[str, str]]],
                  chunk: int = 400) -> None:
    """XADD пачками. Пауза между пачками — чтобы воркер успевал разбирать."""
    for start in range(0, len(records), chunk):
        pipe = redis.pipeline(transaction=False)
        for stream, fields in records[start:start + chunk]:
            pipe.xadd(stream, fields, maxlen=STREAM_MAXLEN, approximate=True)
        await pipe.execute()
        await asyncio.sleep(0.05)
        log.info("опубликовано %d / %d", min(start + chunk, len(records)), len(records))


def analytics_dsn(explicit: str | None) -> str:
    if explicit:
        return explicit
    user = (SECRETS_DIR / "analytics_db_user.txt").read_text(encoding="utf-8").strip()
    password = (SECRETS_DIR / "analytics_db_password.txt").read_text(encoding="utf-8").strip()
    return (
        f"postgresql://{user}:{password}"
        f"@{settings.DB_HOST}:{settings.DB_PORT}/analytics"
    )


async def count_events(conn: asyncpg.Connection, targets: Targets) -> int:
    total = 0
    for entity_type, ids in targets.entity_ids().items():
        if not ids:
            continue
        total += await conn.fetchval(
            "SELECT count(*) FROM events WHERE entity_type = $1 AND entity_id = ANY($2::bigint[])",
            entity_type, ids,
        )
    return total


async def wait_drained(conn: asyncpg.Connection, targets: Targets, expected: int,
                       timeout: float = 180.0) -> int:
    """Ждём, пока воркер разберёт стримы.

    Ориентир — число строк в `events`: точного совпадения ждать нельзя (часть
    событий могла существовать до прогона), поэтому ждём либо прироста на
    `expected`, либо остановки роста.
    """
    deadline = asyncio.get_event_loop().time() + timeout
    previous = -1
    stable = 0
    while asyncio.get_event_loop().time() < deadline:
        current = await count_events(conn, targets)
        if current >= expected:
            return current
        stable = stable + 1 if current == previous else 0
        if stable >= 5 and current > 0:
            log.warning("рост числа событий остановился на %d из ожидаемых %d",
                        current, expected)
            return current
        previous = current
        await asyncio.sleep(2)
    log.warning("не дождались разбора всех событий за %.0f с", timeout)
    return await count_events(conn, targets)


# Тот же запрос, что крутит `internal/rollup` (uniquesSQL), только окно задаётся
# нами: воркер считает охват за трое суток, а исторические дни надо закрыть все.
UNIQUES_SQL = """
INSERT INTO unique_daily (entity_type, entity_id, day, action,
                          devices, users, accounts, computed_at)
SELECT entity_type, entity_id, (occurred_at AT TIME ZONE 'Europe/Moscow')::date, action,
       count(DISTINCT device_id), count(DISTINCT user_id),
       count(DISTINCT attributes ->> 'account_id'), now()
FROM events
WHERE occurred_at >= (((now() AT TIME ZONE 'Europe/Moscow')::date - $1::int)::timestamp
                      AT TIME ZONE 'Europe/Moscow')
  AND NOT is_test
GROUP BY entity_type, entity_id, (occurred_at AT TIME ZONE 'Europe/Moscow')::date, action
ON CONFLICT (entity_type, entity_id, day, action)
DO UPDATE SET devices = EXCLUDED.devices, users = EXCLUDED.users,
              accounts = EXCLUDED.accounts, computed_at = EXCLUDED.computed_at
"""

WIPE_TABLES = ("events", "view_daily", "action_daily", "breakdown_daily", "unique_daily")


async def wipe(conn: asyncpg.Connection, targets: Targets) -> None:
    """Убирает из базы аналитики всё по объектам специалиста.

    Нужно потому, что агрегаты доливаются: без очистки повторный прогон удвоил
    бы показы. Трогает только перечисленные entity_id — чужие числа рядом в тех
    же таблицах остаются.
    """
    for entity_type, ids in targets.entity_ids().items():
        if not ids:
            continue
        for table in WIPE_TABLES:
            tag = await conn.execute(
                f"DELETE FROM {table} WHERE entity_type = $1 AND entity_id = ANY($2::bigint[])",
                entity_type, ids,
            )
            log.info("wipe %-16s %-11s %s", table, entity_type, tag)


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--specialist", type=int, required=True)
    parser.add_argument("--days", type=int, default=30,
                        help="сколько дней истории, включая сегодня")
    parser.add_argument("--seed", type=int, default=20260830,
                        help="зерно генератора: один и тот же прогон повторяем")
    parser.add_argument("--devices", type=int, default=450,
                        help="размер пула устройств (влияет на охват)")
    parser.add_argument("--redis-url", default=settings.REDIS_URL)
    parser.add_argument("--analytics-dsn", default=None)
    parser.add_argument("--wipe", action="store_true",
                        help="сначала удалить прежние данные по этим объектам")
    parser.add_argument("--dry-run", action="store_true",
                        help="только посчитать события, ничего не публикуя")
    args = parser.parse_args()

    pool = await asyncpg.create_pool(settings.database_dsn, min_size=1, max_size=2)
    try:
        targets = await load_targets(pool, args.specialist)
    finally:
        await pool.close()

    log.info(
        "специалист %s: проектов %d, идей %d, роликов %d, статей %d, контактов %d",
        args.specialist, len(targets.projects), len(targets.ideas),
        len(targets.videos), len(targets.articles), len(targets.contacts),
    )
    if not targets.contacts:
        log.warning("у специалиста нет контактов — разрез `contact` будет пустым, "
                    "останутся contact_method / contact_action")

    rng = random.Random(args.seed)
    devices = [str(uuid.uuid4()) for _ in range(args.devices)]
    seeder = Seeder(rng, targets, devices)

    today = datetime.now(MSK).date()
    now_ms = int(datetime.now(MSK).timestamp() * 1000)
    for i in range(args.days):
        day = today - timedelta(days=args.days - 1 - i)
        # Лёгкий рост к сегодняшнему дню: у отчёта с `compare=previous` должно
        # быть что сравнивать, и плоская история этого не даёт.
        trend = 0.75 + 0.5 * (i / max(1, args.days - 1))
        seeder.day(day, trend, now_ms)

    by_stream: dict[str, int] = {}
    for stream, _ in seeder.records:
        by_stream[stream] = by_stream.get(stream, 0) + 1
    for stream, count in sorted(by_stream.items()):
        log.info("%-28s %6d", stream, count)
    log.info("всего событий: %d за %d дней", len(seeder.records), args.days)

    if args.dry_run:
        log.info("--dry-run: ничего не опубликовано")
        return

    conn = await asyncpg.connect(analytics_dsn(args.analytics_dsn))
    try:
        if args.wipe:
            await wipe(conn, targets)
        before = await count_events(conn, targets)

        redis = aioredis.from_url(args.redis_url, decode_responses=True)
        try:
            await publish(redis, seeder.records)
        finally:
            await redis.aclose()

        total = await wait_drained(conn, targets, before + len(seeder.records))
        log.info("событий по объектам специалиста в базе аналитики: %d", total)

        rows = await conn.execute(UNIQUES_SQL, args.days + 1)
        log.info("unique_daily пересчитан: %s", rows)
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
