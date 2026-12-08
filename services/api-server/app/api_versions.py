"""Сборка версий публичного API.

Версионируем на уровне URL-пути (`/api/v1/...`). Роутеры пишутся без версии в
префиксе — версия навешивается здесь, при сборке. Один и тот же роутер можно
подключить в несколько версий: неизменившиеся эндпоинты переиспользуются как
есть, а при breaking-change копируется только конкретный роутер (см. build_v2).

Что НЕ версионируется и подключается в main.py напрямую:
  * internal-роутеры (`/internal`, `/api/internal`) — service-to-service контракты
    с catalog-importer;
  * инфраструктурные ручки уровня приложения (`/api/health`, `/metrics`, статика).
"""

from fastapi import APIRouter

from app.routers import account_slots as account_slots_router
from app.routers import address as address_router
from app.routers import admin as admin_router
from app.routers import admin_activity as admin_activity_router
from app.routers import admin_analytics_accounts as admin_analytics_accounts_router
from app.routers import admin_analytics_live as admin_analytics_live_router
from app.routers import admin_analytics_online as admin_analytics_online_router
from app.routers import admin_app_feedback as admin_app_feedback_router
from app.routers import admin_app_notifications
from app.routers import admin_app_users as admin_app_users_router
from app.routers import admin_app_versions as admin_app_versions_router
from app.routers import admin_articles as admin_articles_router
from app.routers import admin_catalog_attributes as admin_catalog_attributes_router
from app.routers import admin_company_discounts as admin_company_discounts_router
from app.routers import admin_content_gap_export as admin_content_gap_export_router
from app.routers import admin_filter_layer as admin_filter_layer_router
from app.routers import admin_mail as admin_mail_router
from app.routers import admin_master_works as admin_master_works_router
from app.routers import admin_orders as admin_orders_router
from app.routers import admin_payments as admin_payments_router
from app.routers import admin_procurement as admin_procurement_router
from app.routers import admin_projects as admin_projects_router
from app.routers import admin_support as admin_support_router
from app.routers import analytics as analytics_router
from app.routers import app_feedback as app_feedback_router
from app.routers import app_meta as app_meta_router
from app.routers import (
    articles,
    attributes,
    categories,
    cities,
    companies,
    photo_generation,
    product_groups,
    products,
    projects,
    residential_complexes,
    rooms,
    specialists,
    specializations,
    users,
    video_posts,
    visual_search,
)
from app.routers import attribute_normalization as attribute_normalization_router
from app.routers import auth_session as auth_session_router
from app.routers import company_analytics as company_analytics_router
from app.routers import company_discounts as company_discounts_router
from app.routers import company_orders as company_orders_router
from app.routers import company_services as company_services_router
from app.routers import customer_cart as customer_cart_router
from app.routers import customer_orders as customer_orders_router
from app.routers import favorites as favorites_router
from app.routers import imports as imports_router
from app.routers import legal as legal_router
from app.routers import mobile_notifications
from app.routers import notification_settings as notification_settings_router
from app.routers import oauth as oauth_router
from app.routers import onboarding as onboarding_router
from app.routers import payments as payments_router
from app.routers import procurement_company as procurement_company_router
from app.routers import procurement_designer as procurement_designer_router
from app.routers import products_feed as products_feed_router
from app.routers import projects_feed as projects_feed_router
from app.routers import push_subscriptions as push_subscriptions_router
from app.routers import search as search_router
from app.routers import search_multi as search_multi_router
from app.routers import specialist_analytics as specialist_analytics_router
from app.routers import support as support_router
from app.routers import support_ws as support_ws_router
from app.routers import tours as tours_router
from app.routers.projects import attr_type_router


