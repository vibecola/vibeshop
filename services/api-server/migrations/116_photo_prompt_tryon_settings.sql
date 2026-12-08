BEGIN;

-- Сид каркасных промптов для примерки товаров (tryon). Боевые значения далее
-- редактируются админами через /photo-generation/admin/prompt-settings.
INSERT INTO ai.photo_prompt_settings (key, value)
VALUES
    (
        'base_tryon',
        'The first image is the user''s real room photo — use it as the clean base for the result and edit THIS image. The second image is the SAME room with numbered rectangular boxes drawn on it; it is only a positional reference that shows where each product goes. Never copy the boxes, numbers, lines or any markup into the result. Place the requested catalog products into the matching areas of the first (clean) image by box number. If an area already contains a similar item, replace it. Preserve the room''s architecture, camera angle, perspective, scale and lighting; integrate each product photorealistically with correct proportions and natural shadows. Return a single clean photograph based on the first image.'
    ),
    (
        'tryon_products_instruction',
        'The remaining images after the two room images are the products, one per box in order. Box-to-product mapping: {items}.'
    )
ON CONFLICT (key) DO NOTHING;

COMMIT;
