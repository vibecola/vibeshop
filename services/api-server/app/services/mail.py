"""
Почтовый сервис: рендер HTML-шаблонов (Jinja2) и отправка писем.

Шаблоны лежат в app/templates/email/ — base.html (общий каркас) плюс
по одному шаблону на каждый тип письма (наследуют base.html).

Каждое письмо — отдельная функция send_*(), которая собирает контекст,
рендерит шаблон и зовёт транспорт app.clients.smtp.send_email.

Письма обычно отправляются fire-and-forget, чтобы не блокировать запрос:

    import asyncio
    from app.services import mail

    asyncio.create_task(mail.send_password_reset(email, reset_url))
"""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from jinja2 import Environment, FileSystemLoader, select_autoescape

from app.clients.smtp import send_email
from app.config import settings
from app.utils.logging import get_logger
from app.utils.order_number import order_number

logger = get_logger("services.mail")

_TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates" / "email"

# Тот же пояс, в котором кабинет и аналитика режут сутки: письмо о заказе,
# пришедшем в 23:40 по Москве, не должно быть датировано вчерашним днём.
_TZ = ZoneInfo("Europe/Moscow")

_MONTHS_GEN = (
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
)


def _to_decimal(value) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def money(value) -> str:
    """1234567.5 → «1 234 567,50 ₽». Пустое значение → «не указано»."""
    amount = _to_decimal(value)
    if amount is None:
        return "не указано"
    whole, _, frac = f"{amount:.2f}".partition(".")
    negative = whole.startswith("-")
    digits = whole.lstrip("-")
    groups = []
    while digits:
        groups.insert(0, digits[-3:])
        digits = digits[:-3]
    # Неразрывные пробелы — иначе почтовик переносит сумму по разрядам.
    grouped = " ".join(groups) or "0"
    return f"{'-' if negative else ''}{grouped},{frac} ₽"


def qty(value) -> str:
    """2.000 → «2», 1.500 → «1,5» — хвостовые нули в письме только мешают."""
    amount = _to_decimal(value)
    if amount is None:
        return "не указано"
    normalized = amount.normalize()
    if normalized == normalized.to_integral_value():
        normalized = normalized.quantize(Decimal(1))
    return f"{normalized:f}".replace(".", ",")


def ru_date(value: date | None) -> str:
    """date(2026, 8, 14) → «14 августа 2026»."""
    if value is None:
        return "не указано"
    return f"{value.day} {_MONTHS_GEN[value.month - 1]} {value.year}"


def moscow_datetime(value: datetime | None) -> str:
    """2026-08-09T11:32Z → «9 августа, 14:32»."""
    if value is None:
        return "не указано"
    local = value.astimezone(_TZ) if value.tzinfo else value.replace(tzinfo=_TZ)
    return f"{local.day} {_MONTHS_GEN[local.month - 1]}, {local:%H:%M}"


