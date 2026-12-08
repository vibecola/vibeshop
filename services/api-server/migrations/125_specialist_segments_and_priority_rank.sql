-- 125: сегменты специалистов + priority_rank для ручного приоритета в выдаче
--
-- Специалисты сами отмечают сегмент(ы), в которых работают (премиум/бизнес/
-- стандарт и т.п. — список сегментов настраивается в админке, m2m — можно
-- выбрать несколько сразу).
--
-- priority_rank не связан с сегментом — это отдельный кураторский список
-- "кто должен быть выше остальных", задаётся вручную в админке для
-- specialists и companies. NULL = не в списке, число = место (1 — самый верх).

CREATE TABLE mydb.segments (
    id         serial PRIMARY KEY,
    slug       varchar(120) NOT NULL,
    name       varchar(120) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX uq_segments_slug ON mydb.segments(slug);

CREATE TABLE mydb.specialist_segments (
    specialist_id integer NOT NULL,
    segment_id    integer NOT NULL
);
ALTER TABLE mydb.specialist_segments ADD CONSTRAINT specialist_segments_pkey PRIMARY KEY (specialist_id, segment_id);
ALTER TABLE mydb.specialist_segments ADD CONSTRAINT specialist_segments_specialist_id_fkey
    FOREIGN KEY (specialist_id) REFERENCES mydb.specialists(id) ON DELETE CASCADE;
ALTER TABLE mydb.specialist_segments ADD CONSTRAINT specialist_segments_segment_id_fkey
    FOREIGN KEY (segment_id) REFERENCES mydb.segments(id) ON DELETE CASCADE;
CREATE INDEX idx_specialist_segments_segment_id ON mydb.specialist_segments(segment_id);

ALTER TABLE mydb.specialists ADD COLUMN IF NOT EXISTS priority_rank integer;
ALTER TABLE mydb.companies   ADD COLUMN IF NOT EXISTS priority_rank integer;

COMMENT ON COLUMN mydb.specialists.priority_rank IS 'Кураторский приоритет в выдаче (1 = самый верх, NULL = не в списке). Задаётся только через PUT /specialists/priority.';
COMMENT ON COLUMN mydb.companies.priority_rank   IS 'Кураторский приоритет в выдаче (1 = самый верх, NULL = не в списке). Задаётся только через PUT /companies/priority.';
