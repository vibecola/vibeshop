"""Приём видео-просмотров: что засчитать, с каким весом, и публикация в стрим.

Здесь живёт вся антинакрутка. Она стоит именно тут, а не в analytics-воркере,
по одной причине: решение требует состояния зрителя (Redis-счётчики) и его
личности (сессия), а у воркера нет ни того, ни другого — он читает стрим и
пишет строки. Воркеру уезжает готовый вердикт `counted`/`weight`, который он
только сохраняет.

Рубежи, каждый закрывает то, что не закрывают остальные:

1. Длительность из БД — всё остальное считается в долях длительности, и,
   приняв её от клиента, мы бы проверяли клиента им же самим. Заодно это
   единственная проверка существования видео.
2. Порог просмотра — открытие карточки не просмотр. Карточка открывается на
   каждом переходе по ленте, и метрика без порога мерила бы скорость
   пролистывания, а не интерес.
3. Правдоподобие — числа приходят от клиента, и внутренне противоречивые
   (посмотрел больше, чем ролик мог проиграть) отбрасываются целиком.
4. Часовой кап на пару (видео, личность) И на пару (видео, устройство) —
   независимые ключи, засчитывается только прошедшее оба. Нужен и без злого
   умысла: зритель, пересматривающий понравившийся ролик, накрутил бы автору
   просмотр за каждый запуск. Событие при этом сохраняется (counted=false) —
   повторный просмотр сам по себе сигнал вовлечённости, терять его незачем.
5. Считающий кап на пару (видео, IP) — поднимает цену ротации device_id с
   «цикла в баше» до пула прокси.
6. Бюджет реального времени — за час нельзя посмотреть больше часа видео.
   Ловит почти любой скрипт, потому что скрипт не ждёт.

Ни один из рубежей 2-6 не выбрасывает событие: не прошедшее записывается с
`counted=false`. Сырьё нужно целиком — по нему считается watch time автора и
разбирается накрутка, а стёртого события в разборе не хватит. Рубеж 1 —
исключение: у события про несуществующее видео нет и смысла, хранить нечего.
"""
import hashlib
import ipaddress
import json
import time
from collections import Counter
from datetime import UTC, datetime

import asyncpg

from app.config import settings
from app.models.analytics_sources import normalize as normalize_source
from app.models.video_views import VideoViewSession
from app.redis import SafeRedis
from app.utils.logging import get_logger

logger = get_logger("services.video_views")

_STREAM = "analytics:video_post_view"
# Совпадает с STREAM_MAXLEN воркера: тот всё равно подрезает, но и продюсер не
# даёт стриму распухнуть, пока воркер лежит.
_STREAM_MAXLEN = 10_000

# Потолок правдоподобия: watched_ms не может превышать длительность, умноженную
# на число проигрываний (автоповтора в плеере нет, loops — это перезапуски самим
# зрителем). 1.2 — запас на незавершённый последний проход и погрешность таймера
# плеера.
_WATCHED_TOLERANCE = 1.2

# Маркер «такого видео нет» в кеше длительностей. Кладётся ненадолго: запись
# могла ещё не доехать до 'ready', и вечный отрицательный кеш выкосил бы
# просмотры только что опубликованного ролика.
_DURATION_UNKNOWN = "0"
_DURATION_MISS_TTL_SECONDS = 60



