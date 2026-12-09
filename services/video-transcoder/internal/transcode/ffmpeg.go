// Package transcode — обёртка над ffprobe/ffmpeg.
//
// Один рендишн (площадь кадра до 1920x1080 пикселей в любой ориентации), но
// master-плейлист пишется всегда: клиент
// всегда обращается к master.m3u8, поэтому добавление 360p/720p позже сведётся
// к правке VarStreamMap здесь и полному ре-транскоду — без изменений в
// приложении и без миграции ссылок в БД.
//
// Кодирование — самая дорогая часть всего конвейера, поэтому перед ним
// считается План (см. PlanFor): если исходник уже пригоден к раздаче как есть
// (h264/yuv420p, не выше потолка, вменяемый битрейт, ключевые кадры чаще
// сегмента), видеодорожка не перекодируется, а перекладывается в HLS как есть.
// Это разница между «минуты» и «секунды» — именно так выглядит типичное видео
// с телефона.
package transcode

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"sync"
)

// BadInputError — исходник непригоден: битый контейнер, нет видеодорожки,
// неподдерживаемый кодек. Повтор не поможет, задачу надо сразу валить в fail.
//
// Отделено от инфраструктурных ошибок ровно по причине из api-server (там
// DecompressionBombError → 400, а не 502): «ffmpeg не смог» — это про файл
// пользователя, и ретраить его три раза, сжигая CPU, бессмысленно.
type BadInputError struct {
	// UserMessage уезжает в video_posts.error_message и показывается автору,
	// поэтому он по-русски и без внутренностей ffmpeg.
	UserMessage string
	Err         error
}

func (e *BadInputError) Error() string { return fmt.Sprintf("%s: %v", e.UserMessage, e.Err) }
func (e *BadInputError) Unwrap() error { return e.Err }

// Probe — то, что нужно знать до кодирования.
//
// Кроме размеров и длительности здесь лежат параметры дорожек: по ним PlanFor
// решает, можно ли обойтись без перекодирования.
type Probe struct {
	DurationSeconds float64
	Width           int
	Height          int
	HasAudio        bool

	VideoCodec       string
	VideoProfile     string
	PixFmt           string
	VideoBitrateKbps int
	// FPS — кадров в секунду по метаданным. 0, если ffprobe не смог посчитать
	// (бывает у VFR-записей с экрана); тогда решения по частоте не принимаются.
	FPS float64

	AudioCodec    string
	AudioChannels int
}

type ffprobeOutput struct {
	Format struct {
		Duration string `json:"duration"`
		BitRate  string `json:"bit_rate"`
	} `json:"format"`
	Streams []struct {
		CodecType    string `json:"codec_type"`
		CodecName    string `json:"codec_name"`
		Profile      string `json:"profile"`
		PixFmt       string `json:"pix_fmt"`
		Width        int    `json:"width"`
		Height       int    `json:"height"`
		Channels     int    `json:"channels"`
		BitRate      string `json:"bit_rate"`
		AvgFrameRate string `json:"avg_frame_rate"`
		RFrameRate   string `json:"r_frame_rate"`
		Disposition  struct {
			AttachedPic int `json:"attached_pic"`
		} `json:"disposition"`
	} `json:"streams"`
}

// Inspect читает метаданные исходника.
func Inspect(ctx context.Context, inputPath string) (*Probe, error) {
	cmd := exec.CommandContext(ctx, "ffprobe",
		"-v", "error",
		"-print_format", "json",
		"-show_format",
		"-show_streams",
		inputPath,
	)
	var stdout, stderr strings.Builder
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr

	if err := cmd.Run(); err != nil {
		return nil, &BadInputError{
			UserMessage: "Не удалось прочитать видеофайл — возможно, он повреждён",
			Err:         fmt.Errorf("ffprobe: %w (%s)", err, strings.TrimSpace(stderr.String())),
		}
	}

	var out ffprobeOutput
	if err := json.Unmarshal([]byte(stdout.String()), &out); err != nil {
		return nil, fmt.Errorf("не удалось разобрать вывод ffprobe: %w", err)
	}

	p := &Probe{}
	for _, s := range out.Streams {
		switch s.CodecType {
		case "video":
			// Вшитая обложка (attached_pic) — это картинка, а не видео: у
			// части камер и почти у всех перекодированных телефоном файлов
			// она идёт первым «видеопотоком». Кодировать надо не её, и —
			// важнее — не по ней решать, копируется ли дорожка.
			if s.Disposition.AttachedPic == 1 {
				continue
			}
			// Берём первую настоящую видеодорожку.
			if p.Width == 0 && s.Width > 0 && s.Height > 0 {
				p.Width, p.Height = s.Width, s.Height
				p.VideoCodec = strings.ToLower(s.CodecName)
				p.VideoProfile = s.Profile
				p.PixFmt = strings.ToLower(s.PixFmt)
				p.VideoBitrateKbps = kbps(s.BitRate)
				// avg_frame_rate — фактическая средняя частота; r_frame_rate у
				// файлов с переменной частотой показывает не её, а базу
				// тайминга (нередко 90000), поэтому он только запасной.
				p.FPS = frameRate(s.AvgFrameRate)
				if p.FPS <= 0 {
					p.FPS = frameRate(s.RFrameRate)
				}
			}
		case "audio":
			if !p.HasAudio {
				p.HasAudio = true
				p.AudioCodec = strings.ToLower(s.CodecName)
				p.AudioChannels = s.Channels
			}
		}
	}
	if p.Width == 0 || p.Height == 0 {
		return nil, &BadInputError{
			UserMessage: "В файле нет видеодорожки",
			Err:         errors.New("ffprobe не нашёл видеопоток с размерами"),
		}
	}

	p.DurationSeconds, _ = strconv.ParseFloat(strings.TrimSpace(out.Format.Duration), 64)
	if p.DurationSeconds <= 0 {
		return nil, &BadInputError{
			UserMessage: "Не удалось определить длительность видео",
			Err:         fmt.Errorf("ffprobe вернул duration=%q", out.Format.Duration),
		}
	}

	// У части mp4 битрейт есть только на контейнере. Это оценка сверху (в неё
	// входит звук), и для решения «копировать или нет» её достаточно: ошибка
	// здесь стоит лишнего перекодирования, а не битой раздачи.
	if p.VideoBitrateKbps == 0 {
		p.VideoBitrateKbps = kbps(out.Format.BitRate)
	}
	// Последний рубеж: размер файла на длительность. Без него неизвестный
	// битрейт означал бы 0, а 0 проходит любой потолок — то есть ровно тот
	// файл, про который мы ничего не знаем, копировался бы без единой
	// проверки на вес. Оценка снова сверху (звук и контейнер внутри), так что
	// худшее, чем это грозит, — лишнее перекодирование.
	if p.VideoBitrateKbps == 0 {
		if info, statErr := os.Stat(inputPath); statErr == nil && info.Size() > 0 {
			p.VideoBitrateKbps = int(float64(info.Size()) * 8 / p.DurationSeconds / 1000)
		}
	}
	return p, nil
}