def build_v1() -> APIRouter:
    """Версия 1 публичного API.

    Собирает те же роутеры, что раньше висели напрямую на `/api`, но без этого
    префикса — он задаётся при include в main.py. Подключается дважды: под
    `/api/v1` (зафиксированная версия для мобильного приложения) и под `/api`
    (latest — текущая версия без номера, на неё ходит веб-фронт).
    """
    v1 = APIRouter()

    v1.include_router(app_meta_router.router)
    # Устройства для уведомлений о заказах (/users/me/push-subscriptions) —
    # перед users.router: пути у них буквальные и ничего соседского не
    # перекрывают, а обратный порядок оставлял бы шанс, что общий шаблон
    # /users/{...} соседа перехватит наш.
    v1.include_router(push_subscriptions_router.router)
    # Подсказки об обновлениях сайта (/users/me/tours) — по той же причине
    # перед users.router.
    v1.include_router(tours_router.router)
    v1.include_router(users.router)
    v1.include_router(companies.router)
    # Строго после companies.router: /companies/me/services и
    # /companies/{company_id}/services — добавочные сегменты к его путям.
    v1.include_router(company_services_router.router)
    # Скидка компании (NEC-612): /companies/me/discount — тоже добавочный
    # сегмент к путям companies.router.
    v1.include_router(company_discounts_router.router)
    v1.include_router(visual_search.router, prefix="/visual")
    v1.include_router(categories.router)
    v1.include_router(attributes.router)
    v1.include_router(product_groups.router)
    # Лента товаров — строго ПЕРЕД products.router: его GET /products/{product_ref}
    # разбирает путь как share-код и перехватил бы слово «feed».
    v1.include_router(products_feed_router.router)
    # Общий поиск экрана приложения (POST /search); /search/key и соседи — в search.router.
    v1.include_router(search_multi_router.router)
    v1.include_router(products.router)
    v1.include_router(cities.router)
    v1.include_router(residential_complexes.router)
    v1.include_router(rooms.router)
    v1.include_router(specialists.router)
    v1.include_router(specializations.router)
    # Строго ПЕРЕД projects.router: там есть GET /projects/{project_ref}, и без
    # этого порядка слово «feed» разбиралось бы как share-код проекта.
    v1.include_router(projects_feed_router.router)
    v1.include_router(projects.router)
    v1.include_router(attr_type_router)
    v1.include_router(articles.router)
    v1.include_router(video_posts.router)
    v1.include_router(search_router.router)
    v1.include_router(admin_router.router)
    v1.include_router(admin_app_versions_router.router)
    v1.include_router(admin_articles_router.router)
    v1.include_router(admin_projects_router.router)
    v1.include_router(imports_router.router)
    v1.include_router(favorites_router.router)
    v1.include_router(onboarding_router.router)
    v1.include_router(address_router.router)
    v1.include_router(customer_cart_router.router)
    v1.include_router(customer_orders_router.router)
    v1.include_router(payments_router.router)
    v1.include_router(company_orders_router.router)
    # Строго после companies.router: там уже есть /companies/{company_id}, и
    # добавочные сегменты /analytics/* должны разбираться этим роутером, а не
    # ловиться более общим путём соседа.
    v1.include_router(company_analytics_router.router)
    # Строго после specialists.router по той же причине: там уже есть
    # /specialists/{specialist_ref}, и добавочные сегменты /analytics/* должны
    # разбираться этим роутером, а не ловиться более общим путём соседа.
    v1.include_router(specialist_analytics_router.router)
    v1.include_router(oauth_router.router, prefix="/mobile")
    v1.include_router(mobile_notifications.router)
    v1.include_router(analytics_router.router)
    v1.include_router(photo_generation.router, prefix="/mobile")
    v1.include_router(support_router.router)
    v1.include_router(admin_support_router.router)
    v1.include_router(app_feedback_router.router)
    v1.include_router(admin_app_feedback_router.router)
    v1.include_router(admin_activity_router.router)
    # Заказы всей площадки. Не пересекается с company_orders_router: там
    # /company/orders и компания из сессии, здесь /admin/orders и компания
    # фильтром.
    v1.include_router(admin_orders_router.router)
    # Строго после admin_router: там уже есть /admin/payments/settings, и этот
    # путь должен и дальше доставаться ему, а не разбираться как операция.
    v1.include_router(admin_payments_router.router)
    # Скидка компании от имени админа: компания — из адреса, а не из сессии.
    v1.include_router(admin_company_discounts_router.router)
    v1.include_router(legal_router.router)

    return v1


