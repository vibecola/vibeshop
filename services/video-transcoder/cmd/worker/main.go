// Команда video-transcoder — консьюмер Redis Stream video_posts:transcode_jobs.
//
// Портов наружу нет: сервис только читает стрим и ходит по HTTP в api-server,
// как catalog-importer-worker. Останов — по SIGTERM с ожиданием текущих задач:
// прерванный на середине транскод не теряется (сообщение не заакано), но
// доделать начатое дешевле, чем платить за него CPU второй раз.
package main

import (
	"context"
	"errors"
	"log/slog"
	"os"
	"os/signal"
	"runtime"
	"runtime/debug"
	"sync"
	"syscall"
	"time"

	"github.com/buildshop/video-transcoder/internal/api"
	"github.com/buildshop/video-transcoder/internal/config"
	"github.com/buildshop/video-transcoder/internal/observe"
	"github.com/buildshop/video-transcoder/internal/queue"
	"github.com/buildshop/video-transcoder/internal/storage"
	"github.com/buildshop/video-transcoder/internal/worker"
)

// readBlock — таймаут блокирующего XREADGROUP. Нужен ненулевой, чтобы цикл
// периодически просыпался и успевал сходить в XAUTOCLAIM за брошенными
// задачами даже когда новых не приходит.
const readBlock = 5 * time.Second

func main() {
	// Записи уровня Error уходят ещё и в GlitchTip; до observe.Init обёртка
	// прозрачна.
	log := slog.New(observe.SlogHandler(slog.NewJSONHandler(os.Stdout, &slog.HandlerOptions{Level: slog.LevelInfo})))

	cfg, err := config.Load()
	if err != nil {
		log.Error("некорректная конфигурация", "error", err)
		os.Exit(1)
	}
	log = log.With("service", "video-transcoder", "consumer", cfg.Consumer)

	// До api.New: транспорт клиента api-server берёт адресатов трассы из
	// настроек Sentry в момент создания. Отказ Sentry — не повод не работать.
	flush, err := observe.Init("video-transcoder", cfg.Env, cfg.APIServerURL)
	if err != nil {
		log.Warn("Sentry не включён", "error", err)
	}
	defer flush()

	// Go 1.23 не смотрит в cgroup: на хосте с 4 ядрами и `cpus: 2.0` рантайм
	// заводит 4 системных потока и столько же воркеров GC на половину реального
	// процессорного времени — лишние переключения контекста в момент, когда
	// рядом молотит ffmpeg. Приводим к квоте руками.
	cpus := config.AvailableCPUs()
	if prev := runtime.GOMAXPROCS(cpus); prev != cpus {
		log.Info("GOMAXPROCS приведён к квоте контейнера", "было", prev, "стало", cpus)
	}

	if err := os.MkdirAll(cfg.WorkDir, 0o755); err != nil {
		log.Error("не удалось создать рабочую папку", "path", cfg.WorkDir, "error", err)
		observe.Exit(1)
	}
	// Мусор от прошлого запуска: процесс мог быть убит между созданием
	// job-папки и её удалением, а диск под видео кончается быстро.
	cleanWorkDir(cfg.WorkDir, log)

	consumer, err := queue.New(cfg.RedisURL, cfg.Stream, cfg.Group, cfg.Consumer)
	if err != nil {
		log.Error("не удалось подключиться к Redis", "error", err)
		observe.Exit(1)
	}
	defer consumer.Close()

	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()

	if err := consumer.Ping(ctx); err != nil {
		log.Error("Redis недоступен", "error", err)
		observe.Exit(1)
	}
	if err := consumer.EnsureGroup(ctx); err != nil {
		log.Error("не удалось подготовить consumer group", "error", err)
		observe.Exit(1)
	}

	w := worker.New(
		cfg,
		api.New(cfg.APIServerURL, cfg.AdminToken),
		storage.New(cfg.S3Endpoint, cfg.S3Region, cfg.S3Bucket, cfg.S3AccessKey, cfg.S3SecretKey, cfg.S3PublicBase()),
		consumer,
		log,
	)

	log.Info("воркер запущен",
		"stream", cfg.Stream, "group", cfg.Group,
		"concurrency", cfg.Concurrency, "bucket", cfg.S3Bucket, "env", cfg.Env,
		"ffmpeg_threads", cfg.FFmpegThreads, "upload_concurrency", cfg.UploadConcurrency,
		"allow_stream_copy", cfg.AllowStreamCopy,
	)

	run(ctx, cfg, consumer, w, log)
	log.Info("воркер остановлен")
}

