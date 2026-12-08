-- 135: рубильники — пополнение баланса и ИИ-генерация
--
-- Два независимых флага: эквайринг может лежать при живой генерации и наоборот,
-- поэтому один общий «режим обслуживания» не подходит. Оба по умолчанию TRUE —
-- накат миграции ничего не выключает.

BEGIN;

-- Пополнение живёт рядом с минимальной суммой (миграция 134): один запрос
-- настроек на создание платежа, а не два.
ALTER TABLE payments.settings
    ADD COLUMN IF NOT EXISTS topup_enabled BOOLEAN NOT NULL DEFAULT TRUE;

COMMENT ON COLUMN payments.settings.topup_enabled IS
    'FALSE — создание новых пополнений отключено (503). Уже начатые платежи '
    'доопрашиваются поллером и зачисляются: рубильник закрывает вход, а не '
    'бросает деньги в пути.';

-- Генерация — отдельная синглтон-таблица в своей схеме, а не строка в
-- ai.photo_prompt_settings: та key→value хранит тексты промптов (value TEXT),
-- и булев флаг в ней пришлось бы парсить из строки.
CREATE TABLE IF NOT EXISTS ai.photo_generation_settings (
    singleton          BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton),
    generation_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    updated_by         BIGINT,
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE ai.photo_generation_settings IS
    'Глобальные настройки ИИ-генерации, управляемые из админки.';
COMMENT ON COLUMN ai.photo_generation_settings.generation_enabled IS
    'FALSE — создание новых генераций отключено (503). Уже принятые в работу '
    'заявки доводятся до конца.';

INSERT INTO ai.photo_generation_settings (singleton, generation_enabled)
VALUES (TRUE, TRUE)
ON CONFLICT (singleton) DO NOTHING;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ai_readonly') THEN
        GRANT SELECT ON ai.photo_generation_settings TO ai_readonly;
    END IF;
END $$;

COMMIT;