// frameRate разбирает дробь ffprobe вида "30000/1001" или "60/1".
// "0/0" (частота неизвестна) даёт 0.
func frameRate(raw string) float64 {
	num, den, ok := strings.Cut(strings.TrimSpace(raw), "/")
	if !ok {
		v, err := strconv.ParseFloat(strings.TrimSpace(raw), 64)
		if err != nil || v <= 0 {
			return 0
		}
		return v
	}
	n, errN := strconv.ParseFloat(strings.TrimSpace(num), 64)
	d, errD := strconv.ParseFloat(strings.TrimSpace(den), 64)
	if errN != nil || errD != nil || d == 0 || n <= 0 {
		return 0
	}
	return n / d
}

func kbps(raw string) int {
	v, err := strconv.ParseFloat(strings.TrimSpace(raw), 64)
	if err != nil || v <= 0 {
		return 0
	}
	return int(v / 1000)
}

// DurationSecondsRounded — то, что уходит в complete: колонка duration_seconds
// целочисленная. Округляем вверх, чтобы 4.2-секундное видео не стало «4 с»
// с обрезанным хвостом в UI, и никогда не отдаём 0.
func (p *Probe) DurationSecondsRounded() int {
	d := int(math.Ceil(p.DurationSeconds))
	if d < 1 {
		return 1
	}
	return d
}

// OutputDimensions — размеры того, что реально окажется в HLS, при заданных
// потолках. Это ЕДИНСТВЕННЫЙ источник правды о выходном кадре: videoFilters
// подставляет в -vf готовые числа отсюда, а не своё выражение, поэтому
// разъехаться им негде (раньше формула дублировала scale=-2:'min(ih,…)' и
// обязана была меняться вместе с ним).
//
// Потолок — по ЧИСЛУ ПИКСЕЛЕЙ, а не по высоте. Высотой мерить нельзя: у
// вертикального 1080x1920 высота вдвое больше, чем у ландшафтного 1920x1080, а
// пикселей ровно столько же — и стоит он зрителю ровно столько же трафика.
// Потолок по высоте резал обычное видео с телефона до 608x1080, то есть терял
// 44% кадра на самом частом в ленте исходнике. Той же мерой считается потолок
// битрейта (copyBitrateCeilingKbps) — теперь оба правила меряют одним.
//
// maxSide — страховка, а не режим работы: кадр вроде 256x8192 укладывается в
// потолок по пикселям, но выходит за ограничение H.264 Level 4.1 на размер
// кадра, который мы проставляем в -level. На реальный контент не влияет.
//
// Обе стороны округляются до чётного: yuv420p с нечётной стороной не
// кодируется. Апскейла нет — потолки только понижают.
//
// Режим копирования на эту функцию не влияет: копируем мы ровно тогда, когда
// понижать не надо, и тогда формула и так возвращает размеры исходника.
func OutputDimensions(srcWidth, srcHeight, maxPixels, maxSide int) (int, int) {
	if srcWidth <= 0 || srcHeight <= 0 {
		return 0, 0
	}

	// Коэффициент масштабирования — наименьший из требуемых потолками. Считаем
	// его один раз по обоим правилам, а не применяем их по очереди: два
	// последовательных округления до чётного увели бы пропорции сильнее, чем
	// одно.
	scale := 1.0
	if maxPixels > 0 {
		if pixels := float64(srcWidth) * float64(srcHeight); pixels > float64(maxPixels) {
			scale = math.Sqrt(float64(maxPixels) / pixels)
		}
	}
	if maxSide > 0 {
		longest := srcWidth
		if srcHeight > longest {
			longest = srcHeight
		}
		if sideScale := float64(maxSide) / float64(longest); sideScale < scale {
			scale = sideScale
		}
	}
	if scale >= 1 {
		// Понижать не надо — выход равен исходнику побайтно (это и есть случай
		// копирования), поэтому и размеры отдаём исходные, без округления.
		return srcWidth, srcHeight
	}

	return evenDown(int(math.Round(float64(srcWidth) * scale))),
		evenDown(int(math.Round(float64(srcHeight) * scale)))
}

// evenDown — ближайшее чётное не выше заданного, но не меньше 2. Вниз, а не к
// ближайшему: округление вверх могло бы вернуть сторону за потолок, ради
// которого масштабирование и затевалось.
func evenDown(v int) int {
	v -= v % 2
	if v < 2 {
		return 2
	}
	return v
}

type Options struct {
	// MaxPixels — потолок площади кадра (см. OutputDimensions). Именно площади,
	// а не высоты: ориентация не должна менять цену ролика для зрителя.
	// 0 — без ограничения.
	MaxPixels int
	// MaxSide — страховочный потолок длинной стороны, см. OutputDimensions.
	// 0 — без ограничения.
	MaxSide int
	// MaxFPS — потолок частоты кадров. 120/240 fps со slow-mo-режима телефона
	// стоят пропорционально больше битов и никакой ленте не нужны: глаз в
	// вертикальном ролике разницы выше 60 не видит, а трафик растёт вдвое.
	// Исходник выше потолка прореживается фильтром fps (и потому не копируется).
	// 0 — без ограничения.
	MaxFPS          float64
	CRF             int
	Preset          string
	SegmentDuration int
	PosterWidth     int

	// Threads — сколько потоков отдать ffmpeg. Без этого он считает ядра по
	// /proc/cpuinfo и не видит cgroup-квоты контейнера: на хосте с 4 ядрами и
	// `cpus: 2.0` x264 поднимает потоки под 4 ядра, они дерутся за половину
	// процессорного времени, и к чистому оверхеду переключений добавляется
	// буфер кадров на каждый лишний поток. 0 — отдать решение ffmpeg.
	Threads int

	// AllowStreamCopy разрешает не перекодировать пригодный исходник.
	// Выключатель нужен, чтобы в случае жалоб на воспроизведение можно было
	// вернуть гарантированно однородный выход одной переменной окружения.
	AllowStreamCopy bool
	// CopyMaxBitrateKbps — потолок битрейта, при котором копирование ещё
	// выгодно зрителю, ЗАДАННЫЙ ДЛЯ 1080p. Телефон снимает 1080p в 8–20 Мбит/с;
	// отдавать такое в ленту вместо ~4 Мбит/с после CRF 23 значит сэкономить
	// свой CPU за счёт чужого трафика. Для кадров мельче потолок пересчитывается
	// (см. copyBitrateCeilingKbps). 0 — без ограничения.
	CopyMaxBitrateKbps int
}

