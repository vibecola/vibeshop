-- Какие подсказки об обновлениях («обучалки») аккаунт уже видел.
--
-- Строка — пара «аккаунт × подсказка». Показывает подсказки сайт, и список их
-- живёт у него (`frontend-next/src/lib/tours.ts`): сервер не знает, что
-- скрывается за `tour_id`, и знать не должен. Обновления фронта выходят каждый
-- день, и заводить под каждую подсказку миграцию значило бы связать выкат
-- сайта с выкатом api-server. Здесь только факт: видел, чем закончилось, когда.
--
-- Аккаунт, а не браузер: та же компания открывает кабинет с рабочего
-- компьютера и с телефона, и второй раз объяснять, куда переехала кнопка
-- «Выйти», ей незачем. Кука или localStorage дали бы показ на каждом
-- устройстве заново, а после чистки браузера ещё раз.
--
-- `outcome` и `step` — не для показа, а для ответа на вопрос «дочитывают ли»:
-- подсказка, которую все закрывают на первом шаге, написана плохо, и увидеть
-- это можно только по этим двум колонкам.
--
-- Права api_server приходят из ALTER DEFAULT PRIVILEGES миграции 157 (таблицы
-- и последовательности mydb), отдельный GRANT не нужен.
CREATE TABLE IF NOT EXISTS mydb.user_tours (
    user_id   integer     NOT NULL REFERENCES mydb.users(id) ON DELETE CASCADE,
    -- Идентификатор подсказки из реестра сайта: `account-switcher-2026-09`.
    tour_id   text        NOT NULL,
    -- Чем закончился показ: дошли до конца или закрыли.
    outcome   text        NOT NULL,
    -- На каком шаге закончили, с нуля. У завершённой это последний шаг.
    step      smallint    NOT NULL DEFAULT 0,
    seen_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, tour_id),
    CONSTRAINT user_tours_tour_id_check CHECK (tour_id ~ '^[a-z0-9][a-z0-9-]{1,63}$'),
    CONSTRAINT user_tours_outcome_check CHECK (outcome IN ('completed', 'skipped')),
    CONSTRAINT user_tours_step_check CHECK (step >= 0)
);

COMMENT ON TABLE mydb.user_tours IS
    'Подсказки об обновлениях сайта, которые аккаунт уже видел (реестр подсказок живёт во frontend-next)';
