-- Добавляет поля адреса и гео-координат компании (PostGIS)
CREATE EXTENSION IF NOT EXISTS postgis;

ALTER TABLE mydb.companies ADD COLUMN IF NOT EXISTS address VARCHAR(500);
ALTER TABLE mydb.companies ADD COLUMN IF NOT EXISTS address_geo geography(Point, 4326);

CREATE INDEX IF NOT EXISTS idx_companies_address_geo
    ON mydb.companies USING GIST(address_geo);
