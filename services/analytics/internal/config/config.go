// Package config — конфигурация analytics-сервиса из переменных окружения.
//
// Имена переменных и значения по умолчанию совпадают с прежней Python-версией
// (pydantic-settings): один и тот же блок в docker-compose.yml должен работать
// до и после перехода на Go, иначе откат на прежний образ потребовал бы ещё и
// правки компоуза.
//
// Приоритет источников — тот же, что был:
//  1. переменные окружения (Docker / shell);
//  2. файл .env рядом с сервисом (локальная разработка);
//  3. содержимое *_FILE секретов, иначе локальный fallback ../../secrets/*.txt;
//  4. значения по умолчанию ниже.
package config

import (
	"bufio"
	"fmt"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

// Файлы локального fallback'а секретов — только для разработки. В проде путь
// приходит в DB_USER_FILE/DB_PASSWORD_FILE и указывает в /run/secrets.
var secretFiles = map[string]string{
	"DB_USER":     "analytics_db_user.txt",
	"DB_PASSWORD": "analytics_db_password.txt",
	// Тот же файл, что читает api-server: внутренний API отчётов закрыт общим
	// admin-токеном, как и /internal-ручки на той стороне. Отдельный секрет
	// означал бы ещё одну строку в компоузе ради того же уровня доступа.
	"ADMIN_TOKEN": "admin_token.txt",
}

type Config struct {
	Env string

	DBHost     string
	DBPort     int
	DBUser     string
	DBPassword string
	DBName     string

	DBPoolMinSize int32
	DBPoolMaxSize int32

	RedisURL string

	// Streams — стримы, которые читает воркер. Конвенция:
	// analytics:<entity_type>_view для просмотров, по одному стриму на семейство
	// действий для остального (contacts_click / favorite / cart).
	Streams  []string
	Group    string
	Consumer string

	BatchSize    int
	Block        time.Duration
	StreamMaxLen int64

	// ClaimMinIdle — после какого простоя забирать чужое pending-сообщение через
	// XAUTOCLAIM. Консьюмер, умерший между обработкой и XACK, иначе держит
	// сообщения в PEL вечно: прежняя Python-версия читала только ">" и своё
	// брошенное не подбирала вообще.
	ClaimMinIdle time.Duration
	ClaimEvery   time.Duration

	// UniqueRollupEvery / UniqueRollupLookback — периодический пересчёт
	// unique_daily. Уникальные нельзя доливать по событию (COUNT DISTINCT
	// инкрементально не ведётся), поэтому они считаются запросом по сырью.
	// Окно в несколько дней, потому что офлайн-очередь клиента доносит события
	// с опозданием до суток; оно обязано быть меньше срока хранения партиций,
	// иначе пересчитывать будет нечего.
	UniqueRollupEvery    time.Duration
	UniqueRollupLookback int

	// Аудиторный агрегат онлайна (internal/rollup, миграция 026).
	//
	// OnlineRollupEvery заметно чаще, чем пересчёт уникальных: тот закрывает
	// сутки, а этот рисует график по часам, и час, посчитанный к ночи, на
	// экране «сколько людей в приложении» бесполезен.
	//
	// OnlineWindow — сколько минут после события устройство считается онлайн.
	// Значение обязано совпадать с окном экрана по умолчанию, иначе пик из
	// агрегата и число «сейчас» на той же странице окажутся о разном.
	OnlineRollupEvery    time.Duration
	OnlineRollupLookback int
	OnlineWindow         time.Duration

	// Обслуживание месячных партиций events (internal/partitions).
	//
	// PartitionAhead — запас кусков вперёд. Не один месяц: проход может не
	// отработать (воркер лежал, БД была недоступна), и запас превращает
	// «вставка сломалась ночью» в «есть три месяца на починку».
	//
	// EventsRetention — сколько месяцев хранится СЫРЬЁ. Дневные агрегаты живут
	// вечно, поэтому здесь считаются только те, кому нужен сам зритель:
	// уникальные (пересчёт unique_daily обязан укладываться в этот срок),
	// разбор накрутки, кривая удержания по блокам. Параметр асимметричный —
	// понизить можно когда угодно, повысить нельзя никогда, поэтому дефолт
	// щедрый.
	PartitionEvery  time.Duration
	PartitionAhead  int
	EventsRetention int

	// Внутренний HTTP-API отчётов (internal/api). Порт наружу не публикуется —
	// только сеть Docker; AdminToken тот же общий секрет, которым закрыты
	// /internal-ручки api-server.
	HTTPAddr   string
	AdminToken string

	LogLevel string
}

func Load() (*Config, error) {
	loadDotEnv(".env")

	c := &Config{
		Env: env("ENV", "dev"),

		DBHost: env("DB_HOST", "127.0.0.1"),
		DBPort: envInt("DB_PORT", 6532),
		DBUser: env("DB_USER", "analytics_user"),
		DBName: env("DB_NAME", "analytics"),

		DBPoolMinSize: int32(envInt("DB_POOL_MIN_SIZE", 2)),
		DBPoolMaxSize: int32(envInt("DB_POOL_MAX_SIZE", 10)),

		RedisURL: env("REDIS_URL", "redis://localhost:6379/0"),

		Group: env("CONSUMER_GROUP", "analytics-workers"),

		BatchSize:    envInt("BATCH_SIZE", 100),
		Block:        time.Duration(envInt("BLOCK_MS", 5000)) * time.Millisecond,
		StreamMaxLen: int64(envInt("STREAM_MAXLEN", 10000)),

		ClaimMinIdle: time.Duration(envInt("CLAIM_MIN_IDLE_SECONDS", 300)) * time.Second,
		ClaimEvery:   time.Duration(envInt("CLAIM_INTERVAL_SECONDS", 60)) * time.Second,

		// Шесть часов, а не сутки: проход дешёвый (GROUP BY по нескольким дням),
		// зато свежие уникальные видны в тот же день, а не назавтра.
		UniqueRollupEvery:    time.Duration(envInt("UNIQUE_ROLLUP_INTERVAL_SECONDS", 21600)) * time.Second,
		UniqueRollupLookback: envInt("UNIQUE_ROLLUP_LOOKBACK_DAYS", 3),

		// Десять минут: график по часам обязан догонять текущие сутки, иначе
		// сегодняшний день на экране пуст до ночи. Три часа дозаписи — событие
		// доезжает позже своего часа (батчи показов, офлайн-очередь клиента).
		OnlineRollupEvery:    time.Duration(envInt("ONLINE_ROLLUP_INTERVAL_SECONDS", 600)) * time.Second,
		OnlineRollupLookback: envInt("ONLINE_ROLLUP_LOOKBACK_HOURS", 3),
		OnlineWindow:         time.Duration(envInt("ONLINE_WINDOW_MINUTES", 15)) * time.Minute,

		PartitionEvery:  time.Duration(envInt("PARTITION_MAINTENANCE_INTERVAL_SECONDS", 86400)) * time.Second,
		PartitionAhead:  envInt("PARTITION_AHEAD_MONTHS", 3),
		EventsRetention: envInt("EVENTS_RETENTION_MONTHS", 12),

		HTTPAddr: env("HTTP_ADDR", ":8080"),

		LogLevel: env("LOG_LEVEL", "INFO"),
	}

	c.Streams = splitCSV(env("STREAMS", defaultStreams))

	var err error
	if c.DBUser, err = secret("DB_USER", c.DBUser); err != nil {
		return nil, err
	}
	if c.DBPassword, err = secret("DB_PASSWORD", ""); err != nil {
		return nil, err
	}
	if c.AdminToken, err = secret("ADMIN_TOKEN", ""); err != nil {
		return nil, err
	}

	// Имя консьюмера обязано быть стабильным между рестартами: после падения
	// воркер должен увидеть СВОИ незаакнутые сообщения как pending и разобрать
	// их сам, иначе они достанутся только XAUTOCLAIM'у, то есть с задержкой в
	// ClaimMinIdle. Дефолт — hostname (в Docker это id контейнера). Формат
	// повторяет прежний Python-воркер, чтобы после деплоя не осиротел PEL,
	// накопленный под старым именем.
	c.Consumer = env("CONSUMER_NAME", "")
	if c.Consumer == "" {
		host, hostErr := os.Hostname()
		if hostErr != nil || host == "" {
			return nil, fmt.Errorf("не удалось определить имя консьюмера: %w", hostErr)
		}
		c.Consumer = "analytics-" + host
	}

	if err := c.Validate(); err != nil {
		return nil, err
	}
	return c, nil
}

// defaultStreams — список по умолчанию. Держится в синхроне с продюсером
// (api-server, app/routers/analytics.py): стрим, которого здесь нет, копится в
// Redis до MAXLEN и молча теряется.
const defaultStreams = "analytics:product_view," +
	"analytics:project_view," +
	"analytics:company_view," +
	"analytics:specialist_view," +
	"analytics:article_view," +
	// Видео-просмотры: имя по той же конвенции (entity_type из имени стрима),
	// но action приходит полем — 'video_view', не 'view'.
	"analytics:video_post_view," +
	// Показы карточек: entity_type в payload, стрим один на все типы — пачка
	// приходит из ленты, где типы перемешаны.
	"analytics:impression," +
	// Дочитывание статей: action=article_read полем, entity_type всегда article.
	"analytics:article_read," +
	"analytics:contacts_click," +
	"analytics:favorite," +
	"analytics:cart," +
	// Поделились сущностью: entity_type в payload, один стрим на все типы —
	// как у favorite/cart.
	"analytics:share," +
	// Оформление заказа: checkout_started (entity_type=company) и
	// order_created (entity_type=order) — оба в одном стриме.
	"analytics:checkout," +
	// Установки приложения по партнёрским ссылкам: postback AppMetrica,
	// принятый api-server (GET /api/am-callback). Единственный стрим, чьё
	// содержимое пришло не от нашего приложения; разбирается своей веткой в
	// internal/worker и пишется в app_installs, а не в events.
	"analytics:app_install," +
	// Переходы по партнёрским ссылкам компаний: редирект /r/{ref} во
	// frontend-next через api-server (POST /api/am-click). Знаменатель к
	// установкам; своя ветка в internal/worker, своя таблица app_clicks
	// (миграция 025).
	"analytics:app_click," +
	// Пинги присутствия: один на устройство в минуту по заголовку X-Device-Id
	// любого запроса приложения (api-server, services/app_activity.py). Не
	// событие — своя ветка в internal/worker, своя таблица app_activity
	// (миграция 028); аудиторный агрегат читает её вместе с events.
	"analytics:app_activity," +
	// Жизненный цикл приложения: app_open/session_end (entity_type=app) и
	// screen_view (entity_type=screen). Один стрим на все три — это один
	// поток с клиента, и разводить его по трём consumer-группам значило бы
	// три XADD на пачку, которая приходит целиком.
	"analytics:app"

func (c *Config) Validate() error {
	if c.DBPassword == "" {
		return fmt.Errorf("пароль БД не задан (DB_PASSWORD / DB_PASSWORD_FILE / .env)")
	}
	if len(c.Streams) == 0 {
		return fmt.Errorf("STREAMS пуст — читать нечего")
	}
	// AdminToken здесь НЕ проверяется намеренно: тот же конфиг грузит раннер
	// миграций, которому HTTP-сервер не нужен вовсе, и требовать от него токен
	// значило бы завести секрет в контейнере, который им не пользуется.
	// Пустой токен отвергает api.Serve — тогда воркер падает с внятной строкой
	// в логе, а не поднимает API без авторизации.
	if c.BatchSize < 1 {
		return fmt.Errorf("BATCH_SIZE должен быть >= 1, получено %d", c.BatchSize)
	}
	if c.DBPoolMaxSize < 1 {
		return fmt.Errorf("DB_POOL_MAX_SIZE должен быть >= 1, получено %d", c.DBPoolMaxSize)
	}
	if c.PartitionAhead < 1 {
		return fmt.Errorf("PARTITION_AHEAD_MONTHS должен быть >= 1, получено %d", c.PartitionAhead)
	}
	if c.EventsRetention < 1 {
		return fmt.Errorf("EVENTS_RETENTION_MONTHS должен быть >= 1, получено %d", c.EventsRetention)
	}
	if c.UniqueRollupLookback < 1 {
		return fmt.Errorf("UNIQUE_ROLLUP_LOOKBACK_DAYS должен быть >= 1, получено %d",
			c.UniqueRollupLookback)
	}
	// Пересчёт уникальных идёт по сырью, а сырьё удаляется по сроку хранения.
	// Окно шире срока означает, что пересчитывать нечего: партиции с этими днями
	// уже удалены, и unique_daily молча перезаписался бы нулями — то есть охват
	// был бы не потерян при удалении, а СТЁРТ уже посчитанный.
	if maxLookback := c.EventsRetention * 28; c.UniqueRollupLookback > maxLookback {
		return fmt.Errorf(
			"UNIQUE_ROLLUP_LOOKBACK_DAYS (%d) шире срока хранения сырья "+
				"EVENTS_RETENTION_MONTHS (%d мес): пересчитывать будет нечего",
			c.UniqueRollupLookback, c.EventsRetention)
	}
	if c.OnlineRollupLookback < 1 {
		return fmt.Errorf("ONLINE_ROLLUP_LOOKBACK_HOURS должен быть >= 1, получено %d",
			c.OnlineRollupLookback)
	}
	// Окно онлайна с потолком в час — то же ограничение, что в
	// rollup.MaxOnlineWindow: за пределами часа «одновременно» перестаёт
	// означать одновременно, и число превращается в охват под чужим именем.
	// Проверяется здесь, чтобы воркер отказался стартовать с испорченной
	// настройкой, а не отваливался на каждом проходе.
	if c.OnlineWindow < time.Minute || c.OnlineWindow > time.Hour {
		return fmt.Errorf("ONLINE_WINDOW_MINUTES должен быть в диапазоне 1..60, получено %d",
			int(c.OnlineWindow/time.Minute))
	}
	return nil
}

// DSN — keyword/value, а не URL: пароль приходит из файла секрета и может
// содержать что угодно, включая символы, которые в URL пришлось бы экранировать.
func (c *Config) DSN() string {
	return fmt.Sprintf(
		"host=%s port=%d user=%s password=%s dbname=%s",
		quoteDSN(c.DBHost), c.DBPort,
		quoteDSN(c.DBUser), quoteDSN(c.DBPassword), quoteDSN(c.DBName),
	)
}

func quoteDSN(v string) string {
	if v == "" || strings.ContainsAny(v, " '\\") {
		return "'" + strings.NewReplacer(`\`, `\\`, `'`, `\'`).Replace(v) + "'"
	}
	return v
}

func env(key, def string) string {
	if v := strings.TrimSpace(os.Getenv(key)); v != "" {
		return v
	}
	return def
}

func envInt(key string, def int) int {
	raw := strings.TrimSpace(os.Getenv(key))
	if raw == "" {
		return def
	}
	v, err := strconv.Atoi(raw)
	if err != nil {
		return def
	}
	return v
}

func splitCSV(raw string) []string {
	var out []string
	for _, part := range strings.Split(raw, ",") {
		if p := strings.TrimSpace(part); p != "" {
			out = append(out, p)
		}
	}
	return out
}

// secret возвращает значение поля: сама переменная, иначе файл из <KEY>_FILE,
// иначе локальный fallback ../../secrets/<файл>.txt.
//
// Голая переменная приоритетнее файла — так было в Python-версии, и на этом
// держится локальный .env: он задаёт DB_PASSWORD напрямую, а лежащий рядом
// secrets/*.txt не должен его перебивать.
func secret(key, current string) (string, error) {
	if v := strings.TrimSpace(os.Getenv(key)); v != "" {
		return v, nil
	}

	path := strings.TrimSpace(os.Getenv(key + "_FILE"))
	if path == "" {
		local := filepath.Join(secretsDir(), secretFiles[key])
		if _, err := os.Stat(local); err == nil {
			path = local
		}
	}
	if path == "" {
		return current, nil
	}

	data, err := os.ReadFile(path)
	if err != nil {
		// В проде отсутствующий /run/secrets/* — это сломанный деплой, а не
		// повод тихо поехать на дефолте.
		return "", fmt.Errorf("не удалось прочитать секрет %s (%s): %w", key, path, err)
	}
	return strings.TrimSpace(string(data)), nil
}

// secretsDir — BuildShop/secrets относительно рабочей папки сервиса. Работает
// при запуске из services/analytics (`go run ./cmd/worker`), как и раньше
// работал Python-путь от __file__.
func secretsDir() string {
	if v := strings.TrimSpace(os.Getenv("SECRETS_DIR")); v != "" {
		return v
	}
	return filepath.Join("..", "..", "secrets")
}

// loadDotEnv подхватывает .env рядом с сервисом (локальная разработка).
//
// Уже заданные переменные окружения не перезаписываются: в Docker .env нет
// вовсе, а локально shell должен оставаться сильнее файла.
func loadDotEnv(path string) {
	f, err := os.Open(path)
	if err != nil {
		return
	}
	defer f.Close()

	scanner := bufio.NewScanner(f)
	for scanner.Scan() {
		line := strings.TrimSpace(scanner.Text())
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		key, value, ok := strings.Cut(line, "=")
		if !ok {
			continue
		}
		key = strings.TrimSpace(key)
		value = strings.TrimSpace(value)
		if len(value) >= 2 && (value[0] == '"' && value[len(value)-1] == '"' ||
			value[0] == '\'' && value[len(value)-1] == '\'') {
			value = value[1 : len(value)-1]
		}
		if key == "" {
			continue
		}
		if _, exists := os.LookupEnv(key); !exists {
			_ = os.Setenv(key, value)
		}
	}
}