// Plan — что делать с дорожками исходника.
type Plan struct {
	CopyVideo bool
	CopyAudio bool
	// Reason — почему видеодорожка НЕ копируется. Пусто, если копируется.
	// Уходит в лог: без него «почему это видео кодировалось 6 минут, а
	// соседнее — 8 секунд» выясняется только руками.
	Reason string
}

// h264-профили, которые понимает любой мыслимый плеер. High 10 / 4:2:2 / 4:4:4
// сюда не входят намеренно: они играют не везде, и именно ради этого их стоит
// перекодировать.
var copyableProfiles = map[string]bool{
	"baseline":             true,
	"constrained baseline": true,
	"main":                 true,
	"high":                 true,
}

// copyBitrateReferencePixels — кадр, к которому привязан CopyMaxBitrateKbps.
const copyBitrateReferencePixels = 1920 * 1080

// copyBitrateCeilingKbps — потолок битрейта для конкретного кадра.
//
// Одна константа на все разрешения бесполезна: 10 Мбит/с для 1080p — обычная
// съёмка с телефона, а для 480p — брак кодировщика, который CRF 23 ужал бы в
// разы. Причём именно у низкого разрешения такое и встречается: скринкасты и
// старые камеры пишут маленький кадр с битрейтом «как получится».
//
// Считаем по числу пикселей, а не по высоте: у вертикального 1080x1920 высота
// вдвое больше, чем у ландшафтного 1920x1080, а пикселей ровно столько же — и
// битрейт ему нужен тот же.
//
// Вверх потолок не растёт. Здесь смешаны две задачи: «не раздавать
// расточительно закодированное» (её решает пересчёт вниз) и «не толкать в
// мобильную сеть поток любой тяжести» (её решает то, что выше заданного
// значения мы не поднимаемся ни для какого кадра). Панораме 2560x1080 больше
// битов действительно нужно — но не за счёт зрителя.
func copyBitrateCeilingKbps(width, height, referenceKbps int) int {
	if referenceKbps <= 0 {
		return 0 // потолок снят
	}
	pixels := width * height
	if pixels <= 0 || pixels >= copyBitrateReferencePixels {
		return referenceKbps
	}
	return int(math.Round(float64(referenceKbps) * float64(pixels) / copyBitrateReferencePixels))
}

// canCopyVideo — дешёвая часть решения: всё, что видно из метаданных, без
// повторного чтения файла.
func canCopyVideo(probe *Probe, opts Options) (bool, string) {
	// Потолок считается от размеров ИСХОДНИКА, и это не приближение: копируем
	// мы только то, что не надо понижать, а значит его кадр и есть выходной.
	maxBitrate := copyBitrateCeilingKbps(probe.Width, probe.Height, opts.CopyMaxBitrateKbps)

	switch {
	case !opts.AllowStreamCopy:
		return false, "копирование выключено настройкой"
	case probe.VideoCodec != "h264":
		return false, fmt.Sprintf("кодек %s, а не h264", orUnknown(probe.VideoCodec))
	// Понижение нужно ровно тогда, когда выходной кадр не равен исходному —
	// спрашиваем об этом ту же функцию, что считает сам кадр. Отдельное условие
	// здесь однажды уже разъехалось со смыслом: оно мерило высоту и потому
	// гнало в перекодирование любое вертикальное видео с телефона.
	case needsDownscale(probe, opts):
		outW, outH := OutputDimensions(probe.Width, probe.Height, opts.MaxPixels, opts.MaxSide)
		return false, fmt.Sprintf("нужно понижение %dx%d до %dx%d",
			probe.Width, probe.Height, outW, outH)
	// Неизвестную частоту (FPS == 0) не трогаем: у VFR-записей ffprobe её не
	// даёт, и валить их в перекодирование по незнанию — потеря ровно там, где
	// копирование обычно уместно.
	case opts.MaxFPS > 0 && probe.FPS > opts.MaxFPS:
		return false, fmt.Sprintf("нужно прореживание %.0f к/с до %.0f к/с", probe.FPS, opts.MaxFPS)
	case probe.PixFmt != "yuv420p":
		return false, fmt.Sprintf("пиксельный формат %s, а не yuv420p", orUnknown(probe.PixFmt))
	case !copyableProfiles[strings.ToLower(probe.VideoProfile)]:
		return false, fmt.Sprintf("профиль %s играет не везде", orUnknown(probe.VideoProfile))
	case maxBitrate > 0 && probe.VideoBitrateKbps > maxBitrate:
		return false, fmt.Sprintf("битрейт %d кбит/с выше потолка %d для кадра %dx%d",
			probe.VideoBitrateKbps, maxBitrate, probe.Width, probe.Height)
	}
	return true, ""
}

// canCopyAudio — звук копируем только в том виде, в каком его ждёт HLS:
// aac, не больше стерео. Перекодирование звука стоит единицы секунд, так что
// здесь можно не жадничать.
func canCopyAudio(probe *Probe) bool {
	return probe.HasAudio && probe.AudioCodec == "aac" &&
		probe.AudioChannels > 0 && probe.AudioChannels <= 2
}

func orUnknown(s string) string {
	if strings.TrimSpace(s) == "" {
		return "неизвестен"
	}
	return s
}