def build_web() -> APIRouter:
    """Роутеры только для веб-фронта — подключаются под `/api`, но не под `/api/vN`.

    Веб деплоится атомарно с бэком, поэтому фиксированная версия ему не нужна:
    закреплять путь в `/api/v1` имеет смысл только ради установленных сборок
    мобильного приложения, которые не обновятся.

    Сейчас здесь один роутер — живой поток событий аналитики для отладочного
    экрана админки. Ради него механизм не заводили: он появился под video_posts,
    который потом переехал в build_v1 (плеер делается в приложении, а оно ходит
    в версионированный префикс), и какое-то время функция стояла пустой.

    ВАЖНО: роутер здесь не должен дублировать build_v1 — тот включается и под
    `/api/v1`, и под `/api`, так что общий роутер дал бы два одинаковых пути
    под `/api` и задвоение в OpenAPI.
    """
    web = APIRouter()

    # Живой поток событий аналитики — отладочный экран админки
    # (/admin/analytics-live во frontend-next), который опрашивает эту ручку раз
    # в секунду. Веб-специфична по существу: мобильному приложению смотреть на
    # собственный поток событий незачем, а закреплять её в /api/v1 значило бы
    # обещать стабильность формата отладочному инструменту.
    web.include_router(admin_analytics_live_router.router)

    # Аудитория приложения — экран /admin/app-audience. Тоже веб-специфична и
    # тоже не в /api/v1: приложению незачем знать, сколько людей в нём сидит, а
    # формат отчёта будет меняться вместе с экраном.
    web.include_router(admin_analytics_online_router.router)

    # Мобильные аккаунты — вторая половина того же экрана: регистрации и
    # входы по customer.*, которые видит только api-server.
    web.include_router(admin_analytics_accounts_router.router)

    # Экран «Пользователи»: аккаунты приложения, их генерации и начисление
    # генераций сотрудникам. Приложению не нужен, поэтому не в /api/v1.
    web.include_router(admin_app_users_router.router)
    web.include_router(photo_generation.admin_history_router)
    web.include_router(admin_app_notifications.router)

    # Живой чат техподдержки. Веб-специфичен так же, как и соседи: сам чат
    # сейчас только на сайте, а фиксировать эфемерный канал в /api/v1 значило
    # бы обещать приложению контракт, которого у него пока нет.
    web.include_router(support_ws_router.router)

    # Дерево категорий со спецификацией характеристик — экран
    # /admin/catalog-attributes. Веб-специфична: приложение получает готовый
    # конфиг фильтров из /categories/{id}/filters, а редактирование
    # спецификации ему не нужно вовсе. Формат будет меняться вместе с экраном,
    # и обещать его установленным сборкам незачем.
    web.include_router(admin_catalog_attributes_router.router)
    web.include_router(attribute_normalization_router.admin_router)

    # Словарь работ мастеров — экран /admin/master-works. Веб-специфичен по той
    # же причине: приложение получает работы готовыми в карточке мастера, а
    # разбор формулировок ему не нужен.
    web.include_router(admin_master_works_router.router)

    # Проверка сессии без 401 для страницы входа. Только под /api: refresh-кука
    # стоит на path=/api/auth, и под /api/v1/auth браузер её не принесёт.
    web.include_router(auth_session_router.router)

    # Запомненные аккаунты браузера и переключение между ними (NEC-584). Там
    # же и по той же причине: кука `account_slots` стоит на path=/api/auth.
    web.include_router(account_slots_router.router)

    # Комплектация, сторона дизайнера (NEC-616). Кабинет сайта: приложению эти
    # заявки не нужны, а контракт ещё будет меняться вместе с экранами.
    web.include_router(procurement_designer_router.router)
    # Префиксы не пересекаются (/procurement/company/... против /procurement/projects|requests|offers),
    # поэтому порядок двух роутеров комплектации не важен.
    web.include_router(procurement_company_router.router)
    # Комплектация в админке: все проекты и заявки, только чтение.
    web.include_router(admin_procurement_router.router)
    web.include_router(admin_mail_router.router)
    web.include_router(admin_content_gap_export_router.router)
    web.include_router(admin_filter_layer_router.router)

    # Матрица уведомлений аккаунта. Кабинет сайта. Пути /users/me/notification-settings
    # не ловятся users.router: его /users/{user_id} односегментный.
    web.include_router(notification_settings_router.router)

    return web