class VideoViewTracker:
    """Считает вердикт по батчу сессий и публикует их в стрим аналитики."""

    def __init__(self, redis: SafeRedis, pool: asyncpg.Pool) -> None:
        self.redis = redis
        self.pool = pool

    async def track(
        self,
        sessions: list[VideoViewSession],
        *,
        user_id: int | None,
        account_id: int | None,
        ip: str | None = None,
        client: dict[str, str] | None = None,
    ) -> dict[str, int]:
        """Принимает батч; возвращает счётчики для лога (не для клиента).

        `user_id` — авторизованный владелец кабинета (компания/специалист/
        админ), `account_id` — мобильный customer. Одновременно задан только
        один: это разные системы аутентификации, см. app/services/oauth.py.
        `ip` — адрес клиента (после ProxyHeadersMiddleware уже реальный): целиком
        нужен только для капа, в событие едет лишь его подсеть.
        `client` — свойства приложения из заголовков (app/utils/client_meta.py):
        версия, платформа, город. Готовым словарём, а не отдельными аргументами
        на каждое поле: платформа и город уезжают в ключ вечного агрегата
        breakdown_daily, и нормализовать их обязан один общий код, иначе
        видео-поток однажды положил бы туда произвольную строку.
        """
        # Время получения пачки на сервере. Едет в событие отдельно от
        # started_at, и разница между ними — один из самых дешёвых сигналов
        # различения живого клиента от скрипта: у живого она размазана (фон,
        # сеть, офлайн-очередь), у скрипта постоянна либо нулевая. Задним
        # числом эта разница не восстанавливается ниоткуда.
        received_ms = int(time.time() * 1000)
        durations = await self._resolve_durations({s.video_post_id for s in sessions})

        plausible = [
            s
            for s in sessions
            if s.video_post_id in durations
            and self._is_plausible(s, durations[s.video_post_id])
        ]
        if not plausible:
            return {"received": len(sessions), "stored": 0, "counted": 0}

        identity = self._identity(plausible, user_id=user_id, account_id=account_id)
        weight = await self._weight(identity, account_id=account_id)

        qualified = [
            s for s in plausible if self._qualifies(s, durations[s.video_post_id])
        ]
        verdicts = await self._apply_limits(
            qualified, identity=identity, ip=ip, weight=weight
        )

        meta = {
            "received_ms": received_ms,
            "subnet": self._subnet(ip),
            **(client or {}),
        }
        events = [
            self._to_fields(
                s, duration_ms=durations[s.video_post_id], identity=identity,
                weight=weight, counted=verdicts.get(s.view_id, False),
                user_id=user_id, account_id=account_id, meta=meta,
            )
            for s in plausible
        ]
        for fields in events:
            await self.redis.xadd(_STREAM, fields, maxlen=_STREAM_MAXLEN)

        counted = sum(1 for v in verdicts.values() if v)
        logger.debug(
            "video views | received=%d stored=%d counted=%d identity=%s weight=%.2f",
            len(sessions), len(events), counted, identity[0], weight,
        )
        return {"received": len(sessions), "stored": len(events), "counted": counted}

    # ------------------------------------------------------------------ #
    # Рубеж 1: длительность и существование видео
    # ------------------------------------------------------------------ #

    async def _resolve_durations(self, video_post_ids: set[int]) -> dict[int, int]:
        """id → длительность в мс по данным БД. Чего нет в словаре — того нет.

        Порог просмотра считается в долях длительности, поэтому длительность —
        не факт о сессии, а свойство ролика, и спрашивается у того, кто им
        владеет. Клиент её больше не присылает вовсе.

        Заодно единственная проверка существования: FK между mydb и БД
        аналитики нет и быть не может (разные базы), так что несуществующий
        (или удалённый, или ещё не готовый) id отсекается здесь — иначе события
        летели бы в analytics на что угодно.

        Фильтра по is_verified/is_active сознательно нет: автор смотрит своё
        видео до модерации, и такие просмотры — часть его статистики.

        Кешируется: у готового видео длительность неизменна, второй раз
        спрашивать БД незачем.
        """
        ids = sorted(video_post_ids)
        cached = await self.redis.mget(*[f"vv:dur:{i}" for i in ids])

        durations: dict[int, int] = {}
        missing: list[int] = []
        for video_id, raw in zip(ids, cached):
            if raw is None:
                missing.append(video_id)
            elif raw != _DURATION_UNKNOWN:
                durations[video_id] = int(raw)
        if not missing:
            return durations

        rows = await self.pool.fetch(
            """
            SELECT id, duration_seconds
            FROM mydb.video_posts
            WHERE id = ANY($1::int[])
              AND status = 'ready'
              AND duration_seconds IS NOT NULL
              AND deleted_at IS NULL
            """,
            missing,
        )
        found = {r["id"]: r["duration_seconds"] * 1000 for r in rows}
        durations.update(found)

        for video_id in missing:
            duration_ms = found.get(video_id)
            if duration_ms is not None:
                await self.redis.set(
                    f"vv:dur:{video_id}", str(duration_ms),
                    ex=settings.VIDEO_VIEW_DURATION_CACHE_SECONDS,
                )
            else:
                logger.warning(
                    "video views | просмотр несуществующего/неготового видео id=%s",
                    video_id,
                )
                await self.redis.set(
                    f"vv:dur:{video_id}", _DURATION_UNKNOWN,
                    ex=_DURATION_MISS_TTL_SECONDS,
                )
        return durations

    # ------------------------------------------------------------------ #
    # Рубеж 2-3: порог и правдоподобие
    # ------------------------------------------------------------------ #

    def _is_plausible(self, s: VideoViewSession, duration_ms: int) -> bool:
        """Внутренне противоречивая сессия отбрасывается целиком.

        Не 400 на весь батч: один кривой элемент из пятидесяти не повод терять
        остальные сорок девять, а клиент с ответом всё равно ничего не сделает.
        """
        if s.watched_ms > (s.loops + 1) * duration_ms * _WATCHED_TOLERANCE:
            return False
        if s.max_position_ms > duration_ms:
            return False
        # Незнакомый source сессию НЕ отбрасывает: он нормализуется до `other`
        # (models/analytics_sources.py). Здесь отсеивается только внутренне
        # противоречивое — то, чего не могло произойти; поверхность, о которой
        # бэкенд ещё не знает, к таким противоречиям не относится.

        age = (datetime.now(UTC) - s.started_at).total_seconds()
        # Будущее — рассинхрон часов или подделка; минута допуска на первое.
        # Слишком старое — хвост офлайн-очереди, досылать статистику неделю
        # спустя незачем.
        return -60 <= age <= settings.VIDEO_VIEW_MAX_AGE_SECONDS

    @staticmethod
    def _qualifies(s: VideoViewSession, duration_ms: int) -> bool:
        """Дотянула ли сессия до порога «это просмотр».

        Для роликов короче VIDEO_VIEW_SHORT_VIDEO_MS порог в 3 секунды — это
        половина и больше, поэтому там правило в долях, иначе секундный ролик
        было бы невозможно досмотреть до «просмотра».
        """
        if duration_ms < settings.VIDEO_VIEW_SHORT_VIDEO_MS:
            return s.watched_ms >= duration_ms * settings.VIDEO_VIEW_SHORT_VIDEO_RATIO
        return s.watched_ms >= settings.VIDEO_VIEW_MIN_WATCHED_MS

    # ------------------------------------------------------------------ #
    # Личность и вес
    # ------------------------------------------------------------------ #

    @staticmethod
    def _identity(
        sessions: list[VideoViewSession], *, user_id: int | None, account_id: int | None
    ) -> tuple[str, str]:
        """Самый дефицитный из доступных идентификаторов зрителя.

        Аккаунт стоит регистрации с подтверждением почты, device_id — ничего
        (генерится приложением, меняется переустановкой). Поэтому device_id НЕ
        подмешивается в ключ авторизованного зрителя: иначе часовой кап
        обнулялся бы сменой UUID при весе 1.0, и залогиненный накрутчик
        получал бы больше анонимного. Различать устройства это не мешает — у
        device_id свой отдельный кап, который проверяется вместе с этим.
        """
        if account_id is not None:
            return "user", f"a{account_id}"
        if user_id is not None:
            return "user", f"u{user_id}"
        # device_id обязателен, так что якорь есть всегда: «аноним без ничего»
        # как отдельный случай больше не существует.
        return "device", f"d{sessions[0].device_id}"

    async def _weight(
        self, identity: tuple[str, str], *, account_id: int | None
    ) -> float:
        identity_type, _ = identity
        if identity_type == "device":
            return settings.VIDEO_VIEW_WEIGHT_DEVICE
        if account_id is not None and not await self._is_mature_account(account_id):
            # Свежая регистрация не добавляет к устройству ничего: иначе
            # накрутка сводится к скрипту, который заводит аккаунты пачкой
            # прямо сейчас.
            return settings.VIDEO_VIEW_WEIGHT_DEVICE
        return settings.VIDEO_VIEW_WEIGHT_USER

    async def _is_mature_account(self, account_id: int) -> bool:
        """Старше ли мобильный аккаунт порога выдержки.

        Результат кешируется в Redis, потому что «зрелый» — состояние
        необратимое: раз перешагнув порог, аккаунт остаётся зрелым навсегда, и
        второй раз спрашивать БД незачем. Незрелость не кешируется — она
        закончится сама.

        Кабинетные пользователи (mydb) проверку не проходят: их регистрация
        модерируется, а автоматом их не заводят.
        """
        cache_key = f"vv:mature:{account_id}"
        if await self.redis.get(cache_key) is not None:
            return True

        row = await self.pool.fetchrow(
            "SELECT created_at FROM customer.oauth_accounts WHERE id = $1",
            account_id,
        )
        if row is None:
            return False
        age_days = (datetime.now(UTC) - row["created_at"]).days
        if age_days < settings.VIDEO_VIEW_MIN_ACCOUNT_AGE_DAYS:
            return False

        await self.redis.set(cache_key, "1", ex=30 * 24 * 3600)
        return True

    # ------------------------------------------------------------------ #
    # Рубеж 4-6: капы и бюджет реального времени
    # ------------------------------------------------------------------ #

    async def _apply_limits(
        self,
        sessions: list[VideoViewSession],
        *,
        identity: tuple[str, str],
        ip: str | None,
        weight: float,
    ) -> dict:
        """Возвращает {view_id: counted} для дотянувших до порога сессий."""
        if not sessions:
            return {}

        _, identity_key = identity
        window = settings.VIDEO_VIEW_CAP_WINDOW_SECONDS

        # Кап по личности и кап по устройству — независимые рубежи, засчитываем
        # только прошедшее оба. У анонима они совпадают (личность и есть
        # устройство) — второй ключ тогда не ставится, иначе он гарантированно
        # проваливал бы сам себя.
        keys: list[str] = []
        spans: list[tuple[int, int]] = []
        for s in sessions:
            start = len(keys)
            keys.append(f"vv:cap:{s.video_post_id}:{identity_key}")
            device_key = f"vv:cap:{s.video_post_id}:d{s.device_id}"
            if device_key != keys[start]:
                keys.append(device_key)
            spans.append((start, len(keys)))

        # Пайплайном, а не по ключу за раз: полсотни round-trip'ов на один
        # HTTP-запрос превратили бы приём аналитики в ожидание сети.
        slots = await self.redis.set_nx_many(keys, ex=window)
        verdicts = {
            s.view_id: all(slots[start:end])
            for s, (start, end) in zip(sessions, spans)
        }

        # Зрелый авторизованный зритель под кап по адресу не подпадает: его
        # личность уже дефицитна и ограничена одним просмотром в час, а адрес
        # он делит с чужим CGNAT, за который не отвечает.
        trusted = weight >= settings.VIDEO_VIEW_WEIGHT_USER
        ip_caps = {} if trusted else await self._ip_caps(ip, sessions)
        for video_id, allowed in ip_caps.items():
            if not allowed:
                for s in sessions:
                    if s.video_post_id == video_id:
                        verdicts[s.view_id] = False

        # Бюджет считается по ВСЕМ дотянувшим сессиям, включая те, что уже
        # срезали капы: время-то зритель потратил, и не учитывать его значило
        # бы оставить лазейку «крути одно видео, накручивай остальные».
        spent = sum(s.watched_ms for s in sessions)
        if not await self._within_time_budget(identity_key, spent):
            return dict.fromkeys(verdicts, False)
        return verdicts

    async def _ip_caps(
        self, ip: str | None, sessions: list[VideoViewSession]
    ) -> dict[int, bool]:
        """video_id → укладывается ли адрес в потолок просмотров этого ролика.

        Считающий кап, а не «один в час», как у личности и устройства: за одним
        адресом сидит целый NAT, и запрет второго просмотра выкосил бы живых
        зрителей. Смысл рубежа другой — не «этот зритель уже смотрел», а «с
        одного адреса не бывает пяти зрителей одного ролика в час». Именно он
        делает ротацию device_id небесплатной: новый UUID обнуляет капы
        личности и устройства, но не адрес.

        Вызывается только для недоверенных зрителей (см. _apply_limits) — иначе
        потолок пришлось бы задирать под CGNAT сотовых операторов, где за одним
        адресом тысячи абонентов, и рубеж потерял бы смысл.

        IP хешируется — он нужен как ключ, а не как значение, и в Redis ему
        лежать незачем. В событие не едет вовсе.
        """
        if not ip:
            return {}

        digest = hashlib.sha256(ip.encode()).hexdigest()[:16]
        window = settings.VIDEO_VIEW_CAP_WINDOW_SECONDS
        limit = settings.VIDEO_VIEW_IP_CAP_PER_VIDEO
        counts = Counter(s.video_post_id for s in sessions)

        items = [
            (f"vv:cap:ip:{video_id}:{digest}", n) for video_id, n in counts.items()
        ]
        totals = await self.redis.incrby_many(items, ex=window)

        # Пачка засчитывается целиком или никак: делить её ровно по границе
        # потолка значило бы объяснять, почему из десяти сессий прошли четыре.
        # Redis недоступен (None) → пропускаем, как и остальные рубежи.
        allowed = {
            video_id: total is None or total <= limit
            for video_id, total in zip(counts, totals)
        }
        for video_id, ok in allowed.items():
            if not ok:
                # WARNING, а не debug: этот рубеж — единственный, который может
                # задеть живой трафик (общий NAT), и его срабатывания должны
                # быть видны в логах, а не только в занизившемся счётчике.
                logger.warning(
                    "video views | кап по адресу: video=%s ip=%s… потолок=%d за %dс",
                    video_id, digest[:6], limit, window,
                )
        return allowed

    async def _within_time_budget(self, identity_key: str, spent_ms: int) -> bool:
        """За окно нельзя посмотреть больше окна (с запасом на рассинхрон).

        Окно фиксированное, а не скользящее: ключ содержит номер окна, поэтому
        всё истечение делает сам Redis, без ZSET и подчисток. Цена — на стыке
        окон бюджет обнуляется, то есть за счёт границы можно провести примерно
        удвоенный час; для порога, отделяющего человека от скрипта, это неважно.
        """
        window = settings.VIDEO_VIEW_TIME_BUDGET_WINDOW_SECONDS
        bucket = int(time.time()) // window
        limit_ms = int(window * 1000 * settings.VIDEO_VIEW_TIME_BUDGET_RATIO)

        total = await self.redis.incrby_with_ttl(
            f"vv:budget:{identity_key}:{bucket}", spent_ms, ex=window * 2
        )
        # Redis недоступен → счётчика нет. Засчитываем: без работающего Redis
        # накрутку всё равно не отловить, а терять статистику живых зрителей
        # ради этого хуже (в отличие от кода подтверждения, где ставка — доступ
        # к аккаунту и правильно закрываться).
        if total is None:
            return True
        if total > limit_ms:
            logger.warning(
                "video views | бюджет времени исчерпан: identity=%s spent=%dms total=%dms",
                identity_key, spent_ms, total,
            )
            return False
        return True

    # ------------------------------------------------------------------ #
    # Сигналы для ретроспективного разбора
    # ------------------------------------------------------------------ #

    @staticmethod
    def _subnet(ip: str | None) -> str | None:
        """Сеть адреса: /24 для IPv4, /48 для IPv6. Мусор → None.

        В событие едет подсеть, а не адрес. Для разбора нужен признак «откуда»,
        по которому можно сгруппировать («восемь десятых просмотров ролика
        пришли из одной сети» — сигнал), а не сам адрес: конкретный зритель для
        аналитики не нужен, а хранить его — заводить персональные данные там,
        где без них обходятся. Полный адрес живёт ровно столько, сколько нужно
        капу, — в виде хеша в ключе Redis.

        Без базы ASN это самое точное доступное приближение оператора; когда
        появится ASN, поле просто заменится на него.
        """
        if not ip:
            return None
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            return None
        prefix = 24 if addr.version == 4 else 48
        return str(ipaddress.ip_network(f"{ip}/{prefix}", strict=False))


    @staticmethod
    def _engagement(s: VideoViewSession, duration_ms: int) -> float:
        """Доля досмотра, min(1, watched_ms/duration_ms).

        Едет отдельным множителем, а не подмешивается в weight: weight — это
        доверие к зрителю, engagement — качество просмотра, и величины
        независимые. Перемножив их до записи, мы бы потеряли возможность
        отличить накрутку (низкое доверие при любом досмотре) от просто
        скучного ролика (высокое доверие при низком досмотре).

        Повторные проходы в расчёт не идут — досмотренность выше единицы не
        бывает, а перезапуски уже учтены в watch time и в loops.
        """
        return round(min(1.0, s.watched_ms / duration_ms), 3)

    # ------------------------------------------------------------------ #

    @staticmethod
    def _to_fields(
        s: VideoViewSession, *, duration_ms: int, identity: tuple[str, str],
        weight: float, counted: bool, user_id: int | None, account_id: int | None,
        meta: dict,
    ) -> dict[str, str]:
        """Плоские строковые поля записи стрима (Redis Streams иначе не умеет).

        Специфика видео едет в attributes JSONB по правилу analytics-схемы:
        отдельные колонки ради одного entity_type перекосили бы таблицу,
        общую для всех сущностей. duration_ms кладётся серверный — тот, по
        которому принято решение, а не тот, что назвал бы клиент.

        `account_id` (мобильный customer) кладётся в attributes, а НЕ в колонку
        user_id: там лежат id из mydb, а это другая последовательность из
        customer.oauth_accounts — в одной колонке они бы склеились в одного
        несуществующего человека и испортили COUNT(DISTINCT).
        """
        identity_type, _ = identity
        # source входит в первичный ключ action_daily, а та живёт вечно —
        # произвольная строка завела бы там по строке на событие.
        source, source_raw = normalize_source(s.source)
        return {
            "event_id": str(s.view_id),
            "entity_id": str(s.video_post_id),
            "action": "video_view",
            "ts": str(int(s.started_at.timestamp() * 1000)),
            "source": source or "",
            "counted": "1" if counted else "0",
            "weight": f"{weight:.3f}",
            "engagement": f"{VideoViewTracker._engagement(s, duration_ms):.3f}",
            "device_id": str(s.device_id),
            **({"user_id": str(user_id)} if user_id is not None else {}),
            "attributes": json.dumps(
                {
                    "watched_ms": s.watched_ms,
                    "max_position_ms": s.max_position_ms,
                    "duration_ms": duration_ms,
                    "loops": s.loops,
                    "completed": s.completed,
                    "anchor_type": identity_type,
                    **({"source_raw": source_raw} if source_raw else {}),
                    **({"account_id": account_id} if account_id is not None else {}),
                    **({"sound_on": s.sound_on} if s.sound_on is not None else {}),
                    # Сигналы для ретроспективного разбора: время получения
                    # пачки, сеть, сборка. Отсутствующие не кладём — пустые
                    # ключи в JSONB только мешают запросам.
                    **{k: v for k, v in meta.items() if v is not None},
                },
                ensure_ascii=False,
            ),
        }
