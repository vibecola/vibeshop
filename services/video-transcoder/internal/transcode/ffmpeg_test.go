package transcode

import (
	"fmt"
	"math"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// maxPixels по умолчанию — площадь кадра 1080p. Потолок задан площадью, а не
// высотой, именно чтобы ориентация не меняла судьбу ролика.
const testMaxPixels = 1920 * 1080

// OutputDimensions — единственный источник правды о выходном кадре: те же числа
// уходят и в -vf, и в api-server. Разъехавшись с реальностью, функция отдаст
// приложению пропорции, под которые оно зарезервирует не то место в ленте, и
// заметить это можно будет только глазами на живом ролике.
func TestOutputDimensions(t *testing.T) {
	cases := []struct {
		name               string
		srcW, srcH         int
		maxPixels, maxSide int
		wantW, wantH       int
	}{
		{"ниже потолка — как есть", 1280, 720, testMaxPixels, 4096, 1280, 720},
		{"ровно потолок", 1920, 1080, testMaxPixels, 4096, 1920, 1080},
		{"понижение 4K до 1080p", 3840, 2160, testMaxPixels, 4096, 1920, 1080},

		// Главное свойство потолка по площади: вертикальное видео с телефона
		// проходит нетронутым. Пикселей у 1080x1920 ровно столько же, сколько у
		// ландшафтного 1920x1080, и зрителю оно стоит столько же трафика.
		// Потолок по высоте резал его до 608x1080, теряя 44% кадра.
		{"вертикальный 1080x1920 не трогаем", 1080, 1920, testMaxPixels, 4096, 1080, 1920},
		// А вертикальный 4K понизить всё же надо — но до вертикального же
		// 1080x1920, а не до 608x1080.
		{"вертикальный 4K понижается в свою ориентацию", 2160, 3840, testMaxPixels, 4096, 1080, 1920},

		// Апскейла нет: ролик ниже потолка остаётся своего размера, иначе
		// раздулся бы битрейт без единого нового пикселя информации.
		{"апскейла нет", 640, 360, testMaxPixels, 4096, 640, 360},
		{"квадрат ниже потолка", 1440, 1440, testMaxPixels, 4096, 1440, 1440},
		// 2048*2048 = 4.2 Мпикс — выше потолка, понижается до ~1440x1440.
		{"квадрат выше потолка", 2048, 2048, testMaxPixels, 4096, 1440, 1440},
		// Ультраширокая панорама: 2.76 Мпикс против потолка 2.07 — слегка
		// ужимается, и это правильно, площадь и есть цена для зрителя.
		{"ультраширокий кадр ужимается по площади", 2560, 1080, testMaxPixels, 4096, 2216, 934},

		// Страховка по стороне: площадь в потолок укладывается (2.09 Мпикс),
		// но 8192 не проигрывается на level 4.1, который мы сами проставляем.
		{"патологическая вытянутость режется по стороне", 256, 8192, testMaxPixels, 4096, 128, 4096},
		{"maxSide=0 снимает страховку", 256, 8192, 0, 0, 256, 8192},

		// Потолок снят — понижать не от чего.
		{"maxPixels=0 отключает потолок", 3840, 2160, 0, 4096, 3840, 2160},
		// Битый ffprobe: лучше отдать нули (api-server их не запишет), чем
		// поделить на ноль или сохранить бессмысленные размеры.
		{"нулевой вход", 0, 0, testMaxPixels, 4096, 0, 0},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			gotW, gotH := OutputDimensions(tc.srcW, tc.srcH, tc.maxPixels, tc.maxSide)
			if gotW != tc.wantW || gotH != tc.wantH {
				t.Errorf("OutputDimensions(%d, %d, %d, %d) = %dx%d, ожидалось %dx%d",
					tc.srcW, tc.srcH, tc.maxPixels, tc.maxSide, gotW, gotH, tc.wantW, tc.wantH)
			}
		})
	}
}

// Выход обязан укладываться в потолки — иначе масштабирование бессмысленно.
func TestOutputDimensionsRespectsCaps(t *testing.T) {
	const maxSide = 4096
	srcs := [][2]int{{3840, 2160}, {2160, 3840}, {2560, 1080}, {256, 8192}, {8192, 256}, {4000, 4000}}
	for _, src := range srcs {
		w, h := OutputDimensions(src[0], src[1], testMaxPixels, maxSide)
		if w*h > testMaxPixels {
			t.Errorf("%dx%d -> %dx%d: площадь %d выше потолка %d",
				src[0], src[1], w, h, w*h, testMaxPixels)
		}
		if w > maxSide || h > maxSide {
			t.Errorf("%dx%d -> %dx%d: сторона выше потолка %d", src[0], src[1], w, h, maxSide)
		}
		if w%2 != 0 || h%2 != 0 {
			t.Errorf("%dx%d -> %dx%d: нечётная сторона, yuv420p так не кодируется",
				src[0], src[1], w, h)
		}
	}
}

