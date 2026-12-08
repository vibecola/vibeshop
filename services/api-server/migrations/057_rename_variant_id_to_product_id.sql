-- NEC-189: rename variant_id → product_id in product_attributes and product_images

BEGIN;

-- product_attributes: rename column (indexes auto-update to new column name)
ALTER TABLE mydb.product_attributes RENAME COLUMN variant_id TO product_id;
ALTER INDEX mydb.variant_attributes_pkey RENAME TO product_attributes_pkey;
ALTER INDEX mydb.idx_variant_attributes_variant RENAME TO idx_product_attributes_product;

-- product_images: rename column
ALTER TABLE mydb.product_images RENAME COLUMN variant_id TO product_id;
ALTER INDEX mydb.idx_product_images_variant RENAME TO idx_product_images_product;
ALTER INDEX mydb.idx_product_images_sort RENAME TO idx_product_images_product_sort;

COMMIT;
