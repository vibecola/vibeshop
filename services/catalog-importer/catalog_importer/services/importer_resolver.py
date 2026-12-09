import asyncpg

DEFAULT_IMPORTER_SLUG = "xlsx"


async def resolve_importer_slug(
    pool: asyncpg.Pool,
    *,
    company_id: int,
    requested: str | None,
) -> str:
    if requested and requested.strip():
        return requested.strip()

    custom = await pool.fetchval(
        """
        SELECT custom_importer_slug
          FROM catalog_import.company_settings
         WHERE company_id = $1
        """,
        company_id,
    )
    return (custom or DEFAULT_IMPORTER_SLUG).strip() or DEFAULT_IMPORTER_SLUG