// Пропорции обязаны сохраняться — ради них потолок и считается коэффициентом.
func TestOutputDimensionsKeepsAspect(t *testing.T) {
	for _, src := range [][2]int{{3840, 2160}, {2160, 3840}, {1920, 800}, {720, 1280}, {2560, 1080}} {
		w, h := OutputDimensions(src[0], src[1], testMaxPixels, 4096)
		srcAspect := float64(src[0]) / float64(src[1])
		outAspect := float64(w) / float64(h)
		// Допуск — округление сторон до чётного пикселя.
		if diff := srcAspect - outAspect; diff > 0.01 || diff < -0.01 {
			t.Errorf("%dx%d -> %dx%d: пропорции разъехались (%.4f против %.4f)",
				src[0], src[1], w, h, srcAspect, outAspect)
		}
	}
}

// Пригодный исходник — типичное видео с телефона: h264 High, yuv420p, 1080p,
// умеренный битрейт. Отдельные поля портятся в подтестах ниже.
func goodProbe() *Probe {
	return &Probe{
		DurationSeconds:  480,
		Width:            1920,
		Height:           1080,
		VideoCodec:       "h264",
		VideoProfile:     "High",
		PixFmt:           "yuv420p",
		VideoBitrateKbps: 5000,
		FPS:              30,
		HasAudio:         true,
		AudioCodec:       "aac",
		AudioChannels:    2,
	}
}

func defaultOpts() Options {
	return Options{
		MaxPixels:          testMaxPixels,
		MaxSide:            4096,
		MaxFPS:             60,
		SegmentDuration:    6,
		AllowStreamCopy:    true,
		CopyMaxBitrateKbps: 10000,
	}
}

