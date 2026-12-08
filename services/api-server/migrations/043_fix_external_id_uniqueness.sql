-- Убираем глобальный UNIQUE на external_id
ALTER TABLE mydb.products DROP CONSTRAINT products_external_id_key;
