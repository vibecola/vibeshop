-- 032: Добавление отсутствующих индексов на FK-колонки и составных индексов для производительности
-- + удаление избыточных индексов

BEGIN;

-- ============================================
-- КРИТИЧЕСКИЕ: индексы на FK-колонки
-- ============================================

CREATE INDEX IF NOT EXISTS idx_specialists_user_id
    ON mydb.specialists (user_id);

CREATE INDEX IF NOT EXISTS idx_specialists_company_id
    ON mydb.specialists (company_id)
    WHERE company_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_specialists_not_deleted
    ON mydb.specialists (deleted_at)
    WHERE deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_projects_specialist_id
    ON mydb.projects (specialist_id);

CREATE INDEX IF NOT EXISTS idx_projects_not_deleted
    ON mydb.projects (deleted_at)
    WHERE deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_project_attributes_project_id
    ON mydb.project_attributes (project_id);

CREATE INDEX IF NOT EXISTS idx_project_attributes_type_id
    ON mydb.project_attributes (project_attribute_type_id);

CREATE INDEX IF NOT EXISTS idx_project_products_project_id
    ON mydb.project_products (project_id);

CREATE INDEX IF NOT EXISTS idx_categories_verified_by_user_id
    ON mydb.categories (verified_by_user_id)
    WHERE verified_by_user_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_invite_codes_used_by_user_id
    ON mydb.invite_codes (used_by_user_id)
    WHERE used_by_user_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_city_company_company_id
    ON mydb.city_company (company_id);

CREATE INDEX IF NOT EXISTS idx_city_specialist_specialist_id
    ON mydb.city_specialist (specialist_id);

CREATE INDEX IF NOT EXISTS idx_companies_user_id
    ON mydb.companies (user_id);

CREATE INDEX IF NOT EXISTS idx_pgva_attribute_id
    ON mydb.productgroup_variation_attributes (attribute_id);

-- ============================================
-- ПРОИЗВОДИТЕЛЬНОСТЬ: составные / покрывающие
-- ============================================

CREATE INDEX IF NOT EXISTS idx_projects_status
    ON mydb.projects (specialist_id, is_active, is_published)
    WHERE deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_specialists_public_listing
    ON mydb.specialists (role, created_at DESC)
    WHERE is_active = TRUE AND is_published = TRUE AND deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_products_published
    ON mydb.products (product_id)
    WHERE is_published = TRUE;

CREATE INDEX IF NOT EXISTS idx_productgroup_category_active
    ON mydb.productgroup (category_id, is_active)
    WHERE deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_products_created_at
    ON mydb.products (created_at DESC);

-- ============================================
-- УДАЛЕНИЕ избыточных индексов
-- ============================================

-- Перекрывается составным idx_productgroup_company_active (company_id, is_active)
DROP INDEX IF EXISTS mydb.idx_products_company;

-- Нулевая селективность на булевом поле, is_primary больше не используется (миграция 023)
DROP INDEX IF EXISTS mydb.idx_product_images_primary;

COMMIT;
