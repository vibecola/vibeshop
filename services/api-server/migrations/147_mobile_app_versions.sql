-- Раздельные настройки версий мобильного приложения для iOS и Android.
-- Строки не создаются заранее: до первого сохранения через административный API
-- сервис использует прежние env-настройки соответствующей платформы.

BEGIN;

CREATE TABLE mydb.mobile_app_versions (
    platform             TEXT PRIMARY KEY,
    latest_version       TEXT,
    release_notes        TEXT,
    warn_below_version   TEXT,
    block_below_version  TEXT,
    updated_by           BIGINT,
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT mobile_app_versions_platform
        CHECK (platform IN ('ios', 'android')),
    CONSTRAINT mobile_app_versions_latest_semver
        CHECK (latest_version IS NULL OR latest_version ~ '^\d+\.\d+\.\d+$'),
    CONSTRAINT mobile_app_versions_warn_semver
        CHECK (warn_below_version IS NULL OR warn_below_version ~ '^\d+\.\d+\.\d+$'),
    CONSTRAINT mobile_app_versions_block_semver
        CHECK (block_below_version IS NULL OR block_below_version ~ '^\d+\.\d+\.\d+$')
);

COMMENT ON TABLE mydb.mobile_app_versions IS
    'Пороги обновления и описание последнего релиза отдельно для iOS и Android.';
COMMENT ON COLUMN mydb.mobile_app_versions.warn_below_version IS
    'Клиенты с версией строго ниже получают deprecated_soon.';
COMMENT ON COLUMN mydb.mobile_app_versions.block_below_version IS
    'Клиенты с версией строго ниже получают update_required.';

COMMIT;
