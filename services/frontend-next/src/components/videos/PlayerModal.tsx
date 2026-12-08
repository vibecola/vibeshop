"use client";

import { useEffect, useRef, useState } from "react";

import { useDialogFocus } from "@/components/cabinet/useDialogFocus";
import { useOverlayExit } from "@/components/cabinet/useOverlayExit";
import { formatDate, formatDuration, playlistUrl, type VideoDoc } from "@/lib/videos";

/**
 * Просмотр ролика.
 *
 * Safari и iOS играют HLS нативно, Chrome и Firefox — только через MSE, и туда
 * подключается hls.js. Нативную поддержку проверяем первой: на Safari она даёт
 * аппаратное декодирование и меньший расход батареи.
 *
 * **hls.js приезжает по требованию, а не с документом.** Библиотека весит
 * порядка 380 КБ, а нужна она только тому, кто открыл плеер, и только не в
 * Safari — тянуть её в бандл страницы значило бы платить этим весом за каждый
 * заход в раздел. `import()` рвёт её в отдельный чанк, и грузится он в момент
 * первого запуска. Пакет свой, из `node_modules`, а не файл из общего тома
 * `/static`: том наполняет образ старой половины сайта, и лишняя нитка туда —
 * ровно то, что этот переезд убирает.
 *
 * **Кадр по пропорциям ролика.** `width`/`height` лежат в документе индекса
 * именно для этого: вертикальный ролик в рамке 16:9 — это две чёрные полосы
 * шире самого видео. У роликов до миграции 152 размеров нет, там остаётся 16:9.
 *
 * Плейлист берётся у api-server (`/playlist`), а не из индекса, и запрос
 * same-origin — куку сессии браузер приложит сам, поэтому автор открывает и
 * своё ещё не промодерированное видео. `withCredentials` не ставится нигде:
 * сегменты уезжают уже в S3, а бакет не отдаёт `Allow-Credentials`, и браузер
 * отверг бы ответ целиком.
 */

type HlsInstance = { destroy: () => void };

type Props = {
  video: VideoDoc | null;
  onClose: () => void;
  /**
   * Строка под названием сверх длительности и даты. В очереди модерации там
   * автор: решение принимают, глядя на ролик, и чей он — часть решения.
   */
  subtitle?: string;
  /**
   * Кнопки под кадром. Нужны очереди модерации: ролик размечают прямо из
   * плеера, не закрывая окно и не разыскивая плитку в сетке. У кабинета их
   * нет, и в его разметке этого блока не появляется вовсе.
   */
  actions?: React.ReactNode;
};

