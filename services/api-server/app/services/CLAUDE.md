# Сервисы — где искать детали

Слои строгие: Router → Service → Repository. Репозитории не импортируют сервисы, роутеры
не вызывают репозитории напрямую. Общие правила и карта домена — в
`services/api-server/CLAUDE.md`; здесь только указатели на подробные файлы, чтобы их не
пришлось искать.

- **Лента товаров и проектов** — `services/feed/CLAUDE.md` (движок, ранжирование,
  пул кандидатов, каталог в памяти процесса, снапшоты и курсоры).
- **Экран поиска и мозаика товаров** — `services/search_multi/CLAUDE.md`,
  `services/product_search/CLAUDE.md`.
- **Индексация в Typesense** — `app/typesense/CLAUDE.md` (запросы индексации, видимость,
  пресеты, `room_rank_*`).
- **Категории, папки поставщика, слияния и откаты, раскладка по полкам, экспорт каталога** —
  `docs/catalog-categories-internals.md`. Читать до правок в `categories.py`,
  `import_categories.py`, `category_placement.py`, `category_suggestions.py`,
  `catalog_export.py`.
- Контракты для мобильной и веб-команды — `docs/*.md`, дизайн-документы — `docs/plans/`.
