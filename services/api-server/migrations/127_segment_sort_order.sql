-- 127: explicit ordering for specialist segments

ALTER TABLE mydb.segments
    ADD COLUMN sort_order integer;

-- Preserve the previous alphabetical order after applying the migration.
WITH ordered AS (
    SELECT id, (row_number() OVER (ORDER BY name, id) - 1)::integer AS sort_order
    FROM mydb.segments
)
UPDATE mydb.segments AS segment
SET sort_order = ordered.sort_order
FROM ordered
WHERE segment.id = ordered.id;

ALTER TABLE mydb.segments
    ALTER COLUMN sort_order SET DEFAULT 0,
    ALTER COLUMN sort_order SET NOT NULL;

CREATE INDEX idx_segments_sort_order_id
    ON mydb.segments(sort_order, id);

COMMENT ON COLUMN mydb.segments.sort_order IS
    'Lower values are returned first by the API.';
