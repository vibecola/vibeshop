-- 219: обязательное согласие с политикой конфиденциальности сайта при входе
-- в кабинет компании или специалиста.
--
-- Политика сайта (erablaga.ru/privacy) получила новую редакцию: публичные
-- страницы специалистов и показ в поисковых системах. Прежняя формулировка
-- «продолжение использования означает согласие» молчаливое: человек мог
-- ни разу не открыть документ. Теперь кабинет после входа закрыт окном, где
-- нужно отметить согласие с текущей редакцией. Пока отметки нет, кабинет не
-- работает; новая редакция спрашивает снова.
--
-- `privacy_accepted_version` — последняя принятая редакция (дата редакции,
-- как в API). Журнал хранит каждое принятие с IP и браузером: это
-- доказательство согласия (152-ФЗ, ст. 9 ч. 3 — обязанность доказать
-- согласие лежит на операторе). Админов окно не спрашивает.

ALTER TABLE mydb.users
    ADD COLUMN IF NOT EXISTS privacy_accepted_version text,
    ADD COLUMN IF NOT EXISTS privacy_accepted_at timestamptz;

COMMENT ON COLUMN mydb.users.privacy_accepted_version IS
    'Последняя принятая редакция политики конфиденциальности сайта (NULL — не принимал). Ставит POST /users/me/privacy-consent.';

CREATE TABLE IF NOT EXISTS mydb.user_privacy_consents (
    id         bigserial   PRIMARY KEY,
    user_id    integer     NOT NULL REFERENCES mydb.users(id) ON DELETE CASCADE,
    version    text        NOT NULL,
    ip         inet,
    user_agent text,
    created_at timestamptz NOT NULL DEFAULT now()
);

COMMENT ON TABLE mydb.user_privacy_consents IS
    'Журнал согласий с политикой конфиденциальности сайта при входе в кабинет. Только добавление.';

CREATE INDEX IF NOT EXISTS idx_user_privacy_consents_user
    ON mydb.user_privacy_consents (user_id, created_at DESC);
