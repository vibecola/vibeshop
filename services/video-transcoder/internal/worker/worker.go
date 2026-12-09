// Package worker — оркестрация одной задачи транскодирования.
//
// Полный путь: start -> скачать исходник -> ffprobe -> HLS -> постер ->
// залить в S3 -> complete. Всё время работы в фоне идёт heartbeat, иначе
// реапер api-server через VIDEO_POST_HEARTBEAT_TIMEOUT_SECONDS решит, что
// воркер умер, и отдаст видео второму — параллельный транскод того же файла.
package worker

import (
	"context"
	"errors"
	"fmt"
	"io/fs"
	"log/slog"
	"os"
	"path"
	"path/filepath"
	"sort"
	"strings"
	"sync/atomic"
	"time"

	"github.com/buildshop/video-transcoder/internal/api"
	"github.com/buildshop/video-transcoder/internal/config"
	"github.com/buildshop/video-transcoder/internal/queue"
	"github.com/buildshop/video-transcoder/internal/storage"
	"github.com/buildshop/video-transcoder/internal/transcode"
)

type Worker struct {
	cfg   *config.Config
	api   *api.Client
	s3    *storage.Client
	queue *queue.Consumer
	log   *slog.Logger
}

func New(cfg *config.Config, apiClient *api.Client, s3 *storage.Client, q *queue.Consumer, log *slog.Logger) *Worker {
	return &Worker{cfg: cfg, api: apiClient, s3: s3, queue: q, log: log}
}

// Process обрабатывает одну задачу и решает, акать ли сообщение.
//
// Акаем в двух случаях: работа доведена до терминального статуса (complete или
// fail) либо записи уже нет (404). Инфраструктурный сбой — S3 отвалился, сеть
// моргнула — сообщение НЕ акает: оно останется в pending и вернётся через
// XAUTOCLAIM. Число повторов при этом ограничено не здесь, а на стороне
// api-server: mark_processing инкрементирует transcode_attempts, и после
// VIDEO_POST_MAX_TRANSCODE_ATTEMPTS реапер сам переведёт запись в failed.
func (w *Worker) Process(ctx context.Context, job queue.Job) {
	log := w.log.With("video_post_id", job.VideoPostID, "message_id", job.MessageID)
	started := time.Now()

	if err := w.api.Start(ctx, job.VideoPostID); err != nil {
		if errors.Is(err, api.ErrNotFound) {
			log.Warn("запись не найдена, задача снимается", "error", err)
			w.ack(ctx, job, log)
			return
		}
		if errors.Is(err, api.ErrStaleJob) {
			// Дубль: видео уже готово или уже провалено. Снимаем молча —
			// при at-least-once это норма, а не повод для warning'а.
			log.Info("задача устарела, снимается", "reason", err.Error())
			w.ack(ctx, job, log)
			return
		}
		log.ErrorContext(ctx, "не удалось отметить начало транскодирования", "error", err)
		return // без ack — вернётся через XAUTOCLAIM
	}

	// Прогресс пишет колбэк ffmpeg, читает фоновый heartbeat.
	var progress atomic.Int64
	stopHeartbeat := w.startHeartbeat(ctx, job.VideoPostID, &progress, log)
	defer stopHeartbeat()

	res, err := w.transcode(ctx, job, &progress, log)
	if err != nil {
		var badInput *transcode.BadInputError
		if errors.As(err, &badInput) {
			// Файл непригоден — повтор ничего не изменит, валим сразу и
			// отпускаем сообщение, не дожидаясь трёх попыток.
			log.Warn("исходник непригоден", "error", err)
			if failErr := w.api.Fail(ctx, job.VideoPostID, badInput.UserMessage); failErr != nil &&
				!errors.Is(failErr, api.ErrNotFound) {
				log.ErrorContext(ctx, "не удалось отчитаться об ошибке", "error", failErr)
				return
			}
			w.ack(ctx, job, log)
			return
		}
		log.ErrorContext(ctx, "транскодирование не удалось", "error", err)
		return // инфраструктурный сбой — оставляем в pending
	}

	if err := w.api.Complete(ctx, job.VideoPostID, res); err != nil {
		if !errors.Is(err, api.ErrNotFound) {
			// Худший случай: HLS уже в бакете, но api-server не узнал об
			// этом. Не акаем — повтор дешёвый ровно потому, что ключи
			// детерминированы: второй прогон перезапишет те же объекты.
			log.ErrorContext(ctx, "не удалось отчитаться о готовности", "error", err)
			return
		}
		log.Warn("запись удалена, пока шёл транскод", "error", err)
	}

	w.ack(ctx, job, log)
	log.Info("готово",
		"duration_seconds", res.DurationSeconds,
		"width", res.Width, "height", res.Height,
		"elapsed", time.Since(started).Round(time.Second).String(),
	)
}