// PlanFor решает, перекодировать ли дорожки.
//
// Порядок проверок — от бесплатных к платным: сначала метаданные, и только
// если они прошли, отдельный проход ffprobe за расположением ключевых кадров.
// Он читает пакеты (не декодирует) и только первые keyframeProbeWindow секунд,
// то есть стоит доли секунды против минут кодирования, которые экономит.
func PlanFor(ctx context.Context, inputPath string, probe *Probe, opts Options) Plan {
	ok, reason := canCopyVideo(probe, opts)
	if !ok {
		return Plan{Reason: reason}
	}

	// Резать HLS можно только по ключевым кадрам. Если в исходнике они реже
	// сегмента, копирование даст сегменты произвольной длины — плееру это
	// безразлично, но нам нет: на длинных GOP старт воспроизведения упирается
	// в скачивание целого куска.
	gap, err := maxKeyframeGap(ctx, inputPath, probe.DurationSeconds)
	switch {
	case err != nil:
		return Plan{Reason: fmt.Sprintf("не удалось прочитать ключевые кадры: %v", err)}
	case gap <= 0:
		return Plan{Reason: "не нашли ключевых кадров"}
	case gap > float64(opts.SegmentDuration):
		return Plan{Reason: fmt.Sprintf("ключевые кадры реже сегмента (%.1f с против %d с)",
			gap, opts.SegmentDuration)}
	}

	// Звук копируем, только если в нём нет временных дыр: копирование несёт их
	// в выход как есть, а лечит их фильтр, который без декодирования не
	// применить (см. audioTrackArgs). Перекодирование звука стоит единицы
	// секунд, так что при любом сомнении — включая ошибку ffprobe — выбираем
	// его, а не риск отдать в браузер поток с разрывом.
	copyAudio := canCopyAudio(probe)
	if copyAudio {
		audioGap, audioErr := maxAudioGap(ctx, inputPath, probe.DurationSeconds)
		if audioErr != nil || audioGap > audioGapThresholdSeconds {
			copyAudio = false
		}
	}

	return Plan{CopyVideo: true, CopyAudio: copyAudio}
}

// audioGapThresholdSeconds — с какого провала между соседними звуковыми
// пакетами дорожка считается рваной.
//
// Кадр AAC — это 1024 сэмпла: 23.2 мс на 44.1 кГц, 21.3 мс на 48 кГц. То есть
// у целой дорожки максимальный «промежуток» и есть длина кадра, и порог обязан
// лежать выше него, иначе на перекодирование уедет вообще всё. Сверху его
// ограничивает то, ради чего он существует: MSE в Chrome склеивает соседние
// диапазоны буфера с запасом примерно в два кадра (~46 мс), и всё, что крупнее,
// становится настоящей дырой, через которую hls.js прыгает.
//
// 40 мс — между этими двумя границами: заведомо больше одного кадра на любой
// частоте и заведомо меньше реально наблюдавшихся разрывов (68 и 81 мс).
const audioGapThresholdSeconds = 0.04

// maxAudioGap — самый большой промежуток между соседними пакетами звука.
//
// Окно то же, что у ключевых кадров, и по той же причине: разрыв, который нас
// интересует, сидит в начале файла (это артефакт съёмки или монтажа), а читать
// восьмиминутную дорожку целиком ради одного числа незачем.
func maxAudioGap(ctx context.Context, inputPath string, durationSeconds float64) (float64, error) {
	window := float64(keyframeProbeWindow)
	if durationSeconds > 0 && durationSeconds < window {
		window = durationSeconds
	}

	cmd := exec.CommandContext(ctx, "ffprobe",
		"-v", "error",
		"-select_streams", "a:0",
		"-show_entries", "packet=pts_time",
		"-of", "csv=p=0",
		"-read_intervals", fmt.Sprintf("%%+%d", int(math.Ceil(window))),
		inputPath,
	)
	var stdout, stderr strings.Builder
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr
	if err := cmd.Run(); err != nil {
		return 0, fmt.Errorf("ffprobe: %w (%s)", err, strings.TrimSpace(stderr.String()))
	}

	return maxGapFromTimeCSV(stdout.String()), nil
}

// maxGapFromTimeCSV разбирает вывод `ffprobe -show_entries packet=pts_time
// -of csv=p=0`: по строке на пакет, вида "1.443444," — csv=p=0 оставляет
// хвостовую запятую, поэтому значение берётся до неё.
//
// Вынесено отдельно ради теста, как и его видео-двойник. Меньше двух пакетов —
// промежутка не существует, возвращаем 0 (то есть «дыр нет»): звук из одного
// пакета не тот случай, ради которого стоит гнать файл в перекодирование.
func maxGapFromTimeCSV(out string) float64 {
	var times []float64
	for _, line := range strings.Split(out, "\n") {
		line = strings.TrimSpace(line)
		if line == "" {
			continue
		}
		field, _, _ := strings.Cut(line, ",")
		t, err := strconv.ParseFloat(strings.TrimSpace(field), 64)
		if err != nil {
			// pts_time=N/A — такой пакет просто не участвует в расчёте.
			continue
		}
		times = append(times, t)
	}
	if len(times) < 2 {
		return 0
	}
	// Звук приходит в порядке представления, но сортировка стоит копейки и
	// страхует от контейнеров с перемешанными пакетами.
	sort.Float64s(times)

	maxGap := 0.0
	for i := 1; i < len(times); i++ {
		if gap := times[i] - times[i-1]; gap > maxGap {
			maxGap = gap
		}
	}
	return maxGap
}

// keyframeProbeWindow — сколько секунд от начала смотреть на ключевые кадры.
// Структура GOP у файла с камеры или из редактора постоянна на всём ролике,
// так что читать восьмиминутное видео целиком ради этого нечего.
const keyframeProbeWindow = 120

// maxKeyframeGap — самый большой промежуток между ключевыми кадрами в начале
// файла, в секундах.
func maxKeyframeGap(ctx context.Context, inputPath string, durationSeconds float64) (float64, error) {
	window := float64(keyframeProbeWindow)
	if durationSeconds > 0 && durationSeconds < window {
		window = durationSeconds
	}

	cmd := exec.CommandContext(ctx, "ffprobe",
		"-v", "error",
		"-select_streams", "v:0",
		// Пакеты, а не кадры: -show_frames заставил бы ffprobe декодировать
		// видео, то есть выполнить примерно половину работы транскодера ради
		// одного числа. Флаг K в пакете и так помечает ключевой кадр.
		"-show_entries", "packet=pts_time,flags",
		"-of", "csv=p=0",
		"-read_intervals", fmt.Sprintf("%%+%d", int(math.Ceil(window))),
		inputPath,
	)
	var stdout, stderr strings.Builder
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr
	if err := cmd.Run(); err != nil {
		return 0, fmt.Errorf("ffprobe: %w (%s)", err, strings.TrimSpace(stderr.String()))
	}

	return maxGapFromPacketCSV(stdout.String(), window), nil
}