// canCopyVideo — единственное место, где решается, потратит ли воркер минуты
// CPU или секунды. Ошибка в сторону «копируем» отдаёт зрителю дорожку, которую
// его плеер может не проиграть, поэтому проверяем каждый отказ поимённо.
func TestCanCopyVideo(t *testing.T) {
	cases := []struct {
		name    string
		mutate  func(*Probe, *Options)
		wantOK  bool
		wantSub string // фрагмент причины отказа
	}{
		{"типичное видео с телефона копируется", func(*Probe, *Options) {}, true, ""},
		{
			"hevc не копируем", // в .ts его понимают далеко не все плееры
			func(p *Probe, _ *Options) { p.VideoCodec = "hevc" },
			false, "hevc",
		},
		{
			"vp9 не копируем",
			func(p *Probe, _ *Options) { p.VideoCodec = "vp9" },
			false, "vp9",
		},
		{
			"выше потолка — нужно понижение",
			func(p *Probe, _ *Options) { p.Width, p.Height = 3840, 2160 },
			false, "понижение",
		},
		{
			"ровно потолок ещё копируется",
			func(p *Probe, _ *Options) { p.Width, p.Height = 1920, 1080 },
			true, "",
		},
		{
			"ниже потолка копируется — апскейлить нечего",
			func(p *Probe, _ *Options) { p.Width, p.Height = 1280, 720; p.VideoBitrateKbps = 3000 },
			true, "",
		},
		{
			// Тот же битрейт, что нормален для 1080p, на 720p означает
			// расточительный кодировщик: потолок пересчитан по числу пикселей.
			"720p с битрейтом от 1080p перекодируем",
			func(p *Probe, _ *Options) { p.Width, p.Height = 1280, 720; p.VideoBitrateKbps = 9000 },
			false, "битрейт",
		},
		{
			"480p с нормальным для себя битрейтом копируется",
			func(p *Probe, _ *Options) { p.Width, p.Height = 854, 480; p.VideoBitrateKbps = 1500 },
			true, "",
		},
		{
			// Скринкаст или старая камера: маленький кадр, битрейт «как
			// получится». Ровно тот случай, ради которого потолок перестал быть
			// плоской константой.
			"480p со скринкастовым битрейтом перекодируем",
			func(p *Probe, _ *Options) { p.Width, p.Height = 854, 480; p.VideoBitrateKbps = 9000 },
			false, "битрейт",
		},
		{
			// Самый частый исходник в ленте, и ради него всё и затевалось:
			// пикселей столько же, сколько у ландшафтного 1080p, значит и
			// понижать нечего, и потолок битрейта тот же. Оба правила раньше
			// мерили по-разному — понижение по высоте, битрейт по площади, — и
			// это видео обязано было перекодироваться, теряя 44% кадра.
			"вертикальный 1080x1920 с телефона копируется как есть",
			func(p *Probe, _ *Options) {
				p.Width, p.Height = 1080, 1920
				p.VideoBitrateKbps = 9000
			},
			true, "",
		},
		{
			// А вот вертикальный 4K понизить надо — по площади, а не по высоте.
			"вертикальный 4K требует понижения",
			func(p *Probe, _ *Options) { p.Width, p.Height = 2160, 3840 },
			false, "понижение",
		},
		{
			// Slow-mo с телефона: кодек и кадр в порядке, но 120 к/с надо
			// проредить, а прореживание без декодирования невозможно.
			"120 к/с не копируем — нужно прореживание",
			func(p *Probe, _ *Options) { p.FPS = 120 },
			false, "прореживание",
		},
		{
			"ровно 60 к/с копируется",
			func(p *Probe, _ *Options) { p.FPS = 60 },
			true, "",
		},
		{
			// NTSC-частота: 59.94 — это «60 к/с» в любом каталоге камер, и
			// перекодировать её ради 0.06 кадра было бы чистой потерей.
			"59.94 к/с копируется",
			func(p *Probe, _ *Options) { p.FPS = 60000.0 / 1001.0 },
			true, "",
		},
		{
			// VFR-запись экрана: avg_frame_rate у неё пустой, и решать по
			// незнанию — валить в перекодирование ровно то, что копируется
			// лучше всего.
			"неизвестная частота не мешает",
			func(p *Probe, _ *Options) { p.FPS = 0 },
			true, "",
		},
		{
			"потолок частоты можно снять нулём",
			func(p *Probe, o *Options) { p.FPS = 240; o.MaxFPS = 0 },
			true, "",
		},
		{
			"10-битный h264 играет не везде",
			func(p *Probe, _ *Options) { p.PixFmt = "yuv420p10le" },
			false, "yuv420p10le",
		},
		{
			"4:2:2 играет не везде",
			func(p *Probe, _ *Options) { p.PixFmt = "yuv422p" },
			false, "yuv422p",
		},
		{
			"профиль High 10 отвергается даже при заявленном yuv420p",
			func(p *Probe, _ *Options) { p.VideoProfile = "High 10" },
			false, "профиль",
		},
		{
			"Constrained Baseline копируется",
			func(p *Probe, _ *Options) { p.VideoProfile = "Constrained Baseline" },
			true, "",
		},
		{
			"Main копируется",
			func(p *Probe, _ *Options) { p.VideoProfile = "Main" },
			true, "",
		},
		{
			"битрейт выше потолка — экономим чужой трафик, а не свой CPU",
			func(p *Probe, _ *Options) { p.VideoBitrateKbps = 20000 },
			false, "битрейт",
		},
		{
			"ровно потолок битрейта ещё копируется",
			func(p *Probe, o *Options) { p.VideoBitrateKbps = o.CopyMaxBitrateKbps },
			true, "",
		},
		{
			// После Inspect ноль сюда почти не доходит: битрейт дотягивается
			// сначала контейнером, потом размером файла на длительность. Но
			// решение о копировании не должно зависеть от того, отработал ли
			// os.Stat, — незнание веса это ещё не повод жечь минуты CPU.
			"неизвестный битрейт не мешает",
			func(p *Probe, _ *Options) { p.VideoBitrateKbps = 0 },
			true, "",
		},
		{
			"потолок битрейта можно снять нулём",
			func(p *Probe, o *Options) { p.VideoBitrateKbps = 50000; o.CopyMaxBitrateKbps = 0 },
			true, "",
		},
		{
			"аварийный выключатель сильнее всего остального",
			func(_ *Probe, o *Options) { o.AllowStreamCopy = false },
			false, "выключено",
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			p, o := goodProbe(), defaultOpts()
			tc.mutate(p, &o)

			ok, reason := canCopyVideo(p, o)
			if ok != tc.wantOK {
				t.Fatalf("canCopyVideo = %v (%q), ожидалось %v", ok, reason, tc.wantOK)
			}
			if ok && reason != "" {
				t.Errorf("копируем, но причина отказа непуста: %q", reason)
			}
			if !ok && !strings.Contains(reason, tc.wantSub) {
				t.Errorf("причина %q не содержит %q", reason, tc.wantSub)
			}
		})
	}
}

