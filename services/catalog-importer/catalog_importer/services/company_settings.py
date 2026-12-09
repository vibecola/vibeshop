import asyncpg


async def get_custom_importer_slug(
    pool: asyncpg.Pool,
    company_id: int,
) -> str | None:
    return await pool.fetchval(
        """
        SELECT custom_importer_slug
          FROM catalog_import.company_settings
         WHERE company_id = $1
        """,
        company_id,
    )


async def set_custom_importer_slug(
    pool: asyncpg.Pool,
    *,
    company_id: int,
    importer_slug: str,
) -> None:
    await pool.execute(
        """
        INSERT INTO catalog_import.company_settings
            (company_id, custom_importer_slug)
        VALUES ($1, $2)
        ON CONFLICT (company_id) DO UPDATE
            SET custom_importer_slug = EXCLUDED.custom_importer_slug,
                updated_at = now()
        """,
        company_id,
        importer_slug,
    )


async def delete_custom_importer_slug(
    pool: asyncpg.Pool,
    company_id: int,
) -> None:
    await pool.execute(
        """
        DELETE FROM catalog_import.company_settings
         WHERE company_id = $1
        """,
        company_id,
    )


async def list_importer_access(pool: asyncpg.Pool, company_id: int) -> list[str]:
    rows = await pool.fetch(
        """
        SELECT importer_slug
          FROM catalog_import.company_importer_access
         WHERE company_id = $1
         ORDER BY importer_slug
        """,
        company_id,
    )
    return [str(row["importer_slug"]).strip() for row in rows if row["importer_slug"]]


async def has_importer_access(
    pool: asyncpg.Pool,
    *,
    company_id: int,
    importer_slug: str,
) -> bool:
    return bool(
        await pool.fetchval(
            """
            SELECT EXISTS (
                SELECT 1
                  FROM catalog_import.company_importer_access
                 WHERE company_id = $1 AND importer_slug = $2
            )
            """,
            company_id,
            importer_slug,
        )
    )


async def grant_importer_access(
    pool: asyncpg.Pool,
    *,
    company_id: int,
    importer_slug: str,
) -> None:
    await pool.execute(
        """
        INSERT INTO catalog_import.company_importer_access (company_id, importer_slug)
        VALUES ($1, $2)
        ON CONFLICT DO NOTHING
        """,
        company_id,
        importer_slug,
    )


async def revoke_importer_access(
    pool: asyncpg.Pool,
    *,
    company_id: int,
    importer_slug: str,
) -> None:
    await pool.execute(
        """
        DELETE FROM catalog_import.company_importer_access
         WHERE company_id = $1 AND importer_slug = $2
        """,
        company_id,
        importer_slug,
    )


async def list_companies_with_importers(pool: asyncpg.Pool) -> list[dict]:
    """Все компании, которым назначен хоть один непубличный парсер.

    Собирается из двух таблиц сразу, потому что «свой парсер» бывает двух
    разных видов и одного запроса к любой из них мало:

      * `company_settings.custom_importer_slug` — парсер компании по умолчанию.
        Его берёт `resolve_importer_slug`, когда загрузку начали без явного
        слага;
      * `company_importer_access` — дополнительные парсеры, доступные компании
        в мастере импорта. Основным ни один из них не становится.

    Компания может иметь только вторые: миграция 019 завела доступ отдельно от
    выбора по умолчанию. Спросить одну `company_settings` значило бы не увидеть
    половину настроенных компаний.

    Названий компаний здесь нет и быть не может: `mydb` этому сервису не видна
    (у него свой пользователь БД), подписи приклеивает api-server по id.
    """
    rows = await pool.fetch(
        """
        WITH companies AS (
            SELECT company_id
              FROM catalog_import.company_settings
             WHERE NULLIF(BTRIM(custom_importer_slug), '') IS NOT NULL
             UNION
            SELECT company_id
              FROM catalog_import.company_importer_access
        )
        SELECT c.company_id,
               NULLIF(BTRIM(s.custom_importer_slug), '') AS custom_importer_slug,
               COALESCE(a.slugs, ARRAY[]::text[])        AS access_slugs
          FROM companies c
          LEFT JOIN catalog_import.company_settings s
                 ON s.company_id = c.company_id
          LEFT JOIN LATERAL (
               SELECT array_agg(x.importer_slug ORDER BY x.importer_slug) AS slugs
                 FROM catalog_import.company_importer_access x
                WHERE x.company_id = c.company_id
          ) a ON TRUE
         ORDER BY c.company_id
        """
    )
    return [
        {
            "company_id": row["company_id"],
            "custom_importer_slug": row["custom_importer_slug"],
            "access_slugs": [
                str(slug).strip() for slug in (row["access_slugs"] or []) if slug
            ],
        }
        for row in rows
    ]