// maxGapFromPacketCSV разбирает вывод `ffprobe -show_entries packet=pts_time,flags
// -of csv=p=0`: по строке на пакет, вида "1.234000,K__".
//
// Вынесено отдельной функцией ради теста: формат стабилен, но разбирать его в
// одной куче с запуском процесса значит не проверить ни хвост, ни пакеты без
// pts, которых в реальных файлах хватает.
func maxGapFromPacketCSV(out string, window float64) float64 {
	var keyTimes []float64
	for _, line := range strings.Split(out, "\n") {
		line = strings.TrimSpace(line)
		if line == "" {
			continue
		}
		parts := strings.Split(line, ",")
		if len(parts) < 2 || !strings.Contains(parts[1], "K") {
			continue
		}
		t, err := strconv.ParseFloat(strings.TrimSpace(parts[0]), 64)
		if err != nil {
			// pts_time=N/A встречается у части контейнеров; такой пакет
			// просто не участвует в расчёте.
			continue
		}
		keyTimes = append(keyTimes, t)
	}
	if len(keyTimes) == 0 {
		return 0
	}
	// Пакеты приходят в порядке dts, а не pts — на B-кадрах это разные
	// порядки. Сортируем, иначе разница соседних значений может уйти в минус.
	sort.Float64s(keyTimes)

	if len(keyTimes) == 1 {
		// Один ключевой кадр на всё окно — это и есть GOP длиннее окна.
		return window
	}
	maxGap := 0.0
	for i := 1; i < len(keyTimes); i++ {
		if gap := keyTimes[i] - keyTimes[i-1]; gap > maxGap {
			maxGap = gap
		}
	}
	// Хвост окна: если после последнего ключевого кадра до конца окна прошло
	// больше, чем самый большой промежуток внутри, — считаем по хвосту.
	if tail := window - keyTimes[len(keyTimes)-1]; tail > maxGap {
		maxGap = tail
	}
	return maxGap
}

// ProgressFunc вызывается по мере кодирования: percent 0..100.
type ProgressFunc func(percent int)

// HLS кодирует исходник в HLS-набор внутри outDir.
// Возвращает путь к master-плейлисту.
func HLS(
	ctx context.Context, inputPath, outDir string,
	probe *Probe, opts Options, plan Plan, onProgress ProgressFunc,
) (string, error) {
	if err := os.MkdirAll(outDir, 0o755); err != nil {
		return "", err
	}

	// Дорожки без звука — обычное дело (немой рендер, видео с дрона).
	// Указать в var_stream_map несуществующий a:0 значит гарантированно
	// уронить ffmpeg, поэтому карта строится по факту.
	varStreamMap := "v:0"
	if probe.HasAudio {
		varStreamMap = "v:0,a:0"
	}
	audioArgs := audioTrackArgs(probe, plan)

	args := []string{
		"-hide_banner",
		"-nostdin", // без него ffmpeg в контейнере может залипнуть на чтении stdin
		"-y",
		"-loglevel", "error",
	}
	if opts.Threads > 0 {
		// Позиция значима: до -i это опция ВХОДА, то есть декодера. Энкодеру
		// нужен свой такой же после -i — его ставит videoArgs.
		args = append(args, "-threads", strconv.Itoa(opts.Threads))
	}
	args = append(args,
		"-i", inputPath,
		// Прогресс машинно-читаемым потоком в stdout вместо парсинга
		// «человеческого» stderr: формат key=value стабилен между версиями,
		// а stderr — нет.
		"-progress", "pipe:1",
		"-nostats",
	)
	args = append(args, videoArgs(probe, opts, plan)...)
	args = append(args, audioArgs...)
	args = append(args,
		"-f", "hls",
		"-hls_time", strconv.Itoa(opts.SegmentDuration),
		"-hls_playlist_type", "vod",
		"-hls_flags", "independent_segments",
		"-hls_segment_filename", filepath.Join(outDir, "v%v", "seg_%04d.ts"),
		"-master_pl_name", "master.m3u8",
		"-var_stream_map", varStreamMap,
		filepath.Join(outDir, "v%v", "index.m3u8"),
	)

	if err := run(ctx, args, probe.DurationSeconds, onProgress); err != nil {
		return "", err
	}

	master := filepath.Join(outDir, "master.m3u8")
	if _, err := os.Stat(master); err != nil {
		return "", fmt.Errorf("ffmpeg отработал, но master.m3u8 не создан: %w", err)
	}
	// Намеренно best-effort: неверный BANDWIDTH — это плохая подсказка плееру,
	// а сорванный здесь транскод — потерянное видео. Не тот размен.
	_ = finalizeMaster(master, probe, opts, plan)
	return master, nil
}

