-- Переименование is_active → is_published в таблице products.
-- Семантика: флаг означает, что товар не является черновиком и готов к показу.
ALTER TABLE mydb.products RENAME COLUMN is_active TO is_published;
