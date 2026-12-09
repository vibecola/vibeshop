# Мобильные уведомления

Go-сервис хранит настройки, устройства и ручные рассылки в отдельной БД
`notifications`. Python API проверяет мобильную или административную сессию
и ходит в сервис по gRPC. Воркер рассылки работает в том же процессе, а задачи
и результаты отправки сохраняются в PostgreSQL.

## Запуск

Перед запуском Compose положите два разных секрета в каталог `secrets/notifications/`
в файлы `notifications_db_password.txt` и `notifications_token.txt`. Bootstrap
PostgreSQL создаст роль `notifications_user` и одноимённую сервису БД. Мигратор
`notifications-migrate` применит схему, затем сервис начнёт принимать запросы.
В production gRPC-порт доступен внутри Docker-сети. В dev Compose он доступен
через `127.0.0.1:50052`. Для нативного запуска Python установите
`NOTIFICATIONS_GRPC_TARGET=127.0.0.1:50052` и укажите файл токена через
`NOTIFICATIONS_TOKEN_FILE`.

Для отправки заполните параметры нужного провайдера в корневом `.env`.
Файлы ключей положите в `secrets/notifications/` и укажите пути к ним внутри
контейнера, начиная с `/run/notifications-provider/`.

| Канал | Переменные Compose |
| --- | --- |
| iOS | `NOTIFICATIONS_APNS_TEAM_ID`, `NOTIFICATIONS_APNS_KEY_ID`, `NOTIFICATIONS_APNS_TOPIC`, `NOTIFICATIONS_APNS_PRIVATE_KEY_FILE` |
| Android | `NOTIFICATIONS_FCM_PROJECT_ID`, `NOTIFICATIONS_FCM_CREDENTIALS_FILE` |
| Тестовые пуши | `NOTIFICATIONS_TEST_ACCOUNT_IDS` — мобильные аккаунты через запятую |

Админка находится по адресу `/admin/app-notifications`. «Новая рассылка»
отправляет пуш на все подходящие устройства, включая гостевые. «Пуш аккаунту»
отправляет его только на подходящие устройства указанного мобильного аккаунта.
Для персонального пуша ссылка необязательна, срок отправки составляет 24 часа.
Отправка начинается после подтверждения. Результаты по устройствам отображаются
в истории, «Принято провайдером» означает приём сообщения APNs или FCM.
«Отправить тест» в черновике использует отдельный список тестовых аккаунтов
и поддерживает sandbox iOS.

Для ссылки в рассылке подойдёт путь к существующему экрану, например
`/p/example`, или полная ссылка `https://erablaga.ru/p/example`.
Допустимые пути соответствуют universal links приложения.

### Ошибки доставки

APNs `Unregistered` и FCM `UNREGISTERED` отключают токен. Для FCM `400`
токен отключается, если провайдер указал на ошибку в поле `message.token`.
Ошибки APNs `BadDeviceToken`, `DeviceTokenNotForTopic` и FCM
`SENDER_ID_MISMATCH` сохраняются как причина сбоя доставки. Токен сохраняется
для проверки среды, приложения или проекта.

## Мобильный API

[Контракт для мобильного приложения](mobile-push-api.md)

## Контракт gRPC

Для будущих отправителей событий `SendAccountPush` принимает `category_id`.
Отправитель статуса заказа или фото передаёт соответствующий ID, ID аккаунта,
уникальный UUID события как `request_id`, текст и, при необходимости,
`deep_link`. Ручная отправка использует `campaign` по умолчанию и требует
`admin_id`. Если подходящих получателей нет, в том числе из-за настроек
аккаунта, gRPC возвращает `FAILED_PRECONDITION`. Все вызовы gRPC используют
внутренний токен сервиса.

Исходник контракта находится в `proto/notifications.proto`. Для генерации
нужны `protoc-gen-go` v1.36.10 и `protoc-gen-go-grpc` v1.5.1 в `PATH`.
Из каталога `services/api-server`:

```text
uv run python -m grpc_tools.protoc -I../notifications/proto --python_out=generated --grpc_python_out=generated --go_out=../notifications --go_opt=module=buildshop/notifications --go-grpc_out=../notifications --go-grpc_opt=module=buildshop/notifications ../notifications/proto/notifications.proto
```

В сгенерированном `generated/notifications_pb2_grpc.py` замените импорт
`import notifications_pb2 as notifications__pb2` на
`from generated import notifications_pb2 as notifications__pb2`.
