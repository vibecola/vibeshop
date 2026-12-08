-- Резолвинг категорий при импорте переехал в сервис catalog-importer
-- (локальная таблица category_mappings, per-company, по нормализованному пути).
-- Серверный эндпоинт /internal/import/categories/resolve-batch и репозиторий
-- category_aliases не используются: таблица пустая в проде.
DROP TABLE IF EXISTS mydb.category_aliases;