func TestCanCopyAudio(t *testing.T) {
	cases := []struct {
		name string
		p    *Probe
		want bool
	}{
		{"стерео aac", &Probe{HasAudio: true, AudioCodec: "aac", AudioChannels: 2}, true},
		{"моно aac", &Probe{HasAudio: true, AudioCodec: "aac", AudioChannels: 1}, true},
		// 5.1 в HLS-моно-рендишне никому не нужен, а даунмикс стоит секунды.
		{"5.1 перекодируем", &Probe{HasAudio: true, AudioCodec: "aac", AudioChannels: 6}, false},
		{"opus перекодируем", &Probe{HasAudio: true, AudioCodec: "opus", AudioChannels: 2}, false},
		{"pcm перекодируем", &Probe{HasAudio: true, AudioCodec: "pcm_s16le", AudioChannels: 2}, false},
		// Без звука копировать нечего: HLS соберётся с -an.
		{"звука нет", &Probe{HasAudio: false}, false},
		{"число каналов неизвестно", &Probe{HasAudio: true, AudioCodec: "aac"}, false},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if got := canCopyAudio(tc.p); got != tc.want {
				t.Errorf("canCopyAudio = %v, ожидалось %v", got, tc.want)
			}
		})
	}
}

// Разбор `ffprobe -show_entries packet=pts_time,flags -of csv=p=0`.
func TestMaxGapFromPacketCSV(t *testing.T) {
	cases := []struct {
		name   string
		out    string
		window float64
		want   float64
	}{
		{
			name:   "GOP в 2 секунды",
			out:    "0.000000,K__\n1.000000,__\n2.000000,K__\n3.000000,__\n4.000000,K__\n",
			window: 4,
			want:   2,
		},
		{
			// Пакеты идут в порядке dts, ключевые кадры могут прийти вперемешку
			// с B-кадрами — без сортировки разница соседних значений уходит в минус.
			name:   "неупорядоченные pts сортируются",
			out:    "4.000000,K__\n0.000000,K__\n2.000000,K__\n",
			window: 4,
			want:   2,
		},
		{
			name:   "хвост окна длиннее промежутков внутри",
			out:    "0.000000,K__\n1.000000,K__\n",
			window: 10,
			want:   9,
		},
		{
			// Один ключевой кадр на всё окно — GOP заведомо длиннее окна.
			name:   "единственный ключевой кадр",
			out:    "0.000000,K__\n",
			window: 30,
			want:   30,
		},
		{
			name:   "ключевых кадров нет",
			out:    "0.000000,__\n1.000000,__\n",
			window: 10,
			want:   0,
		},
		{
			name:   "пустой вывод",
			out:    "",
			window: 10,
			want:   0,
		},
		{
			// pts_time=N/A встречается у части контейнеров и не должен ломать разбор.
			name:   "пакеты без pts пропускаются",
			out:    "N/A,K__\n0.000000,K__\n3.000000,K__\n",
			window: 3,
			want:   3,
		},
		{
			name:   "строки с мусором пропускаются",
			out:    "0.000000,K__\n\nмусор\n5.000000,K__\n",
			window: 5,
			want:   5,
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			got := maxGapFromPacketCSV(tc.out, tc.window)
			if diff := got - tc.want; diff > 0.001 || diff < -0.001 {
				t.Errorf("maxGapFromPacketCSV = %.3f, ожидалось %.3f", got, tc.want)
			}
		})
	}
}

// В режиме копирования не должно остаться ни одного аргумента, который включает
// декодирование: любой из них обнуляет весь смысл плана.
func TestVideoArgsCopyDoesNotDecode(t *testing.T) {
	args := videoArgs(goodProbe(), defaultOpts(), Plan{CopyVideo: true})

	joined := strings.Join(args, " ")
	if joined != "-c:v copy" {
		t.Fatalf("videoArgs при копировании = %q, ожидалось %q", joined, "-c:v copy")
	}
}

// Фильтр scale ставится только когда реально понижаем: на исходнике ровно в
// потолок он прогнал бы каждый кадр через swscale впустую.
func TestVideoArgsScaleOnlyWhenDownscaling(t *testing.T) {
	cases := []struct {
		name       string
		srcW, srcH int
		wantScale  bool
	}{
		{"4K понижаем", 3840, 2160, true},
		{"ровно потолок — без scale", 1920, 1080, false},
		{"720p — без scale, апскейла нет", 1280, 720, false},
		// Ради этой строки всё и переделывалось: вертикаль с телефона больше не
		// прогоняется через swscale, теряя 44% кадра.
		{"вертикальный 1080x1920 — без scale", 1080, 1920, false},
		{"вертикальный 4K понижаем", 2160, 3840, true},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			p := goodProbe()
			p.Width, p.Height = tc.srcW, tc.srcH
			args := videoArgs(p, defaultOpts(), Plan{})

			hasScale := strings.Contains(strings.Join(args, " "), "scale=")
			if hasScale != tc.wantScale {
				t.Errorf("scale в аргументах = %v, ожидалось %v (%v)", hasScale, tc.wantScale, args)
			}
			// Кодек при этом обязан остаться x264 — «без scale» не значит «copy».
			if !strings.Contains(strings.Join(args, " "), "libx264") {
				t.Errorf("перекодирование без libx264: %v", args)
			}
		})
	}
}