func (w *Worker) transcode(
	ctx context.Context, job queue.Job, progress *atomic.Int64, log *slog.Logger,
) (api.CompleteRequest, error) {
	var res api.CompleteRequest

	jobDir := filepath.Join(w.cfg.WorkDir, fmt.Sprintf("job-%d", job.VideoPostID))
	if err := os.MkdirAll(jobDir, 0o755); err != nil {
		return res, fmt.Errorf("не удалось создать рабочую папку: %w", err)
	}
	// Исходник до 1 ГБ плюс результат — на диске это не должно накапливаться
	// даже при падении посреди задачи.
	defer os.RemoveAll(jobDir)

	// Расширение сохраняем: ffmpeg определяет контейнер по содержимому, но
	// на .mov/.mkv с нестандартными потоками подсказка расширением помогает.
	srcPath := filepath.Join(jobDir, "original"+extOf(job.SourceURL))

	dlCtx, cancelDL := context.WithTimeout(ctx, w.cfg.DownloadTimeout)
	size, err := w.s3.Download(dlCtx, job.SourceURL, srcPath)
	cancelDL()
	if err != nil {
		return res, err
	}
	log.Info("исходник скачан", "bytes", size)

	tcCtx, cancelTC := context.WithTimeout(ctx, w.cfg.TranscodeTimeout)
	defer cancelTC()

	probe, err := transcode.Inspect(tcCtx, srcPath)
	if err != nil {
		return res, err
	}
	log.Info("исходник разобран",
		"width", probe.Width, "height", probe.Height,
		"duration", probe.DurationSeconds, "has_audio", probe.HasAudio,
		"fps", probe.FPS, "video_bitrate_kbps", probe.VideoBitrateKbps,
	)

	opts := transcode.Options{
		MaxPixels:          w.cfg.MaxPixels,
		MaxSide:            w.cfg.MaxSide,
		MaxFPS:             w.cfg.MaxFPS,
		CRF:                w.cfg.CRF,
		Preset:             w.cfg.Preset,
		SegmentDuration:    w.cfg.SegmentDuration,
		PosterWidth:        w.cfg.PosterWidth,
		Threads:            w.cfg.FFmpegThreads,
		AllowStreamCopy:    w.cfg.AllowStreamCopy,
		CopyMaxBitrateKbps: w.cfg.CopyMaxBitrateKbps,
	}

	// Решение о копировании — до кодирования и в лог: разброс «8 секунд против
	// 6 минут» на соседних видео иначе выглядит как случайность.
	plan := transcode.PlanFor(tcCtx, srcPath, probe, opts)
	log.Info("план кодирования",
		"copy_video", plan.CopyVideo, "copy_audio", plan.CopyAudio,
		"reason", plan.Reason, "threads", opts.Threads,
	)

	hlsDir := filepath.Join(jobDir, "hls")
	if _, err = transcode.HLS(tcCtx, srcPath, hlsDir, probe, opts, plan, func(percent int) {
		progress.Store(int64(percent))
	}); err != nil {
		return res, err
	}

	posterPath := filepath.Join(jobDir, "poster.webp")
	if err = transcode.Poster(tcCtx, srcPath, posterPath, probe, opts); err != nil {
		return res, err
	}

	// Исходник больше не нужен — освобождаем место до заливки результата.
	_ = os.Remove(srcPath)

	posterURL, masterURL, err := w.uploadResult(ctx, job.VideoPostID, hlsDir, posterPath)
	if err != nil {
		return res, err
	}

	// Размеры РЕНДИШНА, а не исходника: приложение резервирует под ролик место
	// в ленте до старта плеера, и пропорции должны быть те, что реально играют.
	outW, outH := transcode.OutputDimensions(probe.Width, probe.Height, opts.MaxPixels, opts.MaxSide)

	return api.CompleteRequest{
		DurationSeconds: probe.DurationSecondsRounded(),
		PosterURL:       posterURL,
		HLSMasterURL:    masterURL,
		Width:           outW,
		Height:          outH,
	}, nil
}

