-- График работы компании
ALTER TABLE mydb.companies
    ADD COLUMN work_days       int[],
    ADD COLUMN work_hours_from time without time zone,
    ADD COLUMN work_hours_to   time without time zone;

COMMENT ON COLUMN mydb.companies.work_days       IS 'Рабочие дни недели (0=Пн, 1=Вт, ..., 6=Вс)';
COMMENT ON COLUMN mydb.companies.work_hours_from IS 'Начало рабочего дня (например 09:00)';
COMMENT ON COLUMN mydb.companies.work_hours_to   IS 'Конец рабочего дня (например 18:00)';
