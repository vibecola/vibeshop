-- 102_remove_company_website_contacts.sql
-- Удаляем контакты-сайты компаний и закрываем возможность их добавлять.
-- Сайт хранился как контакт company_contacts.name = 'Сайт'.

DELETE FROM mydb.company_contacts WHERE name = 'Сайт';
