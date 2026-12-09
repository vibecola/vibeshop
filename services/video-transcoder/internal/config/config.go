// Package config — конфигурация воркера из переменных окружения.
//
// Секреты читаются по той же схеме, что в api-server и catalog-importer:
// либо переменная <NAME>_FILE с путём к файлу (Docker secrets), либо сама
// переменная <NAME>. Файл приоритетнее — в проде значение всегда приходит
// через /run/secrets, а голая переменная остаётся удобством для локалки.
package config

import (
	"fmt"
	"os"
	"strconv"
	"strings"
	"time"
)

// Боевой бакет. Проверяется в обе стороны (см. Validate): прод обязан писать
// именно в него, а ENV=dev обязан в него НЕ писать — иначе локальный прогон
// перезапишет объекты, на которые ссылается прод-БД. Тот же парный чек есть в
// api-server (validate_prod_s3_bucket/validate_dev_s3_bucket) и в
// catalog-importer; расхождение здесь означало бы дыру ровно в том сервисе,
// который пишет в S3 больше всех байт.
const prodBucket = "blagoustroymedia"

type Config struct {
	Env string

	RedisURL string
	Stream   string
	Group    string
	Consumer string

	APIServerURL string
	AdminToken   string

	S3Endpoint  string
	S3Region    string
	S3Bucket    string
	S3AccessKey string
	S3SecretKey string

	WorkDir     string
	Concurrency int
	// UploadConcurrency — сколько объектов лить в S3 одновременно. Восьми-
	// минутное видео при сегменте в 6 с — это под сотню файлов по несколько
	// мегабайт, и последовательная заливка тратит на них почти всё время в
	// ожидании сети, а не в работе.
	UploadConcurrency int

	// HeartbeatInterval — как часто продлевать аренду. Должен быть заметно
	// меньше VIDEO_POST_HEARTBEAT_TIMEOUT_SECONDS на стороне api-server,
	// иначе реапер объявит живого воркера мёртвым между двумя ударами.
	HeartbeatInterval time.Duration
	// ClaimMinIdle — после какого простоя забирать чужое pending-сообщение
	// через XAUTOCLAIM (консьюмер умер, не успев сделать XACK).
	ClaimMinIdle time.Duration
	ClaimEvery   time.Duration

	// Параметры кодирования. MaxPixels=1920*1080 — «пока что один рендишн»:
	// master-плейлист всё равно пишется, так что добавление 360p/720p
	// позже не потребует изменений на клиенте.
	//
	// Потолок задан площадью кадра, а не высотой, и это принципиально: у
	// вертикального 1080x1920 высота вдвое больше, чем у ландшафтного
	// 1920x1080, а пикселей столько же. Потолок по высоте ужимал обычное видео
	// с телефона до 608x1080 и вдобавок запрещал его копировать — то есть
	// тратил минуты CPU, чтобы ухудшить самый частый в ленте исходник.
	MaxPixels int
	// MaxSide — страховка от патологических пропорций: кадр 256x8192 проходит
	// потолок по площади, но выходит за ограничение H.264 Level 4.1 на размер
	// кадра, который мы сами проставляем в -level. Реального контента не
	// касается.
	MaxSide int
	// MaxFPS=60 — потолок частоты кадров: slow-mo-режим телефона пишет 120 и
	// 240 к/с, а ленте это стоит лишнего трафика без единого заметного глазу
	// кадра. Исходник выше потолка прореживается при перекодировании.
	MaxFPS          float64
	CRF             int
	Preset          string
	SegmentDuration int
	PosterWidth     int

	// FFmpegThreads — потолок потоков ffmpeg. По умолчанию равен квоте CPU
	// контейнера: сам ffmpeg её не видит и считает ядра хоста.
	FFmpegThreads int
	// AllowStreamCopy — не перекодировать исходник, который и так пригоден к
	// раздаче (см. transcode.PlanFor). Аварийный выключатель на случай жалоб
	// на воспроизведение.
	AllowStreamCopy bool
	// CopyMaxBitrateKbps — выше этого битрейта копирование перестаёт быть
	// выгодным зрителю: экономия нашего CPU оплачивается его трафиком. Задан
	// для 1080p; для кадров мельче транскодер пересчитывает его по числу
	// пикселей (transcode.copyBitrateCeilingKbps).
	CopyMaxBitrateKbps int

	DownloadTimeout  time.Duration
	TranscodeTimeout time.Duration
}

