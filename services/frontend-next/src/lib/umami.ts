/**
 * Браузерный доступ к трекеру Umami: события, идентификация, выключение.
 *
 * Один владелец у трёх вопросов, на которых аналитика уже ломалась молча:
 *
 *   • «трекер уже загрузился?» Его грузит `next/script` после интерактивности,
 *     а события шлют эффекты первой отрисовки. Раньше `track` при отсутствии
 *     трекера просто выходил, и `setup_started_*` терялся на каждом заходе.
 *     Теперь ранние вызовы ждут в очереди;
 *   • «это правда трекер?» Элемент с `id="umami"` браузер тоже отдаёт как
 *     `window.umami`. Ровно так все события и пропали с переездом кабинетов
 *     (см. `TrackerScripts`). Поэтому готовность — это `track`-функция, а не
 *     наличие свойства;
 *   • «чья это сессия?» Роль и номер кабинета уезжают свойствами сессии
 *     (`identify` с данными), а НЕ `distinctId`. Umami считает id сессии из
 *     IP, браузера и `distinctId`: стоит его назвать, и вход разрывает сессию
 *     надвое, гостевую и именную. Воронки же считаются внутри одной сессии, и
 *     главная из них, «пришёл → зарегистрировался → опубликовал первый
 *     товар», оборвалась бы ровно на входе. Сегменты по свойствам сессии
 *     (`role`, `company_id`) в 3.4 работают и без него.
 *
 * Трекер — украшение: ни один вызов отсюда не бросает и не ждёт сети.
 */

type UmamiApi = {
  /** Появился в Umami 2.7; на старом девовом трекере его может не быть. */
  identify?: (data: Record<string, unknown>) => void;
  track?: (event: string, data?: Record<string, unknown>) => void;
};

declare global {
  interface Window {
    umami?: UmamiApi;
  }
}

/** Ключ, по которому сам трекер решает молчать. Имя задано Umami. */
const DISABLED_KEY = "umami.disabled";

const POLL_MS = 500;
/** Нет трекера через десять секунд — его нет вообще: пустой адрес или блокировщик. */
const GIVE_UP_MS = 10_000;

type Job = (umami: UmamiApi) => void;

let queue: Job[] = [];
let poll: ReturnType<typeof setInterval> | null = null;

/** Что уже отправлено в `identify`: оболочка кабинета монтируется на каждый переход. */
let identifiedAs: string | null = null;

function ready(): UmamiApi | null {
  if (typeof window === "undefined") return null;
  const umami = window.umami;
  return typeof umami?.track === "function" ? umami : null;
}

function whenReady(job: Job): void {
  if (typeof window === "undefined") return;
  const umami = ready();
  if (umami) {
    job(umami);
    return;
  }
  queue.push(job);
  if (poll) return;

  const startedAt = Date.now();
  poll = setInterval(() => {
    const loaded = ready();
    if (!loaded && Date.now() - startedAt < GIVE_UP_MS) return;
    if (poll) clearInterval(poll);
    poll = null;
    const jobs = queue;
    queue = [];
    if (loaded) for (const run of jobs) run(loaded);
  }, POLL_MS);
}

/** Событие Umami. Вызванное раньше загрузки трекера дождётся его. */
export function trackEvent(event: string, data?: Record<string, unknown>): void {
  whenReady((umami) => umami.track?.(event, data));
}

/**
 * Привязать сессию к кабинету: роль и номер компании или специалиста.
 *
 * Свойствами, а не `distinctId` — почему, написано в шапке файла. Номера
 * пользователя здесь нет намеренно: персональный идентификатор в трекере —
 * это то, что потом объясняешь в запросе на удаление данных.
 */
export function identifyVisitor(data: Record<string, unknown>): void {
  const key = JSON.stringify(data);
  if (identifiedAs === key) return;
  identifiedAs = key;
  whenReady((umami) => umami.identify?.(data));
}

/**
 * Выключить трекер в этом браузере насовсем.
 *
 * Для команды: вход в админку помечает браузер, и трекер молчит в нём дальше
 * под любым аккаунтом. Иначе проверка кабинета компании с рабочего ноутбука
 * считается живой компанией: до этой правки треть посетителей месяца была
 * нашим же городом. Снять пометку: `localStorage.removeItem("umami.disabled")`.
 */
export function disableTracking(): void {
  try {
    window.localStorage.setItem(DISABLED_KEY, "1");
  } catch {
    // Хранилище закрыто (приватное окно): трекер останется включён, не беда.
  }
}