// Прореживание обязано стоять перед scale: swscale — самая дорогая часть
// цепочки, и гонять через неё кадры, которые тут же выбросит fps, значит
// заплатить за них вчетверо (240 к/с) без единого кадра в выходе.
func TestVideoFiltersThinBeforeScale(t *testing.T) {
	cases := []struct {
		name       string
		srcW, srcH int
		fps        float64
		want       string
	}{
		{"4K 120 к/с — обе операции, прореживание первым", 3840, 2160, 120, "fps=60,scale=1920:1080"},
		{"1080p 120 к/с — только прореживание", 1920, 1080, 120, "fps=60"},
		{"4K 30 к/с — только масштабирование", 3840, 2160, 30, "scale=1920:1080"},
		{"1080p 30 к/с — фильтры не нужны вовсе", 1920, 1080, 30, ""},
		{"59.94 к/с не прореживаем", 1920, 1080, 60000.0 / 1001.0, ""},
		// Вертикальный 4K понижается в свою же ориентацию, а не в ландшафтную.
		{"вертикальный 4K 30 к/с", 2160, 3840, 30, "scale=1080:1920"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			p := goodProbe()
			p.Width, p.Height, p.FPS = tc.srcW, tc.srcH, tc.fps

			got := strings.Join(videoFilters(p, defaultOpts()), ",")
			if got != tc.want {
				t.Errorf("videoFilters = %q, ожидалось %q", got, tc.want)
			}

			// При копировании фильтров не бывает в принципе — любой из них
			// включил бы декодирование и обесценил бы план.
			if args := videoArgs(p, defaultOpts(), Plan{CopyVideo: true}); len(args) != 2 {
				t.Errorf("при копировании появились фильтры: %v", args)
			}
		})
	}
}

// ffprobe отдаёт частоту дробью, и «0/0» у него значит «не знаю», а не деление
// на ноль. Разобрать это молча неправильно — значит проредить 30 к/с до 60 или
// не проредить 240.
func TestFrameRate(t *testing.T) {
	cases := []struct {
		raw  string
		want float64
	}{
		{"30/1", 30},
		{"60/1", 60},
		{"30000/1001", 30000.0 / 1001.0},
		{"120/1", 120},
		{"0/0", 0},       // ffprobe не смог определить
		{"25/0", 0},      // деления на ноль быть не должно
		{"0/1", 0},       // нулевая частота — та же неизвестность
		{"", 0},          // поля может не быть вовсе
		{"N/A", 0},       // встречается у части контейнеров
		{"29.97", 29.97}, // не дробь: ffprobe так не пишет, но разобрать можно
	}
	for _, tc := range cases {
		t.Run(tc.raw, func(t *testing.T) {
			got := frameRate(tc.raw)
			if diff := got - tc.want; diff > 0.001 || diff < -0.001 {
				t.Errorf("frameRate(%q) = %v, ожидалось %v", tc.raw, got, tc.want)
			}
		})
	}
}

// Энкодерный -threads обязан быть в ВЫХОДНЫХ аргументах: тот, что HLS ставит до
// -i, настраивает декодер и на x264 не влияет вовсе. Разъехавшись, эти два
// места молча вернут исходную проблему — потоки под ядра хоста при вдвое
// меньшей cgroup-квоте.
func TestVideoArgsCarriesEncoderThreads(t *testing.T) {
	opts := defaultOpts()
	opts.Threads = 3

	args := videoArgs(goodProbe(), opts, Plan{})

	var got string
	for i := 0; i < len(args)-1; i++ {
		if args[i] == "-threads" {
			got = args[i+1]
		}
	}
	if got != "3" {
		t.Fatalf("-threads в выходных аргументах = %q, ожидалось \"3\" (%v)", got, args)
	}

	// При копировании энкодера нет — и лишних аргументов быть не должно.
	if copyArgs := videoArgs(goodProbe(), opts, Plan{CopyVideo: true}); len(copyArgs) != 2 {
		t.Errorf("при копировании появились лишние аргументы: %v", copyArgs)
	}
}

