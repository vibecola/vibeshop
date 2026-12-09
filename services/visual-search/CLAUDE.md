# visual-search

Фото-поиск товаров: фотография предмета → похожие товары каталога по визуальному
эмбеддингу. Сейчас это **спайк** (proof-of-concept), доказавший, что DINOv3 ViT-S
через ONNX различает товары BuildShop. Прод-сервис ещё не построен.

## Статус

Спайк завершён и **успешен**: фото товара с другого ракурса и с замусоренным фоном
(телефонное) уверенно находит тот же товар (1-е место без self, разрыв ~3.5× до
следующего). Детали — в `docs/plans/2026-06-29-dinov3-onnx-spike-results.md`.

## Структура

- `export_onnx.py` — **разовый** шаг: HF `facebook/dinov3-vits16` → `models/dinov3_vits16.onnx`
  + верификация косинуса torch vs onnx. Нужен torch/transformers (только здесь).
- `search.py` — поиск: индекс папки фото в память (numpy-матрица) + косинус-топ-N.
  Рантайм **только** `onnxruntime` + `PIL` + `numpy` (без torch/transformers).
- `models/` — артефакт ONNX (gitignored).
- `products/` — тестовые фото (gitignored, кроме `.gitkeep`).
- `docs/plans/` — дизайн спайка, план, результаты; общий стек прод-фичи:
  `2026-06-29-photo-search-stack.md`.

## Запуск (локально, uv)

```bash
# разово: получить ONNX (нужен HF-логин, см. ниже)
PYTHONUTF8=1 uv run export_onnx.py

# поиск
PYTHONUTF8=1 uv run search.py --catalog products --query products/123.jpg --topk 7
```

## Ключевые факты и грабли

- **Модель gated на HuggingFace.** `facebook/dinov3-vits16-pretrain-lvd1689m` требует
  принятой лицензии + токена. Локально: `uv run hf auth login` (токен в `~/.cache/huggingface/`,
  вне репозитория). В прод-сборке образа токен тоже понадобится.
- **Вектор = 384** (`pooler_output` модели). L2-нормализация → косинус = `matrix @ q`.
  Размерность жёстко завязана на вариант модели (ViT-S=384, ViT-B=768): смена модели =
  смена размерности колонки в БД + полный реиндекс.
- **ONNX в двух файлах:** `dinov3_vits16.onnx` (граф) + `dinov3_vits16.onnx.data` (веса,
  ~82 МБ, external data). Должны лежать рядом. Оба в `.gitignore`.
- **Память (прод-режим):** `search.py` на numpy-препроцессинге ест **~136–150 МБ** RSS.
  `transformers` в рантайме НЕ нужен — он тянул torch и +290 МБ; препроцессинг повторён
  на 4 строках PIL/numpy (resize 224 bilinear → /255 → ImageNet norm), cosine с
  transformers-версией = 0.9994. Сессия onnxruntime в лёгком режиме: arena off, 1 поток.
- **Зависимости экспорта** (только для `export_onnx.py`): `torch`, `transformers`,
  `torchvision`, `onnx`, `onnxscript`, `onnx-ir`.
- **Windows:** ставить `PYTHONUTF8=1` — иначе emoji в verbose-выводе torch роняют
  консоль cp1251 (самого `search.py` не касается, там только кириллица).

## Правила работы

- **Не коммитить автоматически** — `git add`/`commit` только по явной команде пользователя.
- В проде/Docker нет `uv` — там `python` напрямую.

## Дальше (прод-пайплайн)

Из `docs/plans/2026-06-29-photo-search-stack.md`: отдельный сервис инференса
`embed_image` (ONNX-режим уже обкатан) → pgvector `vector(384)` → поиск; индексация
каталога тем же пайплайном. Отложено: кроп/маска запроса (domain gap), авто-детекция
предметов (open-vocab), ViT-S vs ViT-B бенчмарк, INT8-квантизация.
