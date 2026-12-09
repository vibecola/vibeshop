-- Превью генерируется и заливается в S3 вместе с оригиналом, но раньше его URL
-- терялся: воркер возвращал только public_url, и mydb.product_images.thumbnail_url
-- у импортированных фото оставался NULL (потребители падали на COALESCE и
-- показывали полноразмерный файл). Храним URL превью рядом с uploaded_url,
-- чтобы attach мог передать его в api-server.
ALTER TABLE catalog_import.image_tasks
    ADD COLUMN IF NOT EXISTS thumbnail_url text;
