-- Журнал сбоев связи с GPTunnel (провайдер ИИ-генерации).
--
-- 5 и 6 ноября 2026 у людей упало шесть генераций: два обрыва соединения, три
-- отказа «Invalid token» на рабочий ключ, один таймаут подключения. Узнали об
-- этом через несколько дней из карточек аккаунтов, и ответа на вопрос «сколько
-- это длилось и у кого сломалось» взять было неоткуда: заявок 1–15 в день,
-- между ними часы, по ним доступность не видна.
--
-- Сторож (services/gptunnel_health.py) раз в минуту спрашивает у провайдера
-- баланс — запрос бесплатный, идёт тем же ключом на тот же хост — и пишет
-- сюда не каждую проверку (1440 строк в день ни о чём), а СБОЙ: строка
-- открывается первой неудачной проверкой, каждая следующая прибавляет
-- failed_checks и обновляет причину, первая удачная закрывает (ended_at).
--
-- Открытый сбой один: проверки идут из одного процесса по очереди, а индекс
-- ниже не даёт второй строке появиться, если процессов когда-нибудь станет два.
--
-- alerted — ушёл ли push. Он уходит не с первой неудачи, а со второй подряд:
-- одиночная моргнувшая проверка остаётся в журнале, но никого не будит. По
-- этому же флагу решается, слать ли push о восстановлении: о том, о чём не
-- сообщали, незачем сообщать, что оно прошло.
--
-- Схема ai уже есть — права api_server покрыты default privileges (миграция 157).

CREATE TABLE ai.gptunnel_incidents (
    id             bigserial   PRIMARY KEY,
    started_at     timestamptz NOT NULL DEFAULT now(),
    last_failed_at timestamptz NOT NULL DEFAULT now(),
    ended_at       timestamptz,
    failed_checks  integer     NOT NULL DEFAULT 1 CHECK (failed_checks >= 1),
    reason         text        NOT NULL,
    error          text        NOT NULL,
    alerted        boolean     NOT NULL DEFAULT false
);

CREATE UNIQUE INDEX uq_gptunnel_incidents_open
    ON ai.gptunnel_incidents ((true))
    WHERE ended_at IS NULL;

CREATE INDEX idx_gptunnel_incidents_started_at
    ON ai.gptunnel_incidents (started_at DESC);

COMMENT ON TABLE ai.gptunnel_incidents IS
    'Сбои связи с GPTunnel по данным ежеминутной проверки баланса; строка — один сбой от первой неудачи до первой удачи';

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ai_readonly') THEN
        GRANT SELECT ON ai.gptunnel_incidents TO ai_readonly;
    END IF;
END $$;
