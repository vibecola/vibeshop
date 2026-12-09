-- 023_app_installs_match_type.sql
-- Forward-only.
--
-- match_type — системный макрос AppMetrica {match_type}: каким способом клик/
-- показ был ассоциирован с установкой (referrer | fingerprint | identifier).
-- Не путать с click_id: на Android установка обычно узнаёт компанию через
-- Google Play Install Referrer, у которого нет отдельного "объекта клика" —
-- click_id тогда пуст, а match_type = 'referrer' и остаётся единственным
-- следом того, ЧЕМ АТРИБУЦИЯ БЫЛА СДЕЛАНА. На iOS, где install referrer не
-- существует, атрибуция возможна только через клик (identifier/fingerprint),
-- так что там match_type косвенно объясняет, почему часть установок
-- задерживается в корзине company_id = NULL при неудачном матчинге.
--
-- NULLABLE и без индекса: это диагностическое поле для разбора конкретной
-- строки (см. app_installs_device_idx), не измерение, по которому агрегируют
-- или фильтруют отчёт.

BEGIN;

ALTER TABLE app_installs ADD COLUMN match_type TEXT;

COMMIT;
