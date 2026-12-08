-- 179_s3_deleted_objects.sql
-- Манифест файлов, снятых с публикации вместе с аккаунтом.
--
-- Удаление аккаунта уносит из S3 фото товаров и проектов, обложки статей и
-- ролики: бакет public-read, и строка с deleted_at в базе не закрывает доступ
-- к уже известному URL. Но тридцать дней аккаунт можно вернуть, а значит файлы
-- должны возвращаться вместе с ним.
--
-- Возврат обеспечивает версионирование бакета: DELETE не стирает объект, а
-- ставит delete-marker, и прежняя версия лежит, пока её не снимет правило
-- NoncurrentVersionExpiration (scripts/setup_s3_lifecycle.py). Снять marker
-- можно только зная его VersionId — DeleteObjects возвращает его ровно один
-- раз, в ответе на удаление. Эта таблица и есть то место, где он хранится;
-- иначе восстановление превращалось бы в ручной обход версий каждого ключа.
--
-- Строки живут до восстановления (restored_at) или до окончательной зачистки
-- аккаунта — после неё возвращать нечего и незачем. Тем же приёмом, только
-- файлом-манифестом, пользуется scripts/cleanup_orphan_s3.py --restore.
--
-- ВАЖНО: срок NoncurrentVersionExpiration обязан быть больше грейса аккаунта
-- (ACCOUNT_DELETE_GRACE_DAYS, 30 дней), иначе на 30-й день восстанавливать
-- будет нечего: версия исчезнет раньше, чем истечёт право на восстановление.

CREATE TABLE IF NOT EXISTS mydb.s3_deleted_objects (
    id                       bigserial PRIMARY KEY,
    user_id                  integer     NOT NULL REFERENCES mydb.users(id) ON DELETE CASCADE,
    object_key               text        NOT NULL,
    delete_marker_version_id text,
    deleted_at               timestamptz NOT NULL DEFAULT NOW(),
    restored_at              timestamptz
);

-- Единственный способ чтения: «что ещё не возвращено этому аккаунту».
CREATE INDEX IF NOT EXISTS idx_s3_deleted_objects_pending
    ON mydb.s3_deleted_objects (user_id)
    WHERE restored_at IS NULL;

COMMENT ON COLUMN mydb.s3_deleted_objects.delete_marker_version_id IS
    'VersionId delete-marker''а. NULL — бакет без версионирования: удаление окончательное.';
