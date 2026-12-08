-- Файлы конкретной заявки (референсы к «Люстре в гостиную») рядом с общими файлами проекта.
--
-- Та же таблица, а не своя: удаление аккаунта, рипер pending, проверка «файл нужен кому-то
-- ещё» и cleanup_orphan_s3 уже ходят по ней через project_id. request_id IS NULL — общий
-- файл проекта, его видят все заявки; иначе файл видит только компания, открывшая эту
-- заявку. Заявки не удаляются (только отменяются), каскад срабатывает лишь вместе с проектом.
ALTER TABLE mydb.procurement_project_files
    ADD COLUMN IF NOT EXISTS request_id bigint REFERENCES mydb.procurement_requests(id) ON DELETE CASCADE;

CREATE INDEX IF NOT EXISTS ix_procurement_project_files_request
    ON mydb.procurement_project_files (request_id, sort_order)
    WHERE request_id IS NOT NULL;

COMMENT ON COLUMN mydb.procurement_project_files.request_id IS
    'NULL — общий файл проекта (виден во всех заявках); иначе файл одной заявки';
