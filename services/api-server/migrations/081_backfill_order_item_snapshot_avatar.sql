BEGIN;

WITH product_avatars AS (
    SELECT
        p.id AS product_id,
        image.avatar_url
    FROM mydb.products p
    LEFT JOIN LATERAL (
        SELECT COALESCE(pi.thumbnail_url, pi.image_url) AS avatar_url
        FROM mydb.product_images pi
        WHERE pi.product_id = p.id
        ORDER BY pi.sort_order ASC NULLS LAST, pi.id ASC
        LIMIT 1
    ) image ON true
)
UPDATE orders.order_items oi
SET product_snapshot = jsonb_set(
    oi.product_snapshot,
    '{avatar_url}',
    to_jsonb(pa.avatar_url),
    true
)
FROM product_avatars pa
WHERE pa.product_id = oi.product_id
  AND pa.avatar_url IS NOT NULL
  AND oi.product_snapshot->>'avatar_url' IS NULL;

COMMIT;
