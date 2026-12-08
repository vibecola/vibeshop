# Загрузка фото товаров в MediaBucket

Скрипт `upload_images_to_mediabucket.py` загружает фото товаров из локальной папки в MediaBucket и обновляет ссылки в БД.

## Структура папок

```
Для Благоустройства/
├── Коллекция1/        ← папка (любое имя)
│   ├── SKU001.jpg     ← SKU товара
│   ├── SKU002.jpg     ← SKU товара
│   ├── i1.jpg         ← игнорируется
│   └── i2.jpg         ← игнорируется
├── Коллекция2/
│   └── ...
└── ...
```

## Использование

### Обязательно укажите company_id

Товары ищутся по `company_id` и `SKU` (название файла без расширения).

### Проверить перед загрузкой (dry-run):

```bash
# Проверить все коллекции компании 123
$env:PYTHONPATH = "."; $env:PYTHONIOENCODING = "utf-8"; uv run python scripts/upload_images_to_mediabucket.py --company-id 123 --dry-run

# Проверить одну коллекцию
$env:PYTHONPATH = "."; $env:PYTHONIOENCODING = "utf-8"; uv run python scripts/upload_images_to_mediabucket.py --company-id 123 --collection "Коллекция1" --dry-run
```

### Загрузить фото:

```bash
# Загрузить все коллекции компании 123
$env:PYTHONPATH = "."; $env:PYTHONIOENCODING = "utf-8"; uv run python scripts/upload_images_to_mediabucket.py --company-id 123

# Загрузить одну коллекцию
$env:PYTHONPATH = "."; $env:PYTHONIOENCODING = "utf-8"; uv run python scripts/upload_images_to_mediabucket.py --company-id 123 --collection "Коллекция1"
```

### С пользовательской папкой:

```bash
$env:PYTHONPATH = "."; $env:PYTHONIOENCODING = "utf-8"; uv run python scripts/upload_images_to_mediabucket.py --company-id 123 --folder "D:\path\to\photos"
```

## Логика поиска товаров

- Товар ищется по **company_id** и **SKU**
- **SKU** - это название файла без расширения
  - `product123.jpg` → ищется товар с SKU `product123`
  - `ABC-001.jpg` → ищется товар с SKU `ABC-001`
- **Файлы начинающиеся на 'i'** (i1.jpg, i2.jpg) игнорируются

## Логика загрузки

- **Первое фото** для товара становится главным (is_primary=true)
- **Sort order** автоматически увеличивается для каждого последующего фото
- **Фото хранятся** в MediaBucket в bucket `products/company_{company_id}`
- **После загрузки** скрипт обновляет индекс Typesense для компании

## Статистика

После выполнения скрипт выводит:
- ✅ Загруженно — количество успешно загруженных фото
- ❌ Ошибок — количество ошибок
- ⏭️ Пропущено — количество пропущенных (товар не найден в БД по SKU)