func Load() (*Config, error) {
	c := &Config{
		Env:      env("ENV", "production"),
		RedisURL: env("REDIS_URL", "redis://localhost:6379/0"),
		Stream:   env("VIDEO_TRANSCODE_STREAM", "video_posts:transcode_jobs"),
		Group:    env("VIDEO_TRANSCODE_GROUP", "video_transcoders"),

		APIServerURL: strings.TrimRight(env("API_SERVER_URL", "http://api-server:8000"), "/"),

		S3Endpoint: strings.TrimRight(env("S3_ENDPOINT", ""), "/"),
		S3Region:   env("S3_REGION", "ru-central1"),
		S3Bucket:   env("S3_BUCKET", "blagoustroymediadev"),

		WorkDir: env("WORK_DIR", "/tmp/video-transcoder"),

		MaxSide:         4096,
		MaxFPS:          60,
		CRF:             23,
		Preset:          env("FFMPEG_PRESET", "veryfast"),
		SegmentDuration: 6,
		PosterWidth:     720,
	}

	var err error
	if c.AdminToken, err = secret("ADMIN_TOKEN"); err != nil {
		return nil, err
	}
	if c.S3AccessKey, err = secret("S3_ACCESS_KEY"); err != nil {
		return nil, err
	}
	if c.S3SecretKey, err = secret("S3_SECRET_KEY"); err != nil {
		return nil, err
	}

	// Имя консьюмера должно быть стабильным между рестартами: после падения
	// воркер обязан увидеть СВОИ незаакнутые сообщения как pending и разобрать
	// их сам. Со случайным именем они достались бы только XAUTOCLAIM'у, то
	// есть с задержкой в ClaimMinIdle. Дефолт — hostname (в Docker это id
	// контейнера, стабильный на всё время его жизни).
	c.Consumer = env("VIDEO_TRANSCODE_CONSUMER", "")
	if c.Consumer == "" {
		host, hostErr := os.Hostname()
		if hostErr != nil || host == "" {
			return nil, fmt.Errorf("не удалось определить имя консьюмера: %w", hostErr)
		}
		c.Consumer = host
	}

	// Транскод упирается в CPU, а не в сеть: параллелить его сверх числа ядер
	// бессмысленно — задачи начнут отбирать время друг у друга и все разом
	// поедут по heartbeat-таймауту. Дефолт 1, поднимать осознанно.
	c.Concurrency = envInt("VIDEO_TRANSCODE_CONCURRENCY", 1)
	if c.Concurrency < 1 {
		return nil, fmt.Errorf("VIDEO_TRANSCODE_CONCURRENCY должен быть >= 1, получено %d", c.Concurrency)
	}

	// Заливка упирается в сеть, а не в CPU, поэтому её параллельность считается
	// отдельно от Concurrency и не зависит от числа ядер.
	c.UploadConcurrency = envInt("VIDEO_TRANSCODE_UPLOAD_CONCURRENCY", 4)
	if c.UploadConcurrency < 1 {
		c.UploadConcurrency = 1
	}

	// Делим квоту между задачами в полёте: при Concurrency=2 каждая получает
	// половину ядер, иначе два ffmpeg вместе запросят вдвое больше, чем есть.
	c.FFmpegThreads = envInt("FFMPEG_THREADS", 0)
	if c.FFmpegThreads < 1 {
		c.FFmpegThreads = AvailableCPUs() / c.Concurrency
	}
	if c.FFmpegThreads < 1 {
		c.FFmpegThreads = 1
	}

	// Потолок площади кадра. Вынесен в env, чтобы «раздаём слишком тяжёлый
	// поток» правилось без релиза; 0 — снять потолок.
	c.MaxPixels = envInt("VIDEO_TRANSCODE_MAX_PIXELS", 1920*1080)
	if c.MaxPixels < 0 {
		return nil, fmt.Errorf("VIDEO_TRANSCODE_MAX_PIXELS должен быть >= 0, получено %d", c.MaxPixels)
	}

	c.AllowStreamCopy = envBool("VIDEO_TRANSCODE_ALLOW_COPY", true)
	c.CopyMaxBitrateKbps = envInt("VIDEO_TRANSCODE_COPY_MAX_BITRATE_KBPS", 10000)

	c.HeartbeatInterval = time.Duration(envInt("VIDEO_TRANSCODE_HEARTBEAT_SECONDS", 20)) * time.Second
	c.ClaimMinIdle = time.Duration(envInt("VIDEO_TRANSCODE_CLAIM_MIN_IDLE_SECONDS", 300)) * time.Second
	c.ClaimEvery = time.Duration(envInt("VIDEO_TRANSCODE_CLAIM_INTERVAL_SECONDS", 60)) * time.Second
	c.DownloadTimeout = time.Duration(envInt("VIDEO_TRANSCODE_DOWNLOAD_TIMEOUT_SECONDS", 1800)) * time.Second
	c.TranscodeTimeout = time.Duration(envInt("VIDEO_TRANSCODE_TIMEOUT_SECONDS", 7200)) * time.Second

	if err := c.Validate(); err != nil {
		return nil, err
	}
	return c, nil
}