// Потолок битрейта привязан к 1080p и пересчитывается по числу пикселей.
// Плоская константа пропускала бы расточительно закодированное низкое
// разрешение — а именно у него это и встречается.
func TestCopyBitrateCeilingKbps(t *testing.T) {
	const ref = 10000

	cases := []struct {
		name          string
		width, height int
		reference     int
		want          int
	}{
		{"1080p — это и есть опорный кадр", 1920, 1080, ref, 10000},
		{"720p — 44% пикселей", 1280, 720, ref, 4444},
		{"480p — 20% пикселей", 854, 480, ref, 1977},
		{"360p", 640, 360, ref, 1111},
		// Пикселей столько же, сколько у ландшафтного 1080p: потолок обязан
		// совпасть. По высоте вертикальное видео получило бы вдвое строже.
		{"вертикальный 1080x1920 = ландшафтный 1920x1080", 1080, 1920, ref, 10000},
		// Вверх не растём: панораме больше битов действительно нужно, но не за
		// счёт мобильного трафика зрителя.
		{"ультраширокий кадр не поднимает потолок", 2560, 1080, ref, 10000},
		{"4K не поднимает потолок", 3840, 2160, ref, 10000},
		// 0 — снятый потолок, а не «запретить всё».
		{"нулевая опора снимает потолок", 1280, 720, 0, 0},
		{"отрицательная опора снимает потолок", 1280, 720, -1, 0},
		// Битый ffprobe не должен превращаться в потолок 0, который отверг бы
		// любое видео: откатываемся к опорному значению.
		{"нулевые размеры — опорное значение", 0, 0, ref, 10000},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			got := copyBitrateCeilingKbps(tc.width, tc.height, tc.reference)
			if got != tc.want {
				t.Errorf("copyBitrateCeilingKbps(%d, %d, %d) = %d, ожидалось %d",
					tc.width, tc.height, tc.reference, got, tc.want)
			}
		})
	}
}

// Потолок обязан убывать вместе с кадром: немонотонность означала бы, что
// какое-то разрешение проверяется строже, чем то, что меньше его.
func TestCopyBitrateCeilingIsMonotonic(t *testing.T) {
	frames := [][2]int{{426, 240}, {640, 360}, {854, 480}, {1280, 720}, {1920, 1080}}

	prev := 0
	for _, f := range frames {
		got := copyBitrateCeilingKbps(f[0], f[1], 10000)
		if got < prev {
			t.Errorf("%dx%d: потолок %d ниже, чем у кадра меньше (%d)", f[0], f[1], got, prev)
		}
		prev = got
	}
}

// Разрыв в звуке лечится только фильтром, а фильтр работает только при
// перекодировании. Если -af отсюда пропадёт, HLS снова начнёт уносить дыру из
// исходника в выход, и в браузере видео будет стартовать со второго сегмента.
func TestAudioTrackArgsFillsGapsWhenEncoding(t *testing.T) {
	args := audioTrackArgs(&Probe{HasAudio: true}, Plan{CopyAudio: false})

	joined := strings.Join(args, " ")
	if !strings.Contains(joined, "-af") || !strings.Contains(joined, "aresample=async=1") {
		t.Errorf("при перекодировании звука нет aresample=async=1: %v", args)
	}
	if !strings.Contains(joined, "first_pts=0") {
		t.Errorf("нет first_pts=0: %v", args)
	}
}

func TestAudioTrackArgsCopyAndSilent(t *testing.T) {
	copyArgs := audioTrackArgs(&Probe{HasAudio: true}, Plan{CopyAudio: true})
	if strings.Contains(strings.Join(copyArgs, " "), "-af") {
		t.Errorf("копирование не должно нести фильтр (он требует декодирования): %v", copyArgs)
	}

	silent := audioTrackArgs(&Probe{HasAudio: false}, Plan{})
	if len(silent) != 1 || silent[0] != "-an" {
		t.Errorf("дорожка без звука должна давать -an, получено %v", silent)
	}
}

func TestMaxGapFromTimeCSV(t *testing.T) {
	cases := []struct {
		name string
		in   string
		want float64
	}{
		{
			// Целая дорожка 44.1 кГц: промежуток равен длине кадра AAC.
			name: "непрерывный звук",
			in:   "0.000000,\n0.023220,\n0.046440,\n0.069660,\n",
			want: 0.023220,
		},
		{
			// Ровно тот случай из video-posts/17: кадр на нуле и провал.
			name: "дыра в начале",
			in:   "0.000000,\n0.068100,\n0.091320,\n",
			want: 0.068100,
		},
		{name: "один пакет", in: "0.000000,\n", want: 0},
		{name: "пусто", in: "", want: 0},
		{name: "pts_time=N/A не ломает разбор", in: "0.000000,\nN/A,\n0.023220,\n", want: 0.023220},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			got := maxGapFromTimeCSV(tc.in)
			if math.Abs(got-tc.want) > 1e-6 {
				t.Errorf("maxGapFromTimeCSV = %.6f, ожидалось %.6f", got, tc.want)
			}
		})
	}
}

