"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { Icon, type IconName } from "@/components/icons";
import { haptic } from "@/lib/haptics";
import { parseCustomerCode } from "@/lib/orders";

/**
 * Сканер QR-кода покупателя (NEC-515).
 *
 * Покупатель открывает «Заказы» в приложении и показывает QR. В нём семь букв:
 * id его аккаунта, закодированный api-server (`account_qr_code`). Тот же код
 * приезжает у каждого заказа в списке (`customer_qr_code`), и сверка идёт на
 * месте, по загруженному списку: решает её `onCode` у экрана, а шторка знает
 * только, нашлось или нет.
 *
 * **Декодер — встроенный `BarcodeDetector`, где он есть, иначе jsQR.**
 * Встроенного нет в Safari (то есть на любом iPhone), в Firefox и в Chrome на
 * Windows, а это как раз ноутбук на стойке выдачи. jsQR грузится отдельным
 * чанком только там, где он нужен, и только когда шторку открыли.
 *
 * **Кадр для jsQR — центральный квадрат**, ровно то, что видно в окне
 * (`object-fit: cover` обрезает бока так же). Уменьшенный до 640px: код в
 * семь букв — это QR версии 1, крупные модули, и полный кадр 1280×720 только
 * тратил бы батарею на пиксели, в которых кода нет.
 *
 * **Поле ввода внизу — для ручного сканера**, а не для глаз: в приложении код
 * буквами не показан. Сканер штрихкодов вводит строку как клавиатура и жмёт
 * Enter, поэтому поле обычное, а раскладку за него переводит
 * `parseCustomerCode`. Оно же остаётся единственным путём там, где камеры нет.
 *
 * Камера живёт ровно пока шторка открыта: шторка не размонтируется (уезжает
 * переходом), поэтому поток сторожит `open`, и на закрытии дорожки
 * останавливаются. Оставленная включённой, камера держала бы индикатор записи
 * у человека на ноутбуке до ухода со страницы.
 */

export type ScanVerdict = "found" | "no_orders";

type Phase = "starting" | "scanning" | "denied" | "busy" | "no_camera" | "insecure" | "failed";

type Notice = { tone: "warn" | "error"; text: string };

/** Шаг опроса кадра. Чаще незачем: код держат перед камерой секунды, а не кадры. */
const SCAN_EVERY_MS = 160;
/** Тот же код, пока его держат в кадре, второй раз не разбирается. */
const REPEAT_QUIET_MS = 2500;
const NOTICE_MS = 3500;
/** Сторона кадра для jsQR, см. комментарий к модулю. */
const DECODE_SIDE = 640;

type Decode = (video: HTMLVideoElement) => Promise<string | null>;

/** Встроенный детектор: в lib.dom у TypeScript его ещё нет. */
type DetectorCtor = {
  new (options: { formats: string[] }): {
    detect(source: HTMLVideoElement): Promise<{ rawValue: string }[]>;
  };
  getSupportedFormats(): Promise<string[]>;
};

async function createDecoder(): Promise<Decode> {
  const Native =
    "BarcodeDetector" in window
      ? (window as unknown as { BarcodeDetector: DetectorCtor }).BarcodeDetector
      : null;
  if (Native) {
    try {
      // Сам класс бывает и без поддержки QR: на части Android-сборок детектор
      // есть, а список форматов пуст.
      if ((await Native.getSupportedFormats()).includes("qr_code")) {
        const detector = new Native({ formats: ["qr_code"] });
        return async (video) => (await detector.detect(video))[0]?.rawValue ?? null;
      }
    } catch {
      // Отказал встроенный — идём в запасной путь, а не в ошибку.
    }
  }

  const { default: jsQR } = await import("jsqr");
  const canvas = document.createElement("canvas");
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  return async (video) => {
    const w = video.videoWidth;
    const h = video.videoHeight;
    if (!ctx || !w || !h) return null;
    const side = Math.min(w, h);
    const size = Math.min(side, DECODE_SIDE);
    if (canvas.width !== size) {
      canvas.width = size;
      canvas.height = size;
    }
    ctx.drawImage(video, (w - side) / 2, (h - side) / 2, side, side, 0, 0, size, size);
    const { data } = ctx.getImageData(0, 0, size, size);
    return jsQR(data, size, size, { inversionAttempts: "dontInvert" })?.data ?? null;
  };
}

