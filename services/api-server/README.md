# 🏗️ BuildShop API Server

![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-0.109.0-009688)
![AsyncPG](https://img.shields.io/badge/AsyncPG-0.29.0-2e7d32)
![License](https://img.shields.io/badge/license-MIT-green)
![Status](https://img.shields.io/badge/Design-Premium-purple)

**BuildShop API Server** — это высокопроизводительный бэкенд для платформы электронной коммерции строительных материалов и дизайна интерьера. Сервис построен на современном стеке технологий, обеспечивающем скорость, надежность и масштабируемость.

---

## ✨ Ключевые Возможности

*   **🚀 Высокая производительность**: Полностью асинхронная архитектура на базе FastAPI и asyncpg.
*   **🛒 E-commerce Core**: Управление товарами, категориями, атрибутами и компаниями.
*   **🛡️ Безопасность**: JWT-аутентификация, ролевая модель доступа (Admin, Company, User).
*   **🔍 Умный Поиск**: Интеграция с сервисом визуального поиска (Visual Search) на базе AI.
*   **🌍 Локализация**: Подробные сообщения об ошибках на русском языке.
*   **🧩 Модульность**: Четкое разделение ответственности (CRUD, Routers, Models).
*   **🧪 Надежность**: Покрытие тестами (pytest) и строгая типизация.

## 🛠️ Технологический Стек

*   **Web Framework**: [FastAPI](https://fastapi.tiangolo.com/)
*   **Database**: PostgreSQL
*   **Driver**: [asyncpg](https://github.com/MagicStack/asyncpg) — один из самых быстрых драйверов для PG.
*   **Validation**: [Pydantic v2](https://docs.pydantic.dev/)
*   **Testing**: pytest, pytest-asyncio
*   **Package Manager**: uv

## 🚀 Быстрый Старт

### Предварительные требования
*   Python 3.11+
*   PostgreSQL
*   [uv](https://github.com/astral-sh/uv) (рекомендуется) или pip

### Установка

1.  **Клонируйте репозиторий:**
    ```bash
    git clone <repo-url>
    cd services/api-server
    ```

2.  **Установите зависимости:**
    ```bash
    uv sync
    # или
    pip install -r requirements.txt
    ```

3.  **Настройка окружения:**
    Создайте файл `.env` в корне `api-server` и добавьте необходимые переменные:
    ```env
    DATABASE_URL=postgresql://user:password@localhost:5432/buildshop
    JWT_SECRET_KEY=your_super_secret_key
    ADMIN_TOKEN=your_admin_token
    # Другие настройки...
    ```

4.  **Запуск Базы Данных:**
    Убедитесь, что PostgreSQL запущен и схема данных инициализирована.

### Запуск сервера

Для разработки (с горячей перезагрузкой):
```bash
uv run uvicorn api_server.main:app --reload
```

Сервер будет доступен по адресу: `http://127.0.0.1:8000`

## 📚 Документация API

После запуска сервера, интерактивная документация доступна по адресам:
*   Swagger UI: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)
*   ReDoc: [http://127.0.0.1:8000/redoc](http://127.0.0.1:8000/redoc)

Тематическая документация:

*   [Управление версиями мобильного приложения](APP_VERSIONS_API.md)

## Импорт каталога товаров

Импорт товаров через файл предназначен для компаний, которые ведут каталог в
Excel, ERP, CRM или другой внешней системе и могут считать файл источником
истины.

Если при применении импорта включен `delete_missing=true`, файл считается полным
снимком каталога компании. Все товары компании, которых нет в загруженном файле,
удаляются с сайта. Этот режим не предназначен для частичных Excel-правок.

Если компания добавляла товары вручную на сайте и хочет дальше менять их через
Excel, сначала нужно выгрузить текущий каталог с сайта, изменить выгруженный
файл и загрузить его обратно. Для частичных загрузок нужно использовать
`delete_missing=false`.

## 🧪 Тестирование

Проект покрыт unit и интеграционными тестами. Для запуска используйте:

```bash
uv run pytest tests/ -v
```

## 📂 Структура Проекта

```
api_server/
├── api_server/
│   ├── crud/           # Логика работы с БД
│   ├── models/         # Pydantic модели
│   ├── routers/        # API эндпоинты
│   ├── utils/          # Утилиты (JWT, Security, Logging)
│   ├── database.py     # Подключение к БД
│   ├── exceptions.py   # Кастомные исключения
│   └── main.py         # Точка входа
├── tests/              # Тесты
├── .env.example        # Пример переменных окружения
└── pyproject.toml      # Зависимости и настройки проекта
```

---
Made with ❤️ by BuildShop Team