// uploadResult заливает готовый набор и возвращает публичные URL постера и
// master-плейлиста.
//
// Порядок принципиален: сначала сегменты, вариантные плейлисты и постер,
// master — последним, отдельным запросом после того, как всё остальное уже
// легло. Master — единственное, на что будет ссылаться БД; пока его нет,
// незавершённая заливка невидима. Обратный порядок дал бы окно, в котором
// плеер получает master и упирается в 404 на половине сегментов. Внутри
// первой группы порядок не важен, поэтому она льётся параллельно.
func (w *Worker) uploadResult(ctx context.Context, videoPostID int, hlsDir, posterPath string) (string, string, error) {
	prefix := fmt.Sprintf("video-posts/%d", videoPostID)

	var segments []string
	var master string
	err := filepath.WalkDir(hlsDir, func(p string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if d.IsDir() {
			return nil
		}
		if filepath.Base(p) == "master.m3u8" {
			master = p
			return nil
		}
		segments = append(segments, p)
		return nil
	})
	if err != nil {
		return "", "", fmt.Errorf("не удалось обойти результат ffmpeg: %w", err)
	}
	if master == "" {
		return "", "", errors.New("в результате нет master.m3u8")
	}
	// Детерминированный порядок — чтобы лог заливки был читаемым и
	// воспроизводимым между прогонами.
	sort.Strings(segments)

	posterKey := fmt.Sprintf("%s/poster_%d.webp", prefix, w.cfg.PosterWidth)
	objects := make([]storage.Object, 0, len(segments)+1)
	for _, seg := range segments {
		rel, relErr := filepath.Rel(hlsDir, seg)
		if relErr != nil {
			return "", "", relErr
		}
		objects = append(objects, storage.Object{
			LocalPath: seg,
			Key:       prefix + "/hls/" + filepath.ToSlash(rel),
		})
	}
	objects = append(objects, storage.Object{LocalPath: posterPath, Key: posterKey})

	// Сегменты и постер — параллельно: порядок между ними не важен, важно
	// только, что все они лежат в бакете ДО master.m3u8.
	if err := w.s3.UploadMany(ctx, objects, w.cfg.UploadConcurrency); err != nil {
		return "", "", err
	}

	masterKey := prefix + "/hls/master.m3u8"
	if err := w.s3.Upload(ctx, master, masterKey); err != nil {
		return "", "", err
	}

	return w.s3.PublicURL(posterKey), w.s3.PublicURL(masterKey), nil
}

// startHeartbeat поднимает фоновое продление аренды и возвращает функцию
// остановки.
func (w *Worker) startHeartbeat(
	ctx context.Context, videoPostID int, progress *atomic.Int64, log *slog.Logger,
) func() {
	hbCtx, cancel := context.WithCancel(ctx)
	done := make(chan struct{})

	go func() {
		defer close(done)
		ticker := time.NewTicker(w.cfg.HeartbeatInterval)
		defer ticker.Stop()
		for {
			select {
			case <-hbCtx.Done():
				return
			case <-ticker.C:
				percent := int(progress.Load())
				// Отдельный контекст с таймаутом: heartbeat не должен
				// пережить отмену задачи, но и не должен висеть дольше
				// собственного интервала.
				reqCtx, reqCancel := context.WithTimeout(hbCtx, w.cfg.HeartbeatInterval)
				err := w.api.Heartbeat(reqCtx, videoPostID, &percent)
				reqCancel()
				if err != nil && !errors.Is(err, context.Canceled) {
					// Не фатально сам по себе: пропущенный удар переживём,
					// а серия пропусков закончится тем, что реапер заберёт
					// задачу — и об этом мы всё равно узнаем из его лога.
					log.Warn("heartbeat не прошёл", "error", err)
				}
			}
		}
	}()

	return func() {
		cancel()
		<-done
	}
}

func (w *Worker) ack(ctx context.Context, job queue.Job, log *slog.Logger) {
	// Отдельный контекст: ack нужен даже когда основной уже отменён
	// шатдауном, иначе законченная задача уйдёт на повтор.
	ackCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 10*time.Second)
	defer cancel()
	if err := w.queue.Ack(ackCtx, job.MessageID); err != nil {
		log.ErrorContext(ctx, "не удалось заакать сообщение", "error", err)
	}
}

func extOf(sourceURL string) string {
	ext := path.Ext(sourceURL)
	switch strings.ToLower(ext) {
	case ".mp4", ".mov", ".mkv":
		return strings.ToLower(ext)
	default:
		// Ключ формирует api-server из провалидированного content_type, так
		// что сюда попасть не должно; .mp4 — безопасный запасной вариант.
		return ".mp4"
	}
}