// finalizeMaster доводит master.m3u8 до пригодного плееру вида: проставляет
// фактические битрейты, а если ffmpeg не описал НИ ОДНОГО варианта — описывает
// их сам.
//
// Битрейты. ffmpeg пишет master ДО кодирования и складывает BANDWIDTH из
// номинальных битрейтов дорожек. При CRF у видеодорожки номинального битрейта
// нет вовсе (bit_rate = 0), поэтому в манифест уезжает один только звук плюс
// 10%: при `-b:a 128k` это ровно 140800 бит/с на поток, который реально идёт
// 1–3 Мбит/с.
//
// По RFC 8216 §4.3.4.2 BANDWIDTH обязан быть ПИКОВЫМ битрейтом сегмента, а
// AVERAGE-BANDWIDTH — средним по всей раздаче. И то и другое считается точно,
// когда сегменты уже лежат на диске, — поэтому правим постфактум, а не
// подсовываем ffmpeg фиктивный -b:v.
//
// Пока рендишн один, цена ошибки — кривая оценка буфера на старте. Как только
// появится второй, по этому же числу пойдёт ВЫБОР качества, и одинаковые
// «140800» у всех дорожек сделают его случайным.
//
// Пустой master. Та же нулевая сумма имеет второе, куда более грубое
// последствие: в ffmpeg 6.x (alpine 3.21) create_master_playlist при нулевой
// полосе не пишет вариант ВООБЩЕ, ограничиваясь предупреждением
//
//	Bandwidth info not available, set audio and video bitrates
//
// которое `-loglevel error` прячет. У немого ролика звуковой дорожки нет, при
// CRF нет и видеобитрейта — сумма ровно ноль, и на выходе master из двух строк
// заголовка: сегменты на месте, плеер не играет ничего. Со звуком слагаемое
// ненулевое, поэтому баг проявляется только на немых видео и только там, где
// исходник не скопирован (при копировании битрейт наследуется от входа).
// В ffmpeg 7.x полоса берётся из CPB-свойств x264 и вариант пишется, но
// полагаться на версию в образе нельзя — поэтому вариант достраивается здесь.
func finalizeMaster(masterPath string, probe *Probe, opts Options, plan Plan) error {
	raw, err := os.ReadFile(masterPath)
	if err != nil {
		return err
	}
	dir := filepath.Dir(masterPath)
	lines := strings.Split(string(raw), "\n")

	described := 0
	for i, line := range lines {
		if !strings.HasPrefix(strings.TrimSpace(line), "#EXT-X-STREAM-INF:") {
			continue
		}
		// Считаем найденные записи, а не успешно исправленные: вариант с
		// неудавшимся пересчётом битрейта всё равно описан, и дописывать его
		// второй раз нельзя.
		described++
		// URI варианта — первая следующая непустая строка, не являющаяся тегом.
		uri := ""
		for j := i + 1; j < len(lines); j++ {
			candidate := strings.TrimSpace(lines[j])
			if candidate == "" || strings.HasPrefix(candidate, "#") {
				continue
			}
			uri = candidate
			break
		}
		if uri == "" {
			continue
		}
		peak, average, err := variantBitrates(filepath.Join(dir, filepath.FromSlash(uri)))
		if err != nil || peak <= 0 {
			continue
		}
		lines[i] = setStreamInfBandwidth(line, peak, average)
	}

	if described == 0 {
		lines = appendVariantEntries(lines, dir, probe, opts, plan)
	}

	return os.WriteFile(masterPath, []byte(strings.Join(lines, "\n")), 0o644)
}

// appendVariantEntries описывает в master каждый вариант, найденный на диске.
//
// Вызывается только когда ffmpeg не описал ни одного (см. finalizeMaster).
// Источник истины по составу — сами плейлисты в outDir, а не var_stream_map:
// в master попадает ровно то, что реально записано и будет загружено в бакет.
func appendVariantEntries(lines []string, dir string, probe *Probe, opts Options, plan Plan) []string {
	playlists, err := filepath.Glob(filepath.Join(dir, "v*", "index.m3u8"))
	if err != nil || len(playlists) == 0 {
		return lines
	}
	sort.Strings(playlists)

	// Хвостовые пустые строки мешают дописывать: URI обязан идти строкой
	// непосредственно за своим #EXT-X-STREAM-INF.
	for len(lines) > 0 && strings.TrimSpace(lines[len(lines)-1]) == "" {
		lines = lines[:len(lines)-1]
	}

	// Те же размеры, что уходят в БД для верстки плитки (см. worker.uploadResult):
	// OutputDimensions — единственный источник истины о выходном кадре.
	outW, outH := OutputDimensions(probe.Width, probe.Height, opts.MaxPixels, opts.MaxSide)

	for _, playlist := range playlists {
		uri, relErr := filepath.Rel(dir, playlist)
		if relErr != nil {
			continue
		}
		peak, average, bitrateErr := variantBitrates(playlist)
		if bitrateErr != nil || peak <= 0 {
			// BANDWIDTH обязателен (RFC 8216 §4.3.4.2), и подставить сюда
			// правдоподобное число значит соврать плееру о буфере. Лучше не
			// описать вариант, чем описать неверно: пустой master — уже
			// диагностируемый симптом, а кривой играет через раз.
			continue
		}

		attrs := []string{"BANDWIDTH=" + strconv.Itoa(peak)}
		if average > 0 {
			attrs = append(attrs, "AVERAGE-BANDWIDTH="+strconv.Itoa(average))
		}
		if outW > 0 && outH > 0 {
			attrs = append(attrs, fmt.Sprintf("RESOLUTION=%dx%d", outW, outH))
		}
		// CODECS — только для своего кодирования, где профиль и уровень задали
		// мы сами. У скопированной дорожки они приходят из чужого файла, а
		// ВРАНЬЁ в CODECS хуже его отсутствия: плеер готовит по нему декодер,
		// тогда как без атрибута он разберёт кодек из первого сегмента.
		if !plan.CopyVideo {
			attrs = append(attrs, `CODECS="`+x264CodecTag+`"`)
		}

		lines = append(lines,
			"#EXT-X-STREAM-INF:"+strings.Join(attrs, ","),
			filepath.ToSlash(uri),
		)
	}

	return append(lines, "")
}

// variantBitrates считает пиковый и средний битрейт варианта по его плейлисту.
func variantBitrates(playlistPath string) (peak int, average int, err error) {
	raw, err := os.ReadFile(playlistPath)
	if err != nil {
		return 0, 0, err
	}
	dir := filepath.Dir(playlistPath)

	var totalBytes int64
	var totalSeconds float64
	pendingDuration := 0.0

	for _, line := range strings.Split(string(raw), "\n") {
		line = strings.TrimSpace(line)
		if line == "" {
			continue
		}
		if value, ok := strings.CutPrefix(line, "#EXTINF:"); ok {
			value, _, _ = strings.Cut(value, ",")
			pendingDuration, _ = strconv.ParseFloat(strings.TrimSpace(value), 64)
			continue
		}
		if strings.HasPrefix(line, "#") {
			continue
		}
		// Строка сегмента: считается только вместе с предшествующим EXTINF.
		if pendingDuration <= 0 {
			continue
		}
		info, statErr := os.Stat(filepath.Join(dir, filepath.FromSlash(line)))
		if statErr == nil && info.Size() > 0 {
			totalBytes += info.Size()
			totalSeconds += pendingDuration
			// Короткий хвостовой сегмент даёт завышенный «пик» на шуме
			// округления, поэтому в пик идут только полноразмерные куски.
			if bitrate := int(float64(info.Size()) * 8 / pendingDuration); bitrate > peak &&
				pendingDuration >= 1 {
				peak = bitrate
			}
		}
		pendingDuration = 0
	}

	if totalSeconds > 0 {
		average = int(float64(totalBytes) * 8 / totalSeconds)
	}
	if peak < average {
		peak = average
	}
	return peak, average, nil
}

