-- Убираем дефолт 0.00 у price, чтобы новые товары без цены хранили NULL вместо 0
ALTER TABLE mydb.products ALTER COLUMN price DROP DEFAULT;
