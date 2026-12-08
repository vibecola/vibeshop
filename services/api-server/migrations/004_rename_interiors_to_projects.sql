-- migrations/004_rename_interiors_to_projects.sql

-- Переименование таблиц
ALTER TABLE mydb.interiors RENAME TO projects;
ALTER TABLE mydb.interior_attribute_types RENAME TO project_attribute_types;
ALTER TABLE mydb.interior_attributes RENAME TO project_attributes;
ALTER TABLE mydb.interior_images RENAME TO project_images;
ALTER TABLE mydb.interior_products RENAME TO project_products;

-- Переименование столбцов interior_id во всех зависимых таблицах
ALTER TABLE mydb.project_attributes RENAME COLUMN interior_id TO project_id;
ALTER TABLE mydb.project_attributes RENAME COLUMN interior_attribute_type_id TO project_attribute_type_id;
ALTER TABLE mydb.project_images RENAME COLUMN interior_id TO project_id;
ALTER TABLE mydb.project_products RENAME COLUMN interior_id TO project_id;

-- Пересоздание индексов с новыми именами
DROP INDEX IF EXISTS mydb.interior_images_interior_id_sort_order_id_idx;
CREATE INDEX project_images_project_id_sort_order_id_idx ON mydb.project_images (project_id, sort_order, id);

DROP INDEX IF EXISTS mydb.interior_products_product_id_idx;
CREATE INDEX project_products_product_id_idx ON mydb.project_products (product_id);