function phaseForError(err: unknown): Phase {
  const name = err instanceof DOMException ? err.name : "";
  if (name === "NotAllowedError" || name === "SecurityError") return "denied";
  if (name === "NotReadableError" || name === "AbortError") return "busy";
  if (name === "NotFoundError" || name === "OverconstrainedError") return "no_camera";
  return "failed";
}

/**
 * Зеркалить ли картинку.
 *
 * Фронтальную камеру показывают зеркалом — иначе код, поднесённый вправо,
 * уезжает на экране влево, и навести его не получается. Веб-камера ноутбука
 * `facingMode` обычно не сообщает вовсе, а тыловая телефона сообщает, поэтому
 * молчание при точном указателе (мышь, тачпад) считается фронталкой.
 * Разбору кода зеркало не мешает: он читает поток, а не картинку.
 */
function shouldMirror(stream: MediaStream): boolean {
  const facing = stream.getVideoTracks()[0]?.getSettings?.().facingMode;
  if (facing) return facing === "user";
  return window.matchMedia?.("(pointer: fine)").matches ?? false;
}

const PHASE_COPY: Record<
  Exclude<Phase, "scanning">,
  { icon: IconName; title: string; text?: string; retry?: boolean }
> = {
  starting: { icon: "photo_camera", title: "Включаем камеру…" },
  denied: {
    icon: "no_photography",
    title: "Нет доступа к камере",
    text: "Разрешите камеру для этого сайта в настройках браузера.",
    retry: true,
  },
  busy: {
    icon: "no_photography",
    title: "Камера занята",
    text: "Закройте приложение, которое её использует.",
    retry: true,
  },
  no_camera: {
    icon: "no_photography",
    title: "Камера не найдена",
    text: "Подключите сканер или введите код в поле ниже.",
  },
  insecure: {
    icon: "no_photography",
    title: "Камера недоступна",
    text: "Браузер включает её только на защищённом адресе https.",
  },
  failed: {
    icon: "no_photography",
    title: "Камера не запустилась",
    text: "Попробуйте ещё раз.",
    retry: true,
  },
};

const HINT = "Попросите покупателя открыть «Заказы» в приложении и показать QR-код.";

