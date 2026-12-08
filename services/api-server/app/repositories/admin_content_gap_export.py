import asyncpg


async def list_content_gaps(pool: asyncpg.Pool) -> list[asyncpg.Record]:
    return await pool.fetch(
        """
        SELECT 'company' AS section, c.id, c.name,
               (
                   SELECT cp.value
                   FROM mydb.company_phones cp
                   WHERE cp.company_id = c.id
                   ORDER BY (cp.branch_id IS NULL AND cp.city_id IS NULL) DESC, cp.id
                   LIMIT 1
               ) AS phone,
               u.email AS contact
        FROM mydb.companies c
        LEFT JOIN mydb.users u ON u.id = c.user_id
        WHERE c.deleted_at IS NULL
          AND NOT EXISTS (
              SELECT 1
              FROM mydb.productgroup pg
              JOIN mydb.products p ON p.group_id = pg.id
              WHERE pg.company_id = c.id
                AND pg.deleted_at IS NULL
                AND p.deleted_at IS NULL
          )
        UNION ALL
        SELECT 'specialist' AS section, s.id, s.full_name, s.phone_number, s.email
        FROM mydb.specialists s
        WHERE s.deleted_at IS NULL
          AND s.role = 'expert'
          AND NOT EXISTS (
              SELECT 1
              FROM mydb.projects p
              WHERE p.specialist_id = s.id
                AND p.deleted_at IS NULL
                AND p.is_idea = false
          )
        ORDER BY section, id DESC
        """
    )