// setStreamInfBandwidth заменяет BANDWIDTH и AVERAGE-BANDWIDTH в строке
// #EXT-X-STREAM-INF, сохраняя остальные атрибуты и их порядок.
func setStreamInfBandwidth(line string, peak, average int) string {
	const tag = "#EXT-X-STREAM-INF:"
	idx := strings.Index(line, tag)
	if idx < 0 {
		return line
	}
	attrs := splitAttributes(line[idx+len(tag):])

	out := make([]string, 0, len(attrs)+1)
	seenAverage := false
	for _, attr := range attrs {
		name, _, _ := strings.Cut(attr, "=")
		switch strings.TrimSpace(name) {
		case "BANDWIDTH":
			out = append(out, "BANDWIDTH="+strconv.Itoa(peak))
			// AVERAGE-BANDWIDTH принято ставить сразу за BANDWIDTH; если он в
			// строке уже был, ниже он будет пропущен, а не продублирован.
			if average > 0 && !seenAverage {
				out = append(out, "AVERAGE-BANDWIDTH="+strconv.Itoa(average))
				seenAverage = true
			}
		case "AVERAGE-BANDWIDTH":
			if average > 0 && !seenAverage {
				out = append(out, "AVERAGE-BANDWIDTH="+strconv.Itoa(average))
				seenAverage = true
			}
		default:
			out = append(out, attr)
		}
	}
	return line[:idx] + tag + strings.Join(out, ",")
}

// splitAttributes режет список атрибутов по запятым, НЕ считая запятые внутри
// кавычек: CODECS="avc1.640029,mp4a.40.2" — один атрибут, а наивный Split
// развалил бы его надвое и испортил манифест.
func splitAttributes(s string) []string {
	var attrs []string
	depth := false
	start := 0
	for i, r := range s {
		switch r {
		case '"':
			depth = !depth
		case ',':
			if !depth {
				attrs = append(attrs, strings.TrimSpace(s[start:i]))
				start = i + 1
			}
		}
	}
	if tail := strings.TrimSpace(s[start:]); tail != "" {
		attrs = append(attrs, tail)
	}
	return attrs
}

// videoFilters — цепочка -vf для перекодирования, в порядке применения.
//
// Каждый фильтр ставится только если он реально что-то меняет: на исходнике
// ровно в потолок scale прогнал бы каждый кадр через swscale впустую, а fps —
// через свой буфер.
//
// Прореживание идёт ПЕРЕД масштабированием: так swscale получает вдвое меньше
// кадров (у 120 к/с — вчетверо), и самая дорогая часть цепочки работает по
// тому, что действительно попадёт в выход.
func videoFilters(probe *Probe, opts Options) []string {
	var filters []string
	if opts.MaxFPS > 0 && probe.FPS > opts.MaxFPS {
		// Фильтр fps, а не -r: он дублирует и выбрасывает кадры по времени
		// показа, то есть корректно работает и с переменной частотой, тогда
		// как -r у VFR-исходника съезжает по звуку.
		filters = append(filters, fmt.Sprintf("fps=%s",
			strconv.FormatFloat(opts.MaxFPS, 'f', -1, 64)))
	}
	if needsDownscale(probe, opts) {
		// Готовые числа из OutputDimensions, а не выражение вида
		// scale=-2:'min(ih,…)': то выражение приходилось повторять формулой на
		// стороне Go (приложению нужны размеры до старта плеера), и два
		// описания одного кадра могли разъехаться. Теперь описание одно.
		// Апскейла нет — OutputDimensions только понижает.
		outW, outH := OutputDimensions(probe.Width, probe.Height, opts.MaxPixels, opts.MaxSide)
		filters = append(filters, fmt.Sprintf("scale=%d:%d", outW, outH))
	}
	return filters
}

// needsDownscale — нужен ли фильтр масштабирования: выходной кадр отличается от
// исходного. Один предикат на решение о копировании и на -vf, чтобы они не
// могли разойтись.
func needsDownscale(probe *Probe, opts Options) bool {
	if probe.Width <= 0 || probe.Height <= 0 {
		return false
	}
	outW, outH := OutputDimensions(probe.Width, probe.Height, opts.MaxPixels, opts.MaxSide)
	return outW != probe.Width || outH != probe.Height
}

// Профиль и уровень x264 вынесены в константы, потому что по ним же собирается
// атрибут CODECS в master-плейлисте (см. x264CodecTag и appendVariantEntries).
// Разъехавшись, флаг кодирования и манифест заставили бы плеер готовить декодер
// не под тот поток.
const (
	x264Profile = "high"
	x264Level   = "4.1"
	// x264CodecTag — тот же профиль и уровень в записи RFC 6381 §3.3:
	// High (0x64), без constraint-флагов (0x00), уровень 4.1 (0x29).
	// Литерал, а не вычисление по таблице: значения выше фиксированы, и одну
	// строку проще проверить глазами, чем отображение профилей в idc.
	x264CodecTag = "avc1.640029"
)