export function CustomerScanSheet({
  open,
  onClose,
  onCode,
}: {
  open: boolean;
  onClose: () => void;
  /** Решает экран: он держит список заказов. `found` закрывает шторку там же. */
  onCode: (code: string) => ScanVerdict;
}) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const [phase, setPhase] = useState<Phase>("starting");
  const [mirrored, setMirrored] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [typed, setTyped] = useState("");

  const onCodeRef = useRef(onCode);
  onCodeRef.current = onCode;
  const lastScan = useRef<{ text: string; at: number } | null>(null);

  const handle = useCallback((raw: string, source: "camera" | "typed") => {
    const now = Date.now();
    if (
      source === "camera" &&
      lastScan.current?.text === raw &&
      now - lastScan.current.at < REPEAT_QUIET_MS
    ) {
      return;
    }
    lastScan.current = { text: raw, at: now };

    const code = parseCustomerCode(raw);
    if (!code) {
      haptic("fail");
      setNotice({
        tone: "error",
        text: "Это не QR-код покупателя. Нужен код из раздела «Заказы» в приложении.",
      });
      return;
    }
    if (onCodeRef.current(code) === "found") {
      haptic("done");
      return;
    }
    haptic("fail");
    setNotice({ tone: "warn", text: "У этого покупателя нет заказов в вашей компании." });
  }, []);

  // Открыли заново — прошлый ответ и прошлый ввод к новому покупателю не
  // относятся.
  useEffect(() => {
    if (!open) return;
    setNotice(null);
    setTyped("");
    lastScan.current = null;
    // Поле забирает фокус только там, где к компьютеру подключают ручной
    // сканер. На телефоне фокус поднял бы клавиатуру поверх камеры.
    if (window.matchMedia?.("(pointer: fine)").matches) {
      inputRef.current?.focus({ preventScroll: true });
    }
  }, [open]);

  useEffect(() => {
    if (!notice) return;
    const timer = setTimeout(() => setNotice(null), NOTICE_MS);
    return () => clearTimeout(timer);
  }, [notice]);

  useEffect(() => {
    if (!open) return;
    const video = videoRef.current;
    if (!video) return;

    // Вне https `mediaDevices` нет вовсе, и это не «камеры нет», а другой
    // ответ: камера есть, её не дают.
    const media = navigator.mediaDevices;
    if (!media?.getUserMedia) {
      setPhase(window.isSecureContext ? "no_camera" : "insecure");
      return;
    }

    let alive = true;
    let stream: MediaStream | null = null;
    let timer = 0;
    setPhase("starting");

    void (async () => {
      try {
        const [granted, decode] = await Promise.all([
          media.getUserMedia({
            audio: false,
            video: {
              facingMode: { ideal: "environment" },
              width: { ideal: 1280 },
              height: { ideal: 720 },
            },
          }),
          createDecoder(),
        ]);
        if (!alive) {
          granted.getTracks().forEach((track) => track.stop());
          return;
        }
        stream = granted;
        setMirrored(shouldMirror(granted));
        video.srcObject = granted;
        // iOS отклоняет play() без жеста, если видео не `muted` и не
        // `playsInline`; оба стоят в разметке. Отказ здесь не повод гасить
        // сканер: кадр всё равно приходит, опрос ниже ждёт `readyState`.
        await video.play().catch(() => undefined);
        if (!alive) return;
        setPhase("scanning");

        const tick = async () => {
          if (!alive) return;
          if (!document.hidden && video.readyState >= HTMLMediaElement.HAVE_CURRENT_DATA) {
            try {
              const text = await decode(video);
              if (text && alive) handle(text, "camera");
            } catch {
              // Кадр не разобрался — следующий разберётся.
            }
          }
          if (alive) timer = window.setTimeout(tick, SCAN_EVERY_MS);
        };
        void tick();
      } catch (err) {
        if (alive) setPhase(phaseForError(err));
      }
    })();

    return () => {
      alive = false;
      window.clearTimeout(timer);
      stream?.getTracks().forEach((track) => track.stop());
      video.srcObject = null;
    };
  }, [open, attempt, handle]);

  const submitTyped = (event: React.FormEvent) => {
    event.preventDefault();
    if (!typed.trim()) return;
    handle(typed, "typed");
    setTyped("");
  };

  const overlay = phase === "scanning" ? null : PHASE_COPY[phase];

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title="QR-код покупателя"
      subtitle="Найдём заказы покупателя в вашей компании"
      footer={
        <form onSubmit={submitTyped} className="flex items-center gap-2">
          <div className="relative min-w-0 flex-1">
            <Icon
              name="keyboard"
              className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[20px] text-gray-400"
            />
            <input
              ref={inputRef}
              type="text"
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
              autoComplete="off"
              autoCapitalize="none"
              autoCorrect="off"
              spellCheck={false}
              enterKeyHint="search"
              aria-label="Код покупателя со сканера"
              placeholder="Код со сканера штрихкодов"
              className="w-full rounded-xl border-none bg-[#f0f2f4] py-2.5 pl-10 pr-3 text-sm text-[#111418] placeholder-[#94a3b8] transition-all focus:bg-white focus:outline-none focus:ring-2 focus:ring-primary"
            />
          </div>
          <button type="submit" className="btn-primary" disabled={!typed.trim()}>
            Найти
          </button>
        </form>
      }
    >
      <div
        className={`qr-viewfinder ${mirrored ? "is-mirrored" : ""} ${
          notice ? `is-${notice.tone}` : ""
        }`}
      >
        <video ref={videoRef} playsInline muted autoPlay aria-hidden="true" />
        {overlay ? (
          <div className="qr-state">
            <Icon name={overlay.icon} className="qr-state-icon" />
            <p className="qr-state-title">{overlay.title}</p>
            {overlay.text ? <p className="qr-state-text">{overlay.text}</p> : null}
            {overlay.retry ? (
              <button
                type="button"
                className="btn-secondary mt-3"
                onClick={() => setAttempt((n) => n + 1)}
              >
                <Icon name="refresh" className="text-[18px]" />
                Попробовать снова
              </button>
            ) : null}
          </div>
        ) : (
          <div className="qr-frame" aria-hidden="true">
            <span className="qr-corner is-tl" />
            <span className="qr-corner is-tr" />
            <span className="qr-corner is-bl" />
            <span className="qr-corner is-br" />
            <span className="qr-sweep">
              <span className="qr-scanline" />
            </span>
          </div>
        )}
      </div>

      <p
        className={`qr-hint ${notice ? `is-${notice.tone}` : ""}`}
        role="status"
        aria-live="polite"
      >
        <Icon
          name={notice ? (notice.tone === "error" ? "error" : "person_search") : "info"}
          className="mt-px shrink-0 text-[18px]"
        />
        <span>{notice ? notice.text : HINT}</span>
      </p>
    </BottomSheet>
  );
}
