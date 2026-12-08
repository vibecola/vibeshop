/**
 * Шкала движения со стороны скрипта.
 *
 * Сами значения живут в `app/globals.css` (`@theme`) и сюда не переписываются:
 * длительность, продублированная числом в TS, разойдётся с CSS на первой же
 * правке и разведёт одно движение на два. Отсюда два правила:
 *
 * - **кривая в JS пишется как `var(--ease-settle)`**, прямо в строку стиля.
 *   `transition-timing-function` принимает `var()`, поэтому значение кривой
 *   скрипту знать не нужно вовсе;
 * - **длительность, если она нужна числом, читается** через `motionMs`.
 *
 * Второе место — вопрос про `prefers-reduced-motion`. Переходы и ключевые
 * кадры глушит правило в `globals.css`, одно на весь документ, и спрашивать
 * про них скрипту не о чем. Но движение бывает и не переходом: автопрокрутка
 * карусели — это таймер, а смена ширины сайдбара — смена класса через два
 * кадра. Их выключает только явная проверка, и задавать её обязаны здесь, а не
 * своим `matchMedia` в каждом файле: разойдясь в формулировке запроса, экраны
 * разойдутся и в том, кого считают попросившим о покое.
 */

const QUERY = "(prefers-reduced-motion: reduce)";

/** Разовый вопрос: годится там, где решение принимается один раз. */
export function prefersReducedMotion(): boolean {
  if (typeof window === "undefined") return false;
  return window.matchMedia?.(QUERY).matches ?? false;
}

/**
 * Тот же запрос списком, на который можно подписаться.
 *
 * Нужен там, где настройку меняют на ходу и это обязано что-то сделать прямо
 * сейчас: карусель на публичной половине по такой смене останавливается или
 * запускается заново, а не ждёт перезагрузки страницы.
 */
export function matchReducedMotion(): MediaQueryList {
  return window.matchMedia(QUERY);
}

export type MotionDuration = "fast" | "base" | "slow" | "drift";

/**
 * Длительность из шкалы, в миллисекундах.
 *
 * Читается из той же переменной, которой пользуются классы, — второй записи
 * числа в коде не появляется. Значение считается один раз на имя: смена темы
 * на ходу здесь не предусмотрена, а `getComputedStyle` в обработчике жеста
 * вызывать незачем.
 *
 * Запасное значение нужно ровно на один случай — кадр, в котором стилей ещё
 * нет (SSR, разбор CSS). Ни один жест в этот кадр не попадает: чтобы потянуть
 * шторку, её надо сначала увидеть.
 */
const FALLBACK: Record<MotionDuration, number> = {
  fast: 150,
  base: 200,
  slow: 300,
  drift: 500,
};

const cache = new Map<MotionDuration, number>();

export function motionMs(name: MotionDuration): number {
  const hit = cache.get(name);
  if (hit !== undefined) return hit;
  if (typeof window === "undefined") return FALLBACK[name];

  const raw = getComputedStyle(document.documentElement)
    .getPropertyValue(`--duration-${name}`)
    .trim();
  // В переменной стоит `150ms`; `parseFloat` берёт число и отбрасывает
  // единицу. Секунды в шкале не используются, поэтому пересчёта нет.
  const ms = raw.endsWith("ms") ? parseFloat(raw) : NaN;
  // Пустой ответ — это «стилей ещё нет», а не «в шкале ноль». Запоминать его
  // нельзя: запомненное запасное число пережило бы загрузку CSS и осталось бы
  // единственной правдой о длительности до конца жизни вкладки.
  if (!Number.isFinite(ms)) return FALLBACK[name];
  cache.set(name, ms);
  return ms;
}