func run(ctx context.Context, cfg *config.Config, consumer *queue.Consumer, w *worker.Worker, log *slog.Logger) {
	// Семафор вместо пула горутин: задач в полёте ровно Concurrency, а
	// читаем из стрима ровно столько, сколько сможем сразу занять — иначе
	// сообщения копились бы в PEL этого консьюмера, недоступные остальным.
	sem := make(chan struct{}, cfg.Concurrency)
	var wg sync.WaitGroup

	// Свои недоделанные сообщения после рестарта — до всего остального.
	if jobs, err := consumer.ReadPending(ctx, cfg.Concurrency); err != nil {
		log.Error("не удалось прочитать pending", "error", err)
	} else if len(jobs) > 0 {
		log.Info("подобраны задачи после рестарта", "count", len(jobs))
		dispatch(ctx, jobs, sem, &wg, w)
	}

	lastClaim := time.Now()
	for {
		if ctx.Err() != nil {
			break
		}

		if time.Since(lastClaim) >= cfg.ClaimEvery {
			lastClaim = time.Now()
			jobs, err := consumer.Claim(ctx, cfg.Concurrency, cfg.ClaimMinIdle)
			if err != nil && ctx.Err() == nil {
				log.Error("XAUTOCLAIM не удался", "error", err)
			} else if len(jobs) > 0 {
				log.Info("подобраны брошенные задачи", "count", len(jobs))
				dispatch(ctx, jobs, sem, &wg, w)
			}
		}

		jobs, err := consumer.ReadNew(ctx, cfg.Concurrency, readBlock)
		if err != nil {
			if ctx.Err() != nil || errors.Is(err, context.Canceled) {
				break
			}
			// Redis мог уехать в рестарт — не крутим цикл вхолостую.
			log.Error("чтение стрима не удалось", "error", err)
			select {
			case <-ctx.Done():
			case <-time.After(5 * time.Second):
			}
			continue
		}
		dispatch(ctx, jobs, sem, &wg, w)
	}

	log.Info("получен сигнал остановки, доделываем текущие задачи")
	wg.Wait()
}

func dispatch(ctx context.Context, jobs []queue.Job, sem chan struct{}, wg *sync.WaitGroup, w *worker.Worker) {
	for _, job := range jobs {
		select {
		case sem <- struct{}{}:
		case <-ctx.Done():
			return
		}
		wg.Add(1)
		go func(j queue.Job) {
			defer wg.Done()
			defer func() { <-sem }()
			// context.WithoutCancel: начатый транскод доводим до конца даже
			// после SIGTERM — иначе шатдаун оставляет запись в processing и
			// её через два таймаута heartbeat перезапустят с нуля.
			jobCtx, finish := observe.Job(context.WithoutCancel(ctx), j.SentryTrace, j.SentryBaggage, j.VideoPostID)
			w.Process(jobCtx, j)
			finish()

			// Нагрузка тут burst'овая: за задачу AWS SDK, TLS и разбор
			// прогресса оставляют десятки мегабайт мусора, а потом воркер
			// часами простаивает, ничего не аллоцируя. Без этого GC до
			// следующей задачи не сработает (сработает только принудительный,
			// раз в две минуты), scavenger отдаёт страницы медленно, и
			// процесс сидит на пике куда дольше, чем реально её использует.
			// Цена — один STW-цикл раз в видео, на фоне минут ffmpeg это ничто.
			debug.FreeOSMemory()
		}(job)
	}
}

func cleanWorkDir(dir string, log *slog.Logger) {
	entries, err := os.ReadDir(dir)
	if err != nil {
		return
	}
	for _, e := range entries {
		if err := os.RemoveAll(dir + "/" + e.Name()); err != nil {
			log.Warn("не удалось убрать мусор рабочей папки", "name", e.Name(), "error", err)
		}
	}
}