// Порог обязан лежать между длиной кадра AAC и реально наблюдавшимися
// разрывами: ниже — на перекодирование уедет каждый файл, выше — больные
// проедут мимо лечения.
func TestAudioGapThresholdSitsBetweenFrameAndRealGaps(t *testing.T) {
	const longestFrame = 0.02322 // 1024 сэмпла на 44.1 кГц

	if audioGapThresholdSeconds <= longestFrame {
		t.Errorf("порог %.4f не выше длины кадра %.5f — целые дорожки поедут в перекодирование",
			audioGapThresholdSeconds, longestFrame)
	}
	for _, observed := range []float64{0.0681, 0.0814} {
		if audioGapThresholdSeconds >= observed {
			t.Errorf("порог %.4f не ловит наблюдавшийся разрыв %.4f",
				audioGapThresholdSeconds, observed)
		}
	}
}

// Запятая внутри CODECS="..." — единственное место, где наивный Split по
// запятой развалил бы манифест.
func TestSetStreamInfBandwidthKeepsQuotedCodecs(t *testing.T) {
	line := `#EXT-X-STREAM-INF:BANDWIDTH=140800,RESOLUTION=608x1080,CODECS="avc1.640029,mp4a.40.2"`

	got := setStreamInfBandwidth(line, 2930000, 1158000)

	if !strings.Contains(got, `CODECS="avc1.640029,mp4a.40.2"`) {
		t.Errorf("CODECS распался: %s", got)
	}
	if !strings.Contains(got, "BANDWIDTH=2930000") {
		t.Errorf("пиковый битрейт не проставлен: %s", got)
	}
	if !strings.Contains(got, "AVERAGE-BANDWIDTH=1158000") {
		t.Errorf("средний битрейт не проставлен: %s", got)
	}
	if !strings.Contains(got, "RESOLUTION=608x1080") {
		t.Errorf("потеряно разрешение: %s", got)
	}
	if strings.Contains(got, "140800") {
		t.Errorf("старое значение осталось в строке: %s", got)
	}
}

// Повторный прогон не должен плодить второй AVERAGE-BANDWIDTH: master может
// быть переписан дважды (например, при ретрансе в тот же каталог).
func TestSetStreamInfBandwidthIsIdempotent(t *testing.T) {
	line := `#EXT-X-STREAM-INF:BANDWIDTH=100,AVERAGE-BANDWIDTH=50,CODECS="avc1.640029"`

	once := setStreamInfBandwidth(line, 2930000, 1158000)
	twice := setStreamInfBandwidth(once, 2930000, 1158000)

	if once != twice {
		t.Errorf("повторный прогон изменил строку:\n%s\n%s", once, twice)
	}
	if n := strings.Count(twice, "AVERAGE-BANDWIDTH="); n != 1 {
		t.Errorf("AVERAGE-BANDWIDTH встречается %d раз: %s", n, twice)
	}
}

