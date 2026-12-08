-- Время приема звонков специалиста
ALTER TABLE mydb.specialists
    ADD COLUMN call_time_from time without time zone,
    ADD COLUMN call_time_to   time without time zone;

COMMENT ON COLUMN mydb.specialists.call_time_from IS 'Начало приема звонков (например 09:00)';
COMMENT ON COLUMN mydb.specialists.call_time_to   IS 'Конец приема звонков (например 18:00)';
