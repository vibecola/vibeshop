-- Персональные импортеры доступны только явно разрешённым компаниям.
-- Отдельная many-to-many таблица не смешивает право доступа с
-- company_settings.custom_importer_slug — тот столбец остаётся выбором
-- парсера для ручной загрузки файла.

CREATE TABLE IF NOT EXISTS catalog_import.company_importer_access (
    company_id      INT NOT NULL,
    importer_slug   TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (company_id, importer_slug)
);

CREATE INDEX IF NOT EXISTS idx_company_importer_access_slug
    ON catalog_import.company_importer_access (importer_slug, company_id);

-- Существующие кастомные файловые парсеры автоматически считаются доступными.
INSERT INTO catalog_import.company_importer_access (company_id, importer_slug)
SELECT company_id, custom_importer_slug
  FROM catalog_import.company_settings
 WHERE NULLIF(BTRIM(custom_importer_slug), '') IS NOT NULL
ON CONFLICT DO NOTHING;
