-- Установки по данным самих магазинов: App Store и Google Play (NEC-571).
--
-- Это ВТОРОЙ счётчик тех же установок, а не вторая половина нашего. В
-- mydb/аналитике уже есть app_installs — постбэк AppMetrica, где установка
-- связана с НАШЕЙ компанией через ref в партнёрской ссылке. Здесь считает сам
-- магазин: он знает про установку всё, кроме того, ради чего заведён тот
-- счётчик, — компании. Складывать их нельзя ни при каких обстоятельствах, и
-- разбивки по company_id тут нет и не будет: магазину она неоткуда взяться.
--
-- Зачем тогда: наш счётчик видит только то, что AppMetrica сумела приписать, а
-- на iOS атрибуция вероятностная (install referrer там не существует). Магазин
-- видит ВСЕ установки, включая органику, и умеет разложить их по суткам —
-- дневного агрегата над app_installs нет намеренно, см. заголовок
-- services/analytics/internal/reports/installs.go.
--
-- **Считаем установки и удаления на устройствах, а не загрузки.** У Apple есть
-- и то и другое («App Store Downloads» против «App Store Installation and
-- Deletion»), у Google в отчёте лежат Daily Device Installs / Uninstalls.
-- Взята вторая пара: тогда колонка «установки» значит на обеих платформах одно
-- и то же. Загрузка и установка расходятся на повторных скачиваниях и на
-- «скачал на два устройства» — две платформы, посчитанные разными мерами,
-- сравнивать было бы нельзя, а рядом в таблице они стоять будут.
CREATE TABLE IF NOT EXISTS mydb.app_store_installs (
    platform  text NOT NULL,
    day       date NOT NULL,
    -- Все счётчики NULLable, и это не лень: у источников разный набор колонок,
    -- а ноль вместо отсутствующего числа врал бы ровно там, где на него
    -- смотрят. Правило общее по кодовой базе: null — «не посчитано», не «ноль».
    installs  integer,
    deletions integer,
    -- Только Android: у Apple активных устройств в отчёте нет вовсе.
    devices   integer,
    -- Какой файл принёс строку: суточный срез Apple (processingDate) или
    -- месячный CSV Play. Нужен для разбора «откуда взялось это число».
    source_ref text NOT NULL DEFAULT '',
    synced_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (platform, day),
    CONSTRAINT app_store_installs_platform_chk CHECK (platform IN ('ios', 'android'))
);

CREATE INDEX IF NOT EXISTS app_store_installs_day_idx
    ON mydb.app_store_installs (day DESC);

-- Состояние тянучки: строка на источник.
--
-- request_id держим у себя, чтобы НЕ заводить запрос отчётов заново на каждом
-- заходе. У Apple `analyticsReportRequests` — это подписка: создаётся один раз,
-- дальше магазин сам кладёт новый суточный срез. Повторный POST плодил бы
-- подписки в чужом аккаунте, и заметить это было бы неоткуда.
--
-- last_instance — processingDate последнего разобранного среза. Apple отдаёт
-- накопленный список инстансов, и без отметки тянучка каждый раз качала бы всю
-- историю заново.
CREATE TABLE IF NOT EXISTS mydb.app_store_report_state (
    source         text PRIMARY KEY,
    request_id     text,
    report_id      text,
    last_instance  text,
    last_synced_at timestamptz,
    -- Текст последней ошибки, а не флаг: «не работает» админке бесполезно, а
    -- «403 на bucket» называет и причину, и того, кто её чинит.
    last_error     text,
    CONSTRAINT app_store_report_state_source_chk
        CHECK (source IN ('app_store', 'google_play'))
);