// videoArgs — параметры видеодорожки: либо копирование, либо x264.
func videoArgs(probe *Probe, opts Options, plan Plan) []string {
	if plan.CopyVideo {
		// Ни -vf, ни -pix_fmt, ни -force_key_frames: любой из них включил бы
		// декодирование и обесценил бы всю затею. Резать HLS по существующим
		// ключевым кадрам ffmpeg умеет сам, а что они достаточно частые —
		// проверено в PlanFor.
		return []string{"-c:v", "copy"}
	}

	args := make([]string, 0, 20)
	if filters := videoFilters(probe, opts); len(filters) > 0 {
		args = append(args, "-vf", strings.Join(filters, ","))
	}
	if opts.Threads > 0 {
		// Энкодерный -threads, в отличие от того, что HLS ставит до -i:
		// без него x264 берёт число ядер из /proc/cpuinfo, то есть ядра
		// хоста, и планирует работу под вдвое большие ресурсы, чем ему
		// отдала cgroup.
		args = append(args, "-threads", strconv.Itoa(opts.Threads))
	}
	args = append(args,
		"-c:v", "libx264",
		"-preset", opts.Preset,
		"-crf", strconv.Itoa(opts.CRF),
		"-profile:v", x264Profile,
		"-level", x264Level,
		"-pix_fmt", "yuv420p",

		// Ключевой кадр ровно на границе сегмента. Без этого ffmpeg режет по
		// ближайшему keyframe, длительности сегментов пляшут, и переключение
		// качества (когда появится вторая дорожка) идёт с рывком.
		"-force_key_frames", fmt.Sprintf("expr:gte(t,n_forced*%d)", opts.SegmentDuration),
		"-sc_threshold", "0",
	)
	return args
}

// audioTrackArgs — параметры звуковой дорожки.
//
// Фильтр aresample=async=1 стоит здесь не ради частоты дискретизации, а ради
// РАЗРЫВОВ во времени. Часть исходников (снято/смонтировано на телефоне)
// приходит с дырой в самом начале звука: один кадр AAC на PTS 0, дальше провал
// в 40–80 мс, и только потом непрерывная дорожка. Без async=1 ffmpeg честно
// переносит этот разрыв в выход, и HLS получает сегмент, где звук на несколько
// кадров короче картинки.
//
// Нативным плеерам (ExoPlayer, AVPlayer) это безразлично — они разбирают TS
// сами. А вот в браузере hls.js собирает буфер через MSE: дыра рвёт склеенный
// buffered на два диапазона, GapController упирается в неё, ловит
// bufferStalledError и ПЕРЕПРЫГИВАЕТ на начало следующего целого диапазона —
// то есть на второй сегмент. Симптом: видео стартует с шестой секунды в
// браузере и нормально в приложении.
//
// async=1 заполняет такие провалы тишиной, first_pts=0 прибивает начало
// дорожки к нулю. На здоровом исходнике оба — no-op, поэтому фильтр ставится
// всегда, а не по результатам проверки.
//
// Применить его к копируемой дорожке нельзя (фильтр требует декодирования),
// поэтому исходник с дырой в звуке отправляется на перекодирование — см.
// hasAudioGap в PlanFor.
func audioTrackArgs(probe *Probe, plan Plan) []string {
	if !probe.HasAudio {
		return []string{"-an"}
	}
	if plan.CopyAudio {
		return []string{"-c:a", "copy"}
	}
	return []string{
		"-af", "aresample=async=1:first_pts=0",
		"-c:a", "aac", "-b:a", "128k", "-ac", "2",
	}
}

// Poster вытаскивает кадр из середины и сохраняет его в webp.
//
// Середина, а не первый кадр: первые кадры часто чёрные (затемнение,
// автофокус камеры), и лента получилась бы из чёрных прямоугольников.
func Poster(ctx context.Context, inputPath, destPath string, probe *Probe, opts Options) error {
	seek := probe.DurationSeconds / 2

	args := []string{
		"-hide_banner", "-nostdin", "-y", "-loglevel", "error",
		// Один кадр не параллелится, а лишние потоки libavcodec — это лишние
		// буферы кадров на процесс, который живёт секунду.
		"-threads", "1",
		// -ss до -i — быстрый поиск по ключевым кадрам: на гигабайтном файле
		// это доли секунды против декодирования половины видео.
		"-ss", strconv.FormatFloat(seek, 'f', 3, 64),
		"-i", inputPath,
		"-frames:v", "1",
		"-vf", fmt.Sprintf("scale='min(iw,%d)':-2", opts.PosterWidth),
		"-c:v", "libwebp",
		"-quality", "80",
		"-compression_level", "6",
		destPath,
	}
	if err := run(ctx, args, 0, nil); err != nil {
		return err
	}
	if info, err := os.Stat(destPath); err != nil || info.Size() == 0 {
		return fmt.Errorf("постер не создан: %v", err)
	}
	return nil
}

// run запускает ffmpeg, разбирая -progress из stdout и копя stderr для лога.
func run(ctx context.Context, args []string, totalSeconds float64, onProgress ProgressFunc) error {
	cmd := exec.CommandContext(ctx, "ffmpeg", args...)

	stdout, err := cmd.StdoutPipe()
	if err != nil {
		return err
	}
	var stderr strings.Builder
	cmd.Stderr = &stderr

	if err := cmd.Start(); err != nil {
		return fmt.Errorf("не удалось запустить ffmpeg: %w", err)
	}

	var wg sync.WaitGroup
	wg.Add(1)
	go func() {
		defer wg.Done()
		scanner := bufio.NewScanner(stdout)
		for scanner.Scan() {
			if onProgress == nil || totalSeconds <= 0 {
				continue
			}
			line := scanner.Text()
			// Формат -progress: по строке key=value, блок закрывается
			// progress=continue|end. Нас интересует только позиция.
			value, ok := strings.CutPrefix(line, "out_time_us=")
			if !ok {
				continue
			}
			us, err := strconv.ParseFloat(strings.TrimSpace(value), 64)
			if err != nil {
				continue
			}
			percent := int((us / 1e6) / totalSeconds * 100)
			if percent < 0 {
				percent = 0
			}
			// 100 ставит уже complete: показать «100%» и продолжить
			// заливать в S3 ещё минуту — худшее, что можно сделать с
			// индикатором прогресса.
			if percent > 99 {
				percent = 99
			}
			onProgress(percent)
		}
	}()

	waitErr := cmd.Wait()
	wg.Wait()

	if waitErr != nil {
		if ctx.Err() != nil {
			return fmt.Errorf("ffmpeg прерван: %w", ctx.Err())
		}
		return &BadInputError{
			UserMessage: "Не удалось обработать видео — проверьте файл и попробуйте загрузить заново",
			Err:         fmt.Errorf("ffmpeg: %w (%s)", waitErr, tail(stderr.String(), 2000)),
		}
	}
	return nil
}

func tail(s string, n int) string {
	s = strings.TrimSpace(s)
	if len(s) <= n {
		return s
	}
	return "..." + s[len(s)-n:]
}
