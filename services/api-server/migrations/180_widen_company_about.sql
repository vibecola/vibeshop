-- `CompanyUpdate.about` и счётчик в кабинете принимают 500 символов, а колонка
-- с миграции 042 была VARCHAR(300): текст длиннее 300 проходил валидацию и падал
-- на UPDATE с 500 «Ошибка базы данных при обновлении компании».
-- Расширение varchar не переписывает таблицу.
ALTER TABLE mydb.companies
    ALTER COLUMN about TYPE VARCHAR(500);
