"""Версионирование бакета и срок жизни удалённых версий.

Зачем. `DELETE /api/video-posts/me/{id}` сносит весь префикс видео —
исходник, HLS-лестницу, постеры, — чтобы сохранённый hls_master_url перестал
играть. Возможность поднять удалённое даёт не код, а версионирование бакета:
DELETE ставит delete-marker, объект отдаёт 404 по обычному URL, а прежняя
версия лежит, пока её не снимет NoncurrentVersionExpiration.

Область действия важна: версионирование включается на ВЕСЬ бакет, не на
префикс. То есть версии начнут копиться и для картинок товаров — в основном на
перезаписях (`rotate_file` кладёт повёрнутое фото тем же ключом) и на удалениях.
Правило noncurrent-expiration поэтому обязательно: без него бакет растёт
безвозвратно, выключить версионирование обратно нельзя (только Suspended, уже
накопленные версии остаются).

Проверить, что творится на бакете (в том числе на проде — конфигурация дева
о нём ничего не говорит):
    uv run python -m scripts.setup_s3_lifecycle

Включить версионирование и правило со сроком по умолчанию:
    uv run python -m scripts.setup_s3_lifecycle --apply
    uv run python -m scripts.setup_s3_lifecycle --apply --versioning

Срок хранения версий — не только про видео. Удаление аккаунта кабинета тоже
сносит файлы (фото товаров, проектов, статей), и восстановление в течение
грейса поднимает их снятием delete-marker'а — то есть из прежних версий.
Поэтому срок обязан быть БОЛЬШЕ `ACCOUNT_DELETE_GRACE_DAYS`; значение по
умолчанию берётся из него с запасом, а --days меньше грейса скрипт не
принимает.
"""
import argparse
import asyncio

import aioboto3
from botocore.exceptions import ClientError

from app.config import settings

RULE_ID = "noncurrent-version-expiration"
# Строго больше грейса аккаунта: удаление аккаунта уносит фото товаров и
# проектов в тот же момент, а вернуть их восстановление может только из
# прежних версий. Срок, равный грейсу, означал бы, что аккаунт, удалённый и
# восстановленный на 30-й день, возвращается с битыми картинками.
DEFAULT_DAYS = settings.ACCOUNT_DELETE_GRACE_DAYS + 5


def _session():
    return aioboto3.Session(
        aws_access_key_id=settings.S3_ACCESS_KEY,
        aws_secret_access_key=settings.S3_SECRET_KEY,
        region_name=settings.S3_REGION,
    )


async def _get_rules(client) -> list[dict]:
    try:
        res = await client.get_bucket_lifecycle_configuration(Bucket=settings.S3_BUCKET)
    except ClientError as e:
        code = e.response.get("Error", {}).get("Code")
        if code in ("NoSuchLifecycleConfiguration", "404"):
            return []
        raise
    return res.get("Rules", [])


async def show() -> None:
    async with _session().client("s3", endpoint_url=settings.S3_ENDPOINT) as c:
        versioning = (await c.get_bucket_versioning(Bucket=settings.S3_BUCKET)).get(
            "Status", "Disabled")
        rules = await _get_rules(c)

    print(f"Бакет {settings.S3_BUCKET}")
    print(f"  версионирование: {versioning}")
    if versioning != "Enabled":
        print("  ВНИМАНИЕ: удаление видео и файлов удалённого аккаунта здесь "
              "необратимо — прежних версий не остаётся")
    if not rules:
        print("  lifecycle-правил нет")
        if versioning == "Enabled":
            print("  ВНИМАНИЕ: удалённые версии не истекают — бакет растёт безвозвратно")
        return
    print("  lifecycle-правила:")
    for rule in rules:
        prefix = rule.get("Filter", {}).get("Prefix", rule.get("Prefix", ""))
        exp = rule.get("Expiration", {}).get("Days")
        noncurrent = rule.get("NoncurrentVersionExpiration", {}).get("NoncurrentDays")
        markers = rule.get("Expiration", {}).get("ExpiredObjectDeleteMarker")
        print(f"    id={rule.get('ID')} status={rule.get('Status')} prefix={prefix!r} "
              f"expiration_days={exp} noncurrent_days={noncurrent} "
              f"expired_delete_marker={markers}")
        grace = settings.ACCOUNT_DELETE_GRACE_DAYS
        if rule.get("ID") == RULE_ID and noncurrent is not None and noncurrent <= grace:
            print(f"    ВНИМАНИЕ: срок {noncurrent} дн. не больше грейса аккаунта "
                  f"({grace} дн.) — восстановление вернёт карточки без картинок")


async def apply(days: int, enable_versioning: bool) -> None:
    async with _session().client("s3", endpoint_url=settings.S3_ENDPOINT) as c:
        if enable_versioning:
            await c.put_bucket_versioning(
                Bucket=settings.S3_BUCKET,
                VersioningConfiguration={"Status": "Enabled"},
            )
            print(f"Версионирование включено на бакете {settings.S3_BUCKET}")

        rule = {
            "ID": RULE_ID,
            "Status": "Enabled",
            "Filter": {"Prefix": ""},  # весь бакет: версионирование не знает префиксов
            "NoncurrentVersionExpiration": {"NoncurrentDays": days},
            # Снимаем delete-marker, оставшийся единственной «версией» объекта:
            # сам по себе он места не занимает, но замусоривает листинг версий,
            # по которому и ищут, что можно восстановить.
            "Expiration": {"ExpiredObjectDeleteMarker": True},
        }
        # put_bucket_lifecycle_configuration заменяет конфигурацию целиком,
        # поэтому чужие правила читаем и переносим, подменяя только своё.
        rules = [r for r in await _get_rules(c) if r.get("ID") != RULE_ID]
        rules.append(rule)
        await c.put_bucket_lifecycle_configuration(
            Bucket=settings.S3_BUCKET,
            LifecycleConfiguration={"Rules": rules},
        )
    print(f"Правило {RULE_ID} записано на бакет {settings.S3_BUCKET}: "
          f"удалённые версии живут {days} дн.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Версионирование бакета и срок жизни удалённых версий")
    parser.add_argument("--apply", action="store_true",
                        help="записать правило (иначе только показать состояние)")
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS,
                        help=f"сколько дней хранить удалённые версии (по умолчанию {DEFAULT_DAYS})")
    parser.add_argument("--versioning", action="store_true",
                        help="заодно включить версионирование (необратимо: обратно "
                             "только Suspended, накопленные версии останутся)")
    args = parser.parse_args()

    if args.apply:
        if args.days < 1:
            parser.error("--days должен быть >= 1")
        if args.days <= settings.ACCOUNT_DELETE_GRACE_DAYS:
            parser.error(
                f"--days должен быть больше грейса аккаунта "
                f"({settings.ACCOUNT_DELETE_GRACE_DAYS} дн.): иначе файлы удалённого "
                "аккаунта исчезнут раньше, чем истечёт право на восстановление"
            )
        asyncio.run(apply(args.days, args.versioning))
    else:
        asyncio.run(show())


if __name__ == "__main__":
    main()
