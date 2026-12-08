-- Запись для отмены решения об имени — объект, а не строка (NEC-590).
--
-- Соединение api-server само кодирует jsonb (`database.init_db`), а первая
-- версия `attribute_name_mappings.decide` передавала уже готовую JSON-строку:
-- в колонку ложилась строка с JSON внутри. Отмена такую строку читала, но
-- запросом (`undo->'values'`) в неё не заглянуть. Здесь строки разворачиваются.
UPDATE mydb.attribute_name_mappings
   SET undo = (undo #>> '{}')::jsonb
 WHERE jsonb_typeof(undo) = 'string';