func (c *Config) IsProd() bool { return c.Env != "dev" }

// S3PublicBase — префикс публичных URL, ровно как settings.S3_PUBLIC_BASE в
// api-server. URL в БД лежат абсолютными, и воркер обязан отдавать в complete
// такие же — никакой относительной формы в проекте больше нет.
func (c *Config) S3PublicBase() string {
	return fmt.Sprintf("%s/%s", c.S3Endpoint, c.S3Bucket)
}

func (c *Config) Validate() error {
	if c.AdminToken == "" {
		return fmt.Errorf("ADMIN_TOKEN не задан — обратный канал в api-server работать не будет")
	}
	if c.S3AccessKey == "" || c.S3SecretKey == "" {
		return fmt.Errorf("S3_ACCESS_KEY/S3_SECRET_KEY не заданы")
	}
	if c.IsProd() && c.S3Bucket != prodBucket {
		return fmt.Errorf(
			"S3_BUCKET=%q в production — ожидается %q: иначе готовые HLS уедут в чужой бакет, "+
				"а ссылки в БД будут указывать в никуда", c.S3Bucket, prodBucket)
	}
	if !c.IsProd() && strings.EqualFold(strings.TrimSpace(c.S3Bucket), prodBucket) {
		return fmt.Errorf(
			"S3_BUCKET=%q — боевой бакет при ENV=dev: локальный транскод перезапишет "+
				"video-posts/*, на которые ссылается прод-БД", c.S3Bucket)
	}
	if c.HeartbeatInterval <= 0 {
		return fmt.Errorf("VIDEO_TRANSCODE_HEARTBEAT_SECONDS должен быть > 0")
	}
	return nil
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

func envBool(key string, def bool) bool {
	raw := strings.ToLower(strings.TrimSpace(os.Getenv(key)))
	switch raw {
	case "":
		return def
	case "1", "true", "yes", "on":
		return true
	case "0", "false", "no", "off":
		return false
	default:
		return def
	}
}

// secret читает значение из файла <KEY>_FILE, иначе из переменной <KEY>.
func secret(key string) (string, error) {
	if path := strings.TrimSpace(os.Getenv(key + "_FILE")); path != "" {
		data, err := os.ReadFile(path)
		if err != nil {
			return "", fmt.Errorf("не удалось прочитать %s_FILE (%s): %w", key, path, err)
		}
		return strings.TrimSpace(string(data)), nil
	}
	return strings.TrimSpace(os.Getenv(key)), nil
}
