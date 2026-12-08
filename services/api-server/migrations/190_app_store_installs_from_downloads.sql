-- Установки iOS — из отчёта загрузок Apple, а не из отчёта установок.
--
-- Отчёт «App Store Installation and Deletion» Apple собирает с устройств, и
-- только тех, чей владелец разрешил передавать аналитику разработчикам. Живой
-- срез 2026-09-26: за 09.07–17.09 «App Downloads Standard» дал 142 первые
-- загрузки — ровно число App Store Connect, — а отчёт установок за свои дни 16,
-- и ни одной строки Auto-update. Экран /admin/app-installs показывал 10 при 147
-- в консоли Apple.
--
-- Теперь установки и первые загрузки читаются из «App Downloads», удаления (их
-- там нет) — по-прежнему из отчёта установок. Отчёты разные, срезы у них свои,
-- поэтому и отметка прочитанного своя: строки `app_store` / `app_store_snapshot`
-- переходят на отчёт загрузок, а отчёт установок получает новые
-- `app_store_deletions` / `app_store_deletions_snapshot`.
--
-- request_id новые строки берут у старых, report_id — тоже: он и есть id отчёта
-- установок. Подписка у Apple та же, заводить вторую нельзя — каждый POST
-- плодит их в аккаунте, и увидеть это можно только из того же API.
ALTER TABLE mydb.app_store_report_state
    DROP CONSTRAINT IF EXISTS app_store_report_state_source_chk;
ALTER TABLE mydb.app_store_report_state
    ADD CONSTRAINT app_store_report_state_source_chk
        CHECK (source IN (
            'app_store', 'app_store_snapshot',
            'app_store_deletions', 'app_store_deletions_snapshot',
            'google_play'
        ));

INSERT INTO mydb.app_store_report_state (source, request_id, report_id)
SELECT CASE source
           WHEN 'app_store' THEN 'app_store_deletions'
           ELSE 'app_store_deletions_snapshot'
       END,
       request_id,
       report_id
FROM mydb.app_store_report_state
WHERE source IN ('app_store', 'app_store_snapshot')
ON CONFLICT (source) DO NOTHING;

-- Старые строки забывают отчёт установок: тянучка найдёт в каталоге подписки
-- отчёт загрузок и перечитает все его срезы с начала.
UPDATE mydb.app_store_report_state
SET report_id = NULL, last_instance = NULL, last_error = NULL
WHERE source IN ('app_store', 'app_store_snapshot');

-- Числа iOS, посчитанные по выборке согласившихся, удаляются целиком: Apple
-- держит срезы у себя, и следующий заход соберёт их заново из обоих отчётов.
DELETE FROM mydb.app_store_installs WHERE platform = 'ios';