@lru_cache(maxsize=1)
def _env() -> Environment:
    """Ленивая инициализация Jinja2-окружения (один раз на процесс)."""
    env = Environment(
        loader=FileSystemLoader(str(_TEMPLATES_DIR)),
        autoescape=select_autoescape(["html", "xml"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["money"] = money
    env.filters["qty"] = qty
    env.filters["moscow_datetime"] = moscow_datetime
    env.filters["ru_date"] = ru_date
    return env


def render(template_name: str, **context) -> str:
    """Рендерит HTML-шаблон письма с общим контекстом (site_url, brand)."""
    base_context = {
        "site_url": settings.SITE_URL,
        "brand": settings.SMTP_FROM_NAME,
    }
    base_context.update(context)
    return _env().get_template(template_name).render(**base_context)


# ---------------------------------------------------------------------------
# Конкретные письма
# ---------------------------------------------------------------------------

async def send_password_reset(to: str, reset_url: str) -> None:
    """Письмо со ссылкой для сброса пароля."""
    html = render("password_reset.html", reset_url=reset_url)
    await send_email(
        to=to,
        subject="Сброс пароля — Благоустрой",
        html=html,
        text=(
            "Вы запросили сброс пароля.\n"
            f"Перейдите по ссылке, чтобы задать новый пароль: {reset_url}\n\n"
            "Если вы не запрашивали сброс — просто проигнорируйте это письмо."
        ),
    )


async def send_magic_login_code(to: str, code: str, ttl_minutes: int = 15) -> None:
    """Письмо с 6-значным кодом для входа по email (passwordless)."""
    html = render("magic_login.html", code=code, ttl_minutes=ttl_minutes)
    await send_email(
        to=to,
        subject="Вход в Благоустрой",
        html=html,
        text=(
            "Вы запросили вход в приложение Благоустрой.\n"
            f"Код для входа: {code}\n\n"
            f"Код действует {ttl_minutes} минут и сработает только один раз.\n"
            "Если вы не запрашивали вход — просто проигнорируйте это письмо."
        ),
    )


async def send_email_change_code(
    to: str,
    code: str,
    ttl_minutes: int = 15,
    current_email: str | None = None,
    new_email: str | None = None,
) -> None:
    """Письмо с 6-значным кодом подтверждения смены почты.

    Отправляется на НОВЫЙ адрес — сам факт получения кода подтверждает,
    что пользователь владеет этой почтой. Если переданы current_email и
    new_email, в письме показывается блок «текущий → новый адрес».
    """
    html = render(
        "email_change_code.html",
        code=code,
        ttl_minutes=ttl_minutes,
        current_email=current_email,
        new_email=new_email,
    )
    await send_email(
        to=to,
        subject="Код подтверждения смены почты — Благоустрой",
        html=html,
        text=(
            f"Код подтверждения смены почты: {code}\n"
            f"Код действует {ttl_minutes} минут.\n\n"
            "Если вы не запрашивали смену почты — просто проигнорируйте это письмо."
        ),
    )


async def send_email_confirm(to: str, code: str, ttl_minutes: int = 15) -> None:
    """Письмо с 6-значным кодом подтверждения e-mail при регистрации.

    Отправляется на указанный при регистрации адрес — ввод кода на сайте
    подтверждает, что пользователь владеет этой почтой.
    """
    html = render("email_confirm.html", code=code, ttl_minutes=ttl_minutes)
    await send_email(
        to=to,
        subject="Подтверждение e-mail — Благоустрой",
        html=html,
        text=(
            f"Код подтверждения e-mail: {code}\n"
            f"Код действует {ttl_minutes} минут.\n\n"
            "Если вы не регистрировались на сайте — просто проигнорируйте это письмо."
        ),
    )


_ORDER_TYPE_LABELS = {"delivery": "Доставка", "pickup": "Самовывоз"}


async def send_company_new_order(order: dict) -> None:
    """Уведомление компании о новом заказе — с полным составом заказа.

    `order` — строка `OrdersRepository.get_order_notification`. Письмо
    транзакционное: одна задача — чтобы менеджер увидел состав и открыл заказ
    в кабинете, куда ведёт единственная кнопка.

    Телефона покупателя в письме нет намеренно: почтовый ящик компании живёт
    вне нашего контроля (пересылки, общий доступ, чужие устройства), а сам
    ящик мы не выбираем — это адрес входа владельца. Контакт покупателя
    остаётся за авторизацией кабинета, письмо только сообщает, что заказ есть.
    """
    to = (order.get("recipient_email") or "").strip()
    if not to:
        logger.warning(
            "Письмо о новом заказе не отправлено — у компании нет e-mail | "
            f"order_id={order.get('id')} company_id={order.get('company_id')}"
        )
        return

    items = list(order.get("items") or [])
    order_id = order["id"]
    # Человеку — номер заказа у компании (№1 у первого заказа новичка), а не
    # сквозной orders.id: по нему видно только, сколько заказов оформили все
    # остальные. Ссылка ниже по-прежнему адресует заказ по id.
    number = order_number(order)
    total = money(order.get("total_amount"))
    # Диплинк на конкретный заказ: кабинет читает ?order=<id> и сразу открывает
    # карточку. Параметр, а не путь — /orders это одностраничный экран
    # «список + деталь», отдельного маршрута на заказ у него нет.
    orders_url = f"{settings.SITE_URL}/orders?order={order_id}"
    # Ссылка на выключатель прямо в письме: без неё единственным способом
    # остаться в тишине будет фильтр в почтовике, то есть жалоба на спам.
    # Настройка живёт в аккаунте («Уведомления на почту»), а не в профиле
    # компании: профиль — карточка для клиентов, а «куда мне писать» — аккаунт.
    settings_url = f"{settings.SITE_URL}/account"

    # Все позиции заказа делят одну скидку, процент берём с первой, получившей её.
    promo_percent = next((it["promo_percent"] for it in items if it.get("promo_percent")), None)
    promo_line = None
    if order.get("promo_discount") and promo_percent:
        code = order.get("promo_code") or "БЛАГО"
        promo_line = f"Промокод {code} −{qty(promo_percent)}%: −{money(order['promo_discount'])}"

    html = render(
        "company_new_order.html",
        order=order,
        items=items,
        promo_line=promo_line,
        items_count=len(items),
        type_label=_ORDER_TYPE_LABELS.get(order.get("type"), order.get("type") or "не указан"),
        order_number=number,
        orders_url=orders_url,
        settings_url=settings_url,
    )

    text_items = "\n".join(
        f"• {item.get('name') or 'Товар'}: "
        f"{qty(item.get('quantity'))} {item.get('unit') or 'шт'} × {money(item.get('unit_price'))} "
        f"= {money(item.get('line_total'))}"
        for item in items
    )
    await send_email(
        to=to,
        subject=f"Новый заказ {number} на {total}",
        html=html,
        text=(
            f"Новый заказ {number} от {moscow_datetime(order.get('created_at'))}\n"
            f"Сумма: {total} · {_ORDER_TYPE_LABELS.get(order.get('type'), 'не указан')}\n\n"
            f"Покупатель: {order.get('customer_name') or 'не указан'}\n"
            + (f"Адрес доставки: {order['delivery_address']}\n" if order.get("delivery_address") else "")
            + (f"Комментарий: {order['customer_comment']}\n" if order.get("customer_comment") else "")
            + f"\nСостав заказа ({len(items)}):\n{text_items}\n\n"
            + (f"{promo_line}\n" if promo_line else "")
            + f"Итого: {total}\n\n"
            f"Заказ ждёт звонка менеджера. Телефон покупателя открывается в кабинете: {orders_url}\n"
            f"Отключить письма о новых заказах: {settings_url}"
        ),
    )


_TICKET_KIND_LABELS = {
    "company": "Компания",
    "expert": "Эксперт",
    "master": "Мастер",
    "admin": "Администратор",
    "user": "Пользователь",
}


async def send_admin_new_ticket(*, ticket: dict, author_name: str, author_kind: str) -> None:
    """Уведомление команды поддержки о новом тикете — каждому из settings.support_admin_email_list.

    Получатели — secrets/support_admin_emails.txt (или SUPPORT_ADMIN_EMAILS_FILE),
    адреса через запятую. Отдельный send_email на каждого (а не один `to` со
    списком через запятую), чтобы получатели не видели адреса друг друга и
    сбой у одного не блокировал письмо другому.
    """
    recipients = settings.support_admin_email_list
    if not recipients:
        logger.warning(
            f"Письмо о новом тикете не отправлено — не настроен SUPPORT_ADMIN_EMAILS | "
            f"ticket_id={ticket.get('id')}"
        )
        return

    ticket_id = ticket["id"]
    ticket_url = f"{settings.SITE_URL}/admin/support?ticket={ticket_id}"
    kind_label = _TICKET_KIND_LABELS.get(author_kind, "Пользователь")

    html = render(
        "admin_new_ticket.html",
        ticket=ticket,
        author_name=author_name,
        author_kind=author_kind,
        ticket_url=ticket_url,
    )
    text = (
        f"Новый тикет №{ticket_id} от {moscow_datetime(ticket.get('created_at'))}\n"
        f"{kind_label}: {author_name}\n"
        f"Тема: {ticket['title']}\n"
        f"\nОткрыть: {ticket_url}"
    )

    for to in recipients:
        try:
            await send_email(
                to=to,
                subject=f"Новый тикет №{ticket_id}: {ticket['title']}",
                html=html,
                text=text,
            )
        except Exception as exc:
            logger.error(
                f"Не удалось отправить письмо о новом тикете | to={to} "
                f"ticket_id={ticket_id} error={exc}"
            )


_PLATFORM_LABELS = {"ios": "iOS", "android": "Android", "web": "Веб"}

# Сколько текста жалобы уезжает в письмо. Форма принимает 5000 символов, и
# целиком они превратили бы письмо в простыню; 1200 хватает, чтобы понять суть
# и решить, кто разбирает.
_FEEDBACK_PREVIEW_LEN = 1200


def _feedback_tech_lines(feedback: dict) -> list[tuple[str, str]]:
    """Технические данные обращения парами «подпись — значение».

    Пустые поля выбрасываются, а не показываются как «не указано»: старая
    сборка их не шлёт, и строка «Устройство: не указано» только занимает место.
    Одна функция на HTML и на текстовую часть, чтобы они не разъехались.
    """
    platform = feedback.get("platform")
    values = [
        ("Платформа", _PLATFORM_LABELS.get(platform, platform)),
        ("Версия ОС", feedback.get("os_version")),
        ("Версия приложения", feedback.get("app_version")),
        ("Сборка", feedback.get("build_number")),
        ("Устройство", feedback.get("device_model")),
        ("Аккаунт", feedback.get("account_id")),
        ("device_id", feedback.get("device_id")),
        ("Город", feedback.get("city_id")),
    ]
    return [(label, str(value)) for label, value in values if value not in (None, "")]


async def send_admin_app_feedback(*, feedback: dict, media: list[dict] | None = None) -> None:
    """Уведомление команды поддержки о проблеме из мобильного приложения.

    Получатели те же, что у тикетов (`SUPPORT_ADMIN_EMAILS`) — это одна и та же
    команда, и второй список адресов означал бы, что о части обращений кто-то
    не узнает. Отдельный `send_email` на каждого: получатели не видят адреса
    друг друга, и сбой у одного не блокирует письмо другому.

    В отличие от письма о тикете, текст обращения В ПИСЬМЕ ЕСТЬ. У тикета есть
    тема, и её достаточно, чтобы решить, кто берёт; здесь темы нет вовсе — без
    текста письмо сообщало бы ровно то, что обращение существует. Разбирают их
    пачкой, и решение «беру / не беру» должно приниматься в почте, не открывая
    браузер: поэтому в письме и текст, и техданные, и ссылки на скриншоты.

    Главное действие письма — ответить человеку, а не открыть админку: кнопкой
    стоит `mailto:`, а ссылка на `/admin/app-feedback` идёт второй строкой и
    нужна ровно для одного — закрыть обращение.
    """
    recipients = settings.support_admin_email_list
    feedback_id = feedback.get("id")
    if not recipients:
        logger.warning(
            f"Письмо об обращении из приложения не отправлено — не настроен "
            f"SUPPORT_ADMIN_EMAILS | feedback_id={feedback_id}"
        )
        return

    body = (feedback.get("body") or "").strip()
    preview = body[:_FEEDBACK_PREVIEW_LEN]
    ellipsis = "…" if len(body) > _FEEDBACK_PREVIEW_LEN else ""
    reply_to = feedback.get("email")
    tech = _feedback_tech_lines(feedback)
    photos = [item.get("url") for item in (media or []) if item.get("url")]

    html = render(
        "admin_app_feedback.html",
        feedback=feedback,
        preview=preview,
        ellipsis=ellipsis,
        reply_to=reply_to,
        tech=tech,
        photos=photos,
        platform_label=_PLATFORM_LABELS.get(feedback.get("platform"), "Мобильное приложение"),
        # Адрес списка, а не карточки: карточки у обращения нет — список и есть
        # экран, обращения на нём разбирают подряд.
        admin_url=f"{settings.SITE_URL}/admin/app-feedback",
    )

    tech_text = "\n".join(f"{label}: {value}" for label, value in tech) or "Техданные не переданы"
    photos_text = ("Скриншоты:\n" + "\n".join(photos)) if photos else "Скриншотов нет"
    text = (
        f"Проблема из приложения №{feedback_id} "
        f"от {moscow_datetime(feedback.get('created_at'))}\n"
        f"Ответить: {reply_to or 'почты нет — ответить нечем'}\n\n"
        f"{preview}{ellipsis}\n\n"
        f"{tech_text}\n\n"
        f"{photos_text}\n\n"
        f"Отметить решённым: {settings.SITE_URL}/admin/app-feedback"
    )

    # Тема с началом жалобы: разбирают их пачкой, и «Проблема из приложения
    # №128» в списке входящих не даёт выбрать, что открыть первым.
    subject_tail = " ".join(body.split())[:60] or "без описания"

    for to in recipients:
        try:
            await send_email(
                to=to,
                subject=f"Проблема из приложения №{feedback_id}: {subject_tail}",
                html=html,
                text=text,
            )
        except Exception as exc:
            logger.error(
                f"Не удалось отправить письмо об обращении из приложения | to={to} "
                f"feedback_id={feedback_id} error={exc}"
            )


async def send_welcome(to: str, name: str | None = None) -> None:
    """Приветственное письмо после регистрации."""
    html = render("welcome.html", name=name)
    greeting = f"Здравствуйте, {name}!" if name else "Здравствуйте!"
    await send_email(
        to=to,
        subject="Добро пожаловать в Благоустрой",
        html=html,
        text=f"{greeting}\nСпасибо за регистрацию на {settings.SITE_URL}.",
    )


# ---------------------------------------------------------------------------
# Комплектация (NEC-618). Телефонов заказчика и названия проекта в письмах нет:
# ящик компании вне нашего контроля, контакты остаются за авторизацией кабинета.
# ---------------------------------------------------------------------------

def _settings_url() -> str:
    """Где отключить письма: настройки аккаунта, общие у обоих кабинетов."""
    return f"{settings.SITE_URL}/account"


def ru_new_requests_phrase(count: int) -> str:
    """«2 новые заявки», «5 новых заявок», «21 новая заявка»."""
    mod100 = count % 100
    mod10 = count % 10
    if 11 <= mod100 <= 14:
        return f"{count} новых заявок"
    if mod10 == 1:
        return f"{count} новая заявка"
    if 2 <= mod10 <= 4:
        return f"{count} новые заявки"
    return f"{count} новых заявок"


def _request_details(budget_kopecks: int | None, deadline: date | None, city_name: str | None) -> str:
    budget_text = money(Decimal(budget_kopecks) / 100) if budget_kopecks else ""
    deadline_text = ru_date(deadline) if deadline else ""
    return " · ".join(
        part
        for part in (
            f"бюджет {budget_text}" if budget_text else "",
            f"срок {deadline_text}" if deadline_text else "",
            city_name or "",
        )
        if part
    )


async def send_procurement_new_request(
    *,
    to: str,
    request_text: str,
    budget_kopecks: int | None,
    deadline: date | None,
    city_name: str | None,
    request_id: int,
) -> str | None:
    """Письмо компании об одной заявке. Message-ID связывает отказ доставки с рассылкой."""
    url = f"{settings.SITE_URL}/procurement/{request_id}?from=email"
    budget_text = money(Decimal(budget_kopecks) / 100) if budget_kopecks else ""
    deadline_text = ru_date(deadline) if deadline else ""
    settings_url = _settings_url()
    summary = " ".join(request_text.split())[:100]
    subject = f"Новая заявка на товары: {summary}"
    headline = "Дизайнер ищет товары из вашего каталога"
    html = render(
        "procurement_new_request.html",
        headline=headline,
        request_text=request_text,
        budget_text=budget_text,
        deadline_text=deadline_text,
        city_name=city_name,
        url=url,
        settings_url=settings_url,
    )
    details = _request_details(budget_kopecks, deadline, city_name)
    return await send_email(
        to=to,
        subject=subject,
        html=html,
        text=(
            f"{headline}\n\n{request_text}\n"
            + (f"\n{details[0].upper()}{details[1:]}\n" if details else "")
            + "\nПредложите товары из своего каталога или добавьте товар вручную. "
            "Укажите цену и условия поставки.\n\n"
            f"Предложить товары: {url}\n\n"
            f"Отключить письма о заявках дизайнеров: {settings_url}\n"
        ),
    )


async def send_procurement_new_requests(*, to: str, requests: list[dict]) -> str | None:
    """Одно сводное письмо компании о нескольких заявках из одного проекта/пачки."""
    if len(requests) == 1:
        row = requests[0]
        return await send_procurement_new_request(
            to=to,
            request_text=row["text"],
            budget_kopecks=row.get("budget_kopecks"),
            deadline=row.get("deadline"),
            city_name=row.get("city_name"),
            request_id=row["id"],
        )

    url = f"{settings.SITE_URL}/procurement?from=email"
    settings_url = _settings_url()
    phrase = ru_new_requests_phrase(len(requests))
    subject = f"{phrase} на товары"
    headline = f"{phrase} на товары"

    budgets = {r.get("budget_kopecks") for r in requests}
    deadlines = {r.get("deadline") for r in requests}
    cities = {r.get("city_name") for r in requests}
    shared_budget = next(iter(budgets)) if len(budgets) == 1 else None
    shared_deadline = next(iter(deadlines)) if len(deadlines) == 1 else None
    shared_city = next(iter(cities)) if len(cities) == 1 else None

    shared_raw = _request_details(shared_budget, shared_deadline, shared_city)
    shared_details = f"{shared_raw[0].upper()}{shared_raw[1:]}" if shared_raw else ""

    items = []
    text_lines = []
    for row in requests:
        meta = _request_details(
            None if len(budgets) == 1 else row.get("budget_kopecks"),
            None if len(deadlines) == 1 else row.get("deadline"),
            None if len(cities) == 1 else row.get("city_name"),
        )
        items.append({"text": row["text"], "meta": meta})
        text_lines.append(f"• {row['text']}" + (f" ({meta})" if meta else ""))

    html = render(
        "procurement_new_requests.html",
        headline=headline,
        items=items,
        shared_details=shared_details,
        url=url,
        settings_url=settings_url,
    )
    return await send_email(
        to=to,
        subject=subject,
        html=html,
        text=(
            f"{headline}\n\n"
            + "Дизайнер ищет товары из вашего каталога по нескольким позициям:\n\n"
            + "\n".join(text_lines)
            + "\n"
            + (f"\n{shared_details}\n" if shared_details else "")
            + "\nПредложите товары из своего каталога или добавьте товар вручную. "
            "Укажите цену и условия поставки.\n\n"
            f"Посмотреть заявки: {url}\n\n"
            f"Отключить письма о заявках дизайнеров: {settings_url}\n"
        ),
    )


async def send_procurement_new_offer(
    *, to: str, project_title: str, company_name: str, project_id: int, extended: bool = False
) -> None:
    """Дизайнеру: компания ответила на его проект или (`extended`) дополнила свой ответ товарами."""
    url = f"{settings.SITE_URL}/expert/procurement/{project_id}"
    settings_url = _settings_url()
    action = "дополнила предложение" if extended else "прислала предложение"
    html = render(
        "procurement_new_offer.html",
        project_title=project_title,
        company_name=company_name,
        action=action,
        extended=extended,
        url=url,
        settings_url=settings_url,
    )
    await send_email(
        to=to,
        subject=f"«{company_name}» {action} по проекту «{project_title}»",
        html=html,
        text=(
            f"Компания «{company_name}» {action} по проекту «{project_title}»: "
            + ("в нём появились новые товары.\n\n" if extended else "товары, цены и условия.\n\n")
            + f"Посмотреть предложения: {url}\n\n"
            f"Отключить письма о предложениях: {settings_url}\n"
        ),
    )


async def send_procurement_won(
    *,
    to: str,
    designer_name: str | None,
    request_id: int,
    request_text: str,
    company_id: int,
    budget_kopecks: int | None = None,
    deadline: date | None = None,
    city_name: str | None = None,
) -> None:
    """Компании: дизайнер выбрал её предложение."""
    url = f"{settings.SITE_URL}/procurement/{request_id}?from=email&company={company_id}"
    settings_url = _settings_url()
    summary = " ".join(request_text.split())[:100]
    details = [
        detail
        for detail in (
            f"Город: {city_name}" if city_name else "",
            f"Бюджет: {money(Decimal(budget_kopecks) / 100)}" if budget_kopecks is not None else "",
            f"Срок: {ru_date(deadline)}" if deadline else "",
        )
        if detail
    ]
    html = render(
        "procurement_won.html",
        designer_name=designer_name,
        request_id=request_id,
        request_text=request_text,
        details=details,
        url=url,
        settings_url=settings_url,
    )
    who = f"Дизайнер {designer_name}" if designer_name else "Дизайнер"
    details_text = "\n".join(details)
    await send_email(
        to=to,
        subject=f"Дизайнер выбрал ваше предложение: {summary}",
        html=html,
        text=(
            f"{who} выбрал ваше предложение.\n\n"
            f"Заявка №{request_id}\n{request_text}\n"
            + (f"\n{details_text}\n" if details_text else "")
            + "\nОткройте заявку, чтобы связаться с дизайнером и согласовать поставку.\n\n"
            f"Открыть заявку: {url}\n\n"
            f"Отключить письма о выбранных предложениях: {settings_url}\n"
        ),
    )
