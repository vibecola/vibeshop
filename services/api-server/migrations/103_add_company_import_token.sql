-- 103_add_company_import_token.sql
-- Персональный токен компании для «приёмника» файлов импорта.
-- По токену в ссылке /api/import/drop/{token} определяем, какая компания залила файл.
-- Токен неугадываемый (secrets.token_urlsafe), можно перевыпустить (rotate).

ALTER TABLE mydb.companies
    ADD COLUMN IF NOT EXISTS import_token text;

-- Уникальность токена (NULL допускается многократно — у компаний без выданной ссылки).
CREATE UNIQUE INDEX IF NOT EXISTS companies_import_token_key
    ON mydb.companies (import_token)
    WHERE import_token IS NOT NULL;