// writeFakeHLS раскладывает результат транскода: master, вариантный плейлист и
// сегменты заданного размера. Байты сегментов не разбираются — variantBitrates
// считает битрейт по размеру файла и EXTINF, поэтому нули подходят.
func writeFakeHLS(t *testing.T, master string, segments []struct {
	name     string
	duration float64
	size     int
}) string {
	t.Helper()

	dir := t.TempDir()
	variant := filepath.Join(dir, "v0")
	if err := os.MkdirAll(variant, 0o755); err != nil {
		t.Fatal(err)
	}

	playlist := "#EXTM3U\n#EXT-X-VERSION:6\n#EXT-X-TARGETDURATION:6\n"
	for _, seg := range segments {
		playlist += fmt.Sprintf("#EXTINF:%f,\n%s\n", seg.duration, seg.name)
		if err := os.WriteFile(filepath.Join(variant, seg.name), make([]byte, seg.size), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	playlist += "#EXT-X-ENDLIST\n"

	if err := os.WriteFile(filepath.Join(variant, "index.m3u8"), []byte(playlist), 0o644); err != nil {
		t.Fatal(err)
	}
	masterPath := filepath.Join(dir, "master.m3u8")
	if err := os.WriteFile(masterPath, []byte(master), 0o644); err != nil {
		t.Fatal(err)
	}
	return masterPath
}

var fakeSegments = []struct {
	name     string
	duration float64
	size     int
}{
	// Пик — 900000*8/6 = 1200000, среднее — (900000+300000)*8/10 = 960000.
	{"seg_0000.ts", 6, 900000},
	{"seg_0001.ts", 4, 300000},
}

// Регрессия на немой ролик. ffmpeg 6.x при нулевой сумме номинальных битрейтов
// (CRF + отсутствие звуковой дорожки) не пишет вариант вовсе, и master остаётся
// из одного заголовка: сегменты залиты, плеер молчит. Проверяем, что вариант
// достраивается — иначе баг воспроизводится ровно на следующем видео без звука.
func TestFinalizeMasterDescribesVariantFfmpegSkipped(t *testing.T) {
	masterPath := writeFakeHLS(t, "#EXTM3U\n#EXT-X-VERSION:6\n", fakeSegments)

	probe := &Probe{Width: 1280, Height: 720}
	opts := Options{MaxPixels: testMaxPixels, MaxSide: 4096}
	if err := finalizeMaster(masterPath, probe, opts, Plan{}); err != nil {
		t.Fatalf("finalizeMaster: %v", err)
	}

	raw, err := os.ReadFile(masterPath)
	if err != nil {
		t.Fatal(err)
	}
	got := string(raw)

	for _, want := range []string{
		"#EXT-X-STREAM-INF:",
		"BANDWIDTH=1200000",
		"AVERAGE-BANDWIDTH=960000",
		"RESOLUTION=1280x720",
		`CODECS="` + x264CodecTag + `"`,
		"v0/index.m3u8",
	} {
		if !strings.Contains(got, want) {
			t.Errorf("в master нет %q:\n%s", want, got)
		}
	}

	// URI обязан идти строкой сразу за своим тегом, иначе запись невалидна.
	lines := strings.Split(strings.TrimSpace(got), "\n")
	for i, line := range lines {
		if !strings.HasPrefix(line, "#EXT-X-STREAM-INF:") {
			continue
		}
		if i+1 >= len(lines) || strings.TrimSpace(lines[i+1]) != "v0/index.m3u8" {
			t.Fatalf("за #EXT-X-STREAM-INF не идёт URI варианта:\n%s", got)
		}
	}
}

// Копирование: профиль и уровень приходят из чужого файла, поэтому CODECS не
// выдумывается. Неверный CODECS хуже отсутствующего — по нему плеер готовит
// декодер, а без него разбирает кодек из сегмента.
func TestFinalizeMasterOmitsCodecsWhenCopying(t *testing.T) {
	masterPath := writeFakeHLS(t, "#EXTM3U\n#EXT-X-VERSION:6\n", fakeSegments)

	probe := &Probe{Width: 1280, Height: 720}
	opts := Options{MaxPixels: testMaxPixels, MaxSide: 4096}
	if err := finalizeMaster(masterPath, probe, opts, Plan{CopyVideo: true}); err != nil {
		t.Fatalf("finalizeMaster: %v", err)
	}

	raw, err := os.ReadFile(masterPath)
	if err != nil {
		t.Fatal(err)
	}
	got := string(raw)
	if strings.Contains(got, "CODECS=") {
		t.Errorf("CODECS выдуман для скопированной дорожки:\n%s", got)
	}
	if !strings.Contains(got, "BANDWIDTH=1200000") {
		t.Errorf("вариант не описан:\n%s", got)
	}
}

// Уже описанный ffmpeg вариант правится на месте, а не дублируется: два
// #EXT-X-STREAM-INF на один и тот же URI сделали бы выбор качества случайным.
func TestFinalizeMasterRewritesInsteadOfDuplicating(t *testing.T) {
	master := "#EXTM3U\n#EXT-X-VERSION:6\n" +
		`#EXT-X-STREAM-INF:BANDWIDTH=140800,RESOLUTION=1280x720,CODECS="avc1.640029"` + "\n" +
		"v0/index.m3u8\n"
	masterPath := writeFakeHLS(t, master, fakeSegments)

	probe := &Probe{Width: 1280, Height: 720}
	opts := Options{MaxPixels: testMaxPixels, MaxSide: 4096}
	if err := finalizeMaster(masterPath, probe, opts, Plan{}); err != nil {
		t.Fatalf("finalizeMaster: %v", err)
	}

	raw, err := os.ReadFile(masterPath)
	if err != nil {
		t.Fatal(err)
	}
	got := string(raw)

	if n := strings.Count(got, "#EXT-X-STREAM-INF:"); n != 1 {
		t.Fatalf("ожидалась одна запись варианта, получено %d:\n%s", n, got)
	}
	if strings.Contains(got, "BANDWIDTH=140800") {
		t.Errorf("номинальный битрейт ffmpeg не заменён фактическим:\n%s", got)
	}
	if !strings.Contains(got, "BANDWIDTH=1200000") || !strings.Contains(got, "AVERAGE-BANDWIDTH=960000") {
		t.Errorf("фактические битрейты не проставлены:\n%s", got)
	}
}
