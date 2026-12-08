BEGIN;

-- Примерка больше не шлёт модели картинку товара на КАЖДУЮ рамку: товар в
-- нескольких рамках показывается один раз (модель принимает не больше десяти
-- входных изображений), а промпт называет номер картинки у каждой рамки
-- («box 3: image 3 — …»). Старый текст говорил «one per box in order» и стал
-- неправдой. Меняем его только там, где он остался сидом миграции 116: текст,
-- который правил админ, не трогаем.
UPDATE ai.photo_prompt_settings
SET value = 'The remaining images after the two room images are the products, starting with image 3; a product placed in several boxes is shown only once. Box-to-product mapping: {items}.',
    updated_at = NOW()
WHERE key = 'tryon_products_instruction'
  AND value = 'The remaining images after the two room images are the products, one per box in order. Box-to-product mapping: {items}.';

COMMIT;
