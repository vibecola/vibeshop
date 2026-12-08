/**
 * Уведомления о новых заказах на этом устройстве: что умеет среда и что
 * сказать человеку, если не умеет (NEC-456).
 *
 * Файл без импортов и без обращений к `window` при загрузке: его функции
 * гоняет `npm run test:push` под голым Node. Браузерные объекты читает только
 * `readPushEnvironment`.
 */

export type PushSupport =
  | { kind: "ready" }
  | { kind: "ios-install" }
  | { kind: "ios-update" }
  | { kind: "unsupported" }
  | { kind: "denied"; ios: boolean };

export type PushEnvironment = {
  userAgent: string;
  maxTouchPoints: number;
  /** Сайт открыт с экрана «Домой» — класс `pwa-standalone` от `StandaloneFlag`. */
  standalone: boolean;
  hasPushManager: boolean;
  hasServiceWorker: boolean;
  hasNotification: boolean;
  permission: string | null;
};

export function isIosDevice(userAgent: string, maxTouchPoints: number): boolean {
  // Safari на iPad представляется Mac, и отличает его только сенсорный экран:
  // у настоящего Mac точек касания нет.
  return /iPhone|iPad|iPod/.test(userAgent) || (/Macintosh/.test(userAgent) && maxTouchPoints > 1);
}

export function pushSupport(env: PushEnvironment): PushSupport {
  const ios = isIosDevice(env.userAgent, env.maxTouchPoints);
  // На iOS уведомления есть только у сайта на экране «Домой». Во вкладке
  // PushManager отсутствует вовсе, и без этой ветки человек прочитал бы «не
  // поддерживается» вместо того, что ему на самом деле нужно сделать.
  if (ios && !env.standalone) return { kind: "ios-install" };
  const capable = env.hasPushManager && env.hasServiceWorker && env.hasNotification;
  if (!capable) return ios ? { kind: "ios-update" } : { kind: "unsupported" };
  if (env.permission === "denied") return { kind: "denied", ios };
  return { kind: "ready" };
}

export function readPushEnvironment(): PushEnvironment {
  const hasNotification = "Notification" in window;
  return {
    userAgent: navigator.userAgent,
    maxTouchPoints: navigator.maxTouchPoints ?? 0,
    // Тот же ответ, что читают заставка и нижняя панель: второй проверки
    // «установлено ли» заводить нельзя, они разойдутся.
    standalone: document.documentElement.classList.contains("pwa-standalone"),
    hasPushManager: "PushManager" in window,
    hasServiceWorker: "serviceWorker" in navigator,
    hasNotification,
    permission: hasNotification ? Notification.permission : null,
  };
}

export function supportMessage(support: PushSupport): string | null {
  switch (support.kind) {
    case "ready":
      return null;
    case "ios-install":
      return "На iPhone и iPad уведомления приходят только с экрана «Домой». Установите приложение и откройте кабинет оттуда";
    case "ios-update":
      return "Обновите iOS до версии 16.4 или новее, чтобы получать уведомления";
    case "unsupported":
      return "Здесь уведомления не поддерживаются. Откройте кабинет в Chrome, Edge, Firefox или Safari";
    case "denied":
      return support.ios
        ? "Уведомления запрещены. Разрешите их в Настройках: Уведомления, Благоустрой"
        : "Уведомления запрещены для этого сайта. Разрешите их в настройках сайта: значок слева от адреса";
  }
}

/** Публичный VAPID-ключ сервера (base64url) в байты для `pushManager.subscribe`. */
export function applicationServerKey(base64url: string) {
  const base64 = base64url.replace(/-/g, "+").replace(/_/g, "/");
  const padded = base64.padEnd(Math.ceil(base64.length / 4) * 4, "=");
  const binary = atob(padded);
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) {
    bytes[index] = binary.charCodeAt(index);
  }
  return bytes;
}

/** Подписана ли существующая подписка тем же ключом, что отдаёт сервер сейчас. */
export function sameKey(current: ArrayBuffer | null, expected: Uint8Array): boolean {
  if (!current) return false;
  const bytes = new Uint8Array(current);
  if (bytes.length !== expected.length) return false;
  return bytes.every((byte, index) => byte === expected[index]);
}

// Тот же пояс, которым режутся сутки в письмах и аналитике: зритель из другого
// пояса иначе увидит у доставки одно время, а в письме о заказе — другое.
const DAY = new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "long", timeZone: "Europe/Moscow" });
const TIME = new Intl.DateTimeFormat("ru-RU", { hour: "2-digit", minute: "2-digit", timeZone: "Europe/Moscow" });

export function enabledSince(iso: string): string {
  return `Включено ${DAY.format(new Date(iso))}`;
}

export function lastDelivery(iso: string | null): string {
  if (!iso) return "Уведомлений ещё не было";
  const date = new Date(iso);
  return `Последнее уведомление: ${DAY.format(date)}, ${TIME.format(date)}`;
}