export function PlayerModal({ video, onClose, subtitle, actions }: Props) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const hlsRef = useRef<HlsInstance | null>(null);
  const [error, setError] = useState<string | null>(null);

  /*
   * Уход досматривается: плеер гасил весь экран в один кадр и в один кадр
   * возвращал страницу. Физика общая с лайтбоксом проекта и просмотром фото в
   * поддержке — три полноэкранных просмотра обязаны появляться одинаково.
   *
   * `id` считается по тому, что показывается сейчас, а не по пропу: иначе на
   * закрытии проп пустеет, эффект ниже сносит hls, и последние двести
   * миллисекунд человек смотрел бы, как гаснет чёрный прямоугольник вместо
   * кадра.
   */
  const { content: shown, open } = useOverlayExit(video);
  const panelRef = useRef<HTMLDivElement>(null);
  useDialogFocus(open, panelRef);
  const id = shown?.id ?? null;

  /*
   * Звук замолкает по нажатию, а не по концу движения: узел живёт ещё двести
   * миллисекунд, и без паузы ролик всё это время слышно.
   *
   * Возобновление обязательно и не симметрично паузе. Закрыть и открыть ТОТ ЖЕ
   * ролик быстрее, чем доедет уход, — и `id` не менялся, значит эффект hls не
   * перезапускался и `play()` никто не звал: ролик открылся бы остановленным.
   *
   * Снимаем только свою паузу, а не любую: человек мог остановить ролик сам и
   * закрыть окно на паузе — возвращать его играющим значит спорить с тем, что
   * он только что сделал.
   */
  const pausedOnExit = useRef(false);
  useEffect(() => {
    const element = videoRef.current;
    if (!element) return;
    if (!open) {
      if (!element.paused) {
        element.pause();
        pausedOnExit.current = true;
      }
      return;
    }
    if (!pausedOnExit.current) return;
    pausedOnExit.current = false;
    element.play().catch(() => {
      /* автоплей заблокирован — не ошибка, как и при первом запуске */
    });
  }, [open]);

  useEffect(() => {
    if (id === null) return;
    const element = videoRef.current;
    if (!element) return;

    let cancelled = false;
    setError(null);
    const url = playlistUrl(id);

    function play(media: HTMLVideoElement) {
      media.play().catch(() => {
        /* автоплей заблокирован — не ошибка */
      });
    }

    if (element.canPlayType("application/vnd.apple.mpegurl")) {
      element.src = url;
      play(element);
    } else {
      import("hls.js/light")
        .then(({ default: Hls }) => {
          if (cancelled) return;
          if (!Hls.isSupported()) {
            setError("Браузер не поддерживает воспроизведение HLS");
            return;
          }
          const hls = new Hls({ enableWorker: true });
          hlsRef.current = hls;
          hls.loadSource(url);
          hls.attachMedia(element);
          hls.on(Hls.Events.MANIFEST_PARSED, () => play(element));
          hls.on(Hls.Events.ERROR, (_event, data) => {
            if (!data.fatal) return;
            setError(
              data.type === Hls.ErrorTypes.NETWORK_ERROR
                ? "Не удалось загрузить видеопоток. Попробуйте открыть ещё раз."
                : "Не удалось воспроизвести видео",
            );
            hls.destroy();
            hlsRef.current = null;
          });
        })
        .catch(() => {
          if (!cancelled) setError("Не удалось загрузить плеер");
        });
    }

    return () => {
      cancelled = true;
      hlsRef.current?.destroy();
      hlsRef.current = null;
      element.pause();
      element.removeAttribute("src");
      element.load();
    };
  }, [id]);

  useEffect(() => {
    if (id === null) return;
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    document.addEventListener("keydown", onKeyDown);
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.body.style.overflow = "";
    };
  }, [id, onClose]);

  if (!shown) return null;

  const ratio =
    shown.width && shown.height ? `${shown.width} / ${shown.height}` : "16 / 9";
  const meta = [formatDuration(shown.duration_seconds), formatDate(shown.created_at)]
    .filter(Boolean)
    .join(" · ");

  return (
    <div
      ref={panelRef}
      tabIndex={-1}
      inert={!open}
      role="dialog"
      aria-modal="true"
      aria-label={shown.title || "Просмотр ролика"}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
      /* Низ — `var(--vv-bottom)`, та же поправка, что у нижней панели: `fixed
         bottom: 0` на iPhone попадает в низ layout viewport, а не экрана, и
         под чёрным полотном плеера осталась бы полоса страницы. */
      className={`fixed inset-x-0 top-0 bottom-[var(--vv-bottom)] z-[60] flex flex-col bg-black/90 outline-none backdrop-blur-sm transition-opacity duration-base ease-out starting:opacity-0 md:items-center md:justify-center md:p-6 ${
        open ? "opacity-100" : "pointer-events-none opacity-0"
      }`}
    >
      {/* Кнопка закрытия висит поверх кадра, а не над ним: на телефоне плеер
          занимает весь экран, и полоса заголовка отняла бы у него строку. */}
      <button
        type="button"
        onClick={onClose}
        aria-label="Закрыть"
        className="absolute right-3 top-[calc(0.75rem+env(safe-area-inset-top))] z-10 flex size-11 items-center justify-center rounded-full bg-white/15 text-white backdrop-blur transition-colors hover:bg-white/25 md:right-6 md:top-6"
      >
        <span className="material-symbols-outlined text-[22px]">close</span>
      </button>

      <div className="flex flex-1 flex-col justify-center md:w-full md:max-w-3xl md:flex-none">
        <div
          className={`relative mx-auto w-full overflow-hidden bg-black transition-[scale] duration-base ease-settle starting:scale-[0.96] md:rounded-2xl ${
            open ? "scale-100" : "scale-[0.96]"
          }`}
          style={{ aspectRatio: ratio, maxHeight: "100%" }}
        >
          <video
            ref={videoRef}
            controls
            playsInline
            preload="metadata"
            poster={shown.poster_url ?? undefined}
            className="size-full bg-black object-contain"
          />
          {error ? (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-black/85 px-6 text-center">
              <span className="material-symbols-outlined text-[32px] text-red-400">
                error
              </span>
              <p className="text-sm text-white/80">{error}</p>
            </div>
          ) : null}
        </div>

        <div className="px-4 pb-[calc(1rem+var(--safe-bottom))] pt-3 md:px-1 md:pb-0">
          <p className="text-[15px] font-bold text-white">
            {shown.title || "Без названия"}
          </p>
          {meta ? <p className="mt-0.5 text-xs text-white/60">{meta}</p> : null}
          {subtitle ? (
            <p className="mt-0.5 text-xs text-white/60">{subtitle}</p>
          ) : null}
          {actions ? <div className="mt-3">{actions}</div> : null}
        </div>
      </div>
    </div>
  );
}
