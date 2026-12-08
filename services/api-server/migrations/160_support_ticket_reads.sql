BEGIN;

-- Позиция прочтения переезжает из двух колонок тикета в отдельную таблицу.
--
-- Было: support.tickets.user_last_read_id (автор) и .assignee_last_read_id
-- (ОДИН указатель на всех администраторов). Из-за общего указателя счётчик
-- непрочитанного в админской очереди считался по позиции исполнителя, а не
-- того, кто смотрит: в неназначенном тикете он не обнулялся никогда, а при
-- передаче тикета новый исполнитель наследовал позицию старого и видел ноль
-- новых сообщений в переписке, которую не открывал.
--
-- Стало: одна строка на (тикет, читатель, роль). Таблица заменяет ОБА старых
-- указателя, а не добавляет отдельный механизм для админов.
CREATE TABLE IF NOT EXISTS support.ticket_reads (
    ticket_id    BIGINT      NOT NULL REFERENCES support.tickets(id) ON DELETE CASCADE,
    reader_id    INT         NOT NULL REFERENCES mydb.users(id)      ON DELETE CASCADE,
    reader_role  VARCHAR(8)  NOT NULL,
    last_read_id BIGINT      NOT NULL,
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (ticket_id, reader_id, reader_role),
    CHECK (reader_role IN ('user', 'admin'))
);

COMMENT ON TABLE support.ticket_reads IS
    'Докуда каждый участник дочитал тикет. reader_role в ключе: автор и '
    'исполнитель могут быть одним человеком (администратор завёл обращение '
    'сам), и тогда у него две независимые позиции.';

-- Перенос обеих старых колонок. Тикет, где user_id = assigned_to, корректно
-- даёт две строки с разным reader_role и не конфликтует по первичному ключу.
INSERT INTO support.ticket_reads (ticket_id, reader_id, reader_role, last_read_id)
SELECT id, user_id, 'user', user_last_read_id
  FROM support.tickets
 WHERE user_last_read_id IS NOT NULL
ON CONFLICT (ticket_id, reader_id, reader_role) DO NOTHING;

INSERT INTO support.ticket_reads (ticket_id, reader_id, reader_role, last_read_id)
SELECT id, assigned_to, 'admin', assignee_last_read_id
  FROM support.tickets
 WHERE assigned_to IS NOT NULL
   AND assignee_last_read_id IS NOT NULL
ON CONFLICT (ticket_id, reader_id, reader_role) DO NOTHING;

-- Колонки user_last_read_id / assignee_last_read_id с этого момента не
-- читаются и не пишутся. Миграции forward-only, поэтому не удаляем: откат
-- деплоя выполняется возвратом образа, и старый код должен найти их на месте.

-- Админская очередь с filter=all сортирует всю таблицу по last_message_at.
CREATE INDEX IF NOT EXISTS idx_support_tickets_last_message
    ON support.tickets(last_message_at DESC);

-- Под подсчёт непрочитанного: author_role и deleted_at сейчас проверяются по
-- куче, потому что idx_support_messages_ticket знает только (ticket_id, id).
CREATE INDEX IF NOT EXISTS idx_support_messages_unread
    ON support.messages(ticket_id, author_role, id)
    WHERE deleted_at IS NULL;

COMMIT;
