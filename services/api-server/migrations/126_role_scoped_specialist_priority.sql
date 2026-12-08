-- 126: независимый кураторский приоритет экспертов и мастеров
--
-- Миграция 125 ввела один priority_rank для всех специалистов. Здесь уже
-- назначенные позиции превращаются в компактные последовательности внутри
-- каждой роли, после чего БД запрещает дубли ранга в одной роли.

WITH reranked AS (
    SELECT
        id,
        row_number() OVER (
            PARTITION BY role
            ORDER BY priority_rank, id
        )::integer AS new_rank
    FROM mydb.specialists
    WHERE priority_rank IS NOT NULL
      AND deleted_at IS NULL
)
UPDATE mydb.specialists AS s
SET priority_rank = reranked.new_rank
FROM reranked
WHERE s.id = reranked.id;

CREATE UNIQUE INDEX uq_specialists_role_priority_rank
    ON mydb.specialists(role, priority_rank)
    WHERE priority_rank IS NOT NULL AND deleted_at IS NULL;

COMMENT ON COLUMN mydb.specialists.priority_rank IS
    'Кураторский приоритет внутри роли expert/master (1 = самый верх, NULL = не в списке).';
