"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";

import { DISMISS_VELOCITY, DRAG_SLOP, velocity } from "@/components/cabinet/useSheetDrag";
import { haptic, type Haptic } from "@/lib/haptics";
import { motionMs } from "@/lib/motion";

/**
 * Всплывающие уведомления — порт static/js/toast.js.
 *
 * В оригинале это была глобальная функция `window.showToast`, которую вызывал
 * любой скрипт страницы. Здесь — контекст: тост принадлежит дереву компонентов,
 * а не окну, поэтому он исчезает вместе с разделом и не переживает переход
 * между страницами в виде висящего таймера.
 *
 * Текст всегда вставляется как текст, никогда как разметка: в сообщение попадают
 * имена файлов и ответы сервера, то есть чужой ввод. В toast.js ровно по этой
 * причине узлы создавались через DOM API вместо innerHTML — в JSX это
 * получается само.
 */

export type ToastType = "success" | "error" | "info" | "warning";

/**
 * `exiting` — тост, который доживает свой выход и уже не считается живым.
 *
 * Убрать его из списка сразу нельзя: узел исчезает вместе с состоянием, и
 * анимировать становится нечего. Поэтому уход разбит на два шага — за
 * длительность выхода до конца жизни ставится флаг, а сам тост снимается,
 * когда движение доехало.
 */
type ToastAction = {
  label: string;
  onClick: () => void;
};

/**
 * Что можно попросить у тоста сверх текста и типа.
 *
 * `action` — одна кнопка справа: «Вернуть» после удаления блока, «Отменить»
 * после снятия сердца. Нажатие зовёт обработчик и снимает тост. Это и есть
 * отмена вместо подтверждения: вопрос «точно удалить?» до действия отвлекает
 * каждый раз, а кнопка возврата после — только когда промахнулись.
 *
 * `duration` — сколько держать, мс. По умолчанию 4 с, у ошибки и у тоста с
 * действием дольше: их надо успеть прочитать и успеть нажать.
 */
export type ToastOptions = {
  type?: ToastType;
  action?: ToastAction;
  duration?: number;
};

type Toast = {
  id: number;
  message: string;
  type: ToastType;
  action: ToastAction | null;
  exiting: boolean;
};

/**
 * Второй аргумент — тип строкой (так зовут сто с лишним мест) или объект с
 * настройками. Обе формы равноправны, новую заводить не пришлось.
 */
export type ShowToast = (message: string, typeOrOptions?: ToastType | ToastOptions) => void;

const ToastContext = createContext<ShowToast | null>(null);

const STYLES: Record<ToastType, string> = {
  success: "bg-green-600 text-white",
  error: "bg-red-600 text-white",
  info: "bg-blue-600 text-white",
  warning: "bg-amber-600 text-white",
};

const ICONS: Record<ToastType, string> = {
  success: "check_circle",
  error: "error",
  info: "info",
  warning: "warning",
};

const LIFETIME_MS = 4000;
/** Ошибку читают дольше: у неё текст от сервера, и он длиннее «Сохранено». */
const ERROR_LIFETIME_MS = 8000;
/** Тост с кнопкой стоит, пока её можно успеть нажать. */
const ACTION_LIFETIME_MS = 7000;

/**
 * Сколько тостов живёт разом. Четвёртый убирает самый старый: стойка стоит
 * поверх шапки экрана, и шесть ошибок автосохранения друг под другом закрывали
 * её целиком вместе с кнопкой, которой их источник выключается.
 */
const MAX_ALIVE = 3;

/**
 * Такт на тип сообщения — единственная точка, из которой исход отвечает
 * пальцу. Тостов в коде больше сотни, и отклик им достаётся отсюда, а не
 * припиской у каждого вызова.
 *
 * У `info` такта нет намеренно: вибрация означает «обрати внимание», а это
 * ровно то, чего сообщение к сведению не просит. Стук на каждый тост
 * превратился бы в фон, на котором не слышно ошибку.
 */
const TACTS: Record<ToastType, Haptic | null> = {
  success: "done",
  error: "fail",
  warning: "warn",
  info: null,
};

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const nextId = useRef(1);
  const timers = useRef<ReturnType<typeof setTimeout>[]>([]);
  // Живые тосты со стороны скрипта: кто на экране и когда ему уходить. Нужны
  // `showToast`, который решает до `setToasts` — повтор это или новое
  // сообщение — и читать для этого состояние из замыкания не может.
  const alive = useRef<
    { id: number; key: string | null; timer: ReturnType<typeof setTimeout> }[]
  >([]);

  // Уход тоста: сначала флаг выхода, через длительность выхода — снятие.
  // Одна функция на таймер, крестик и кнопку действия: три пути к одному
  // исходу разошлись бы на первой правке длительности.
  const dismiss = useCallback((id: number) => {
    // Длительность выхода читается из шкалы, а не пишется числом: продублированные
    // 150 разошлись бы с `--duration-fast` на первой же её правке, и тост начал
    // бы либо исчезать на середине движения, либо стоять погасшим.
    const exitMs = motionMs("fast");
    const entry = alive.current.find((t) => t.id === id);
    if (entry) clearTimeout(entry.timer);
    alive.current = alive.current.filter((t) => t.id !== id);
    setToasts((prev) => prev.map((t) => (t.id === id ? { ...t, exiting: true } : t)));
    timers.current.push(
      setTimeout(() => setToasts((prev) => prev.filter((t) => t.id !== id)), exitMs),
    );
  }, []);

  const showToast = useCallback<ShowToast>(
    (message, typeOrOptions = "success") => {
      const options: ToastOptions =
        typeof typeOrOptions === "string" ? { type: typeOrOptions } : typeOrOptions;
      const type = options.type ?? "success";
      const action = options.action ?? null;
      const lifetime =
        options.duration ??
        (action ? ACTION_LIFETIME_MS : type === "error" ? ERROR_LIFETIME_MS : LIFETIME_MS);
      const leaveIn = lifetime - motionMs("fast");

      // То же сообщение, что уже на экране, второй плашкой не встаёт: тосту
      // продлевается жизнь. Автосохранение, которое падает раз за разом, иначе
      // выстраивало стопку одинаковых ошибок. Тост с действием под это не
      // подпадает: два «Блок удалён» возвращают два разных блока.
      const key = action ? null : `${type}:${message}`;
      const same = key ? alive.current.find((t) => t.key === key) : undefined;
      if (same) {
        clearTimeout(same.timer);
        same.timer = setTimeout(() => dismiss(same.id), leaveIn);
        return;
      }

      const id = nextId.current++;
      setToasts((prev) => [...prev, { id, message, type, action, exiting: false }]);

      const tact = TACTS[type];
      if (tact) haptic(tact);

      alive.current.push({ id, key, timer: setTimeout(() => dismiss(id), leaveIn) });
      while (alive.current.length > MAX_ALIVE) dismiss(alive.current[0].id);
    },
    [dismiss],
  );

  // Таймеры переживают размонтирование, если их не снять: тост уже не на экране,
  // а setState всё равно сработает.
  useEffect(() => {
    const pending = timers.current;
    return () => {
      pending.forEach(clearTimeout);
      alive.current.forEach((t) => clearTimeout(t.timer));
    };
  }, []);

  return (
    <ToastContext.Provider value={showToast}>
      {children}
      {/* На телефоне стойка тостов наверху, под вырезом экрана. Низ там занят
          целиком: нижняя панель, ящик «Ещё», полоса выбора товаров, полоса
          блоков редактора статьи, клавиатура. Пока тост стоял над панелью, он
          считал отступ только от неё и в редакторе статьи ложился на кнопку
          «Удалить» у блока. `env(safe-area-inset-top)` обязателен: в
          установленном приложении содержимое уходит под строку состояния.

          На широком экране место прежнее, справа внизу: там низ свободен, а
          верх занят шапками разделов.

          Слой — `--z-toast` из `globals.css`, и он выше шторок: тост чаще всего
          показывает как раз шторка, так что спрятанный под ней он не дошёл бы
          до человека. Выше тоста встаёт только навигация, и только пока она
          выехала на экран — `cabinet/useOverToast.ts`. */}
      {/* Две живые области в одной колонке: ошибки — `alert`, диктор читает
          их сразу; остальное — `status`, читается, когда он замолчит. Одна
          область на всё означала бы, что «Не удалось сохранить» ждёт своей
          очереди за «Скопировано». `contents` оставляет колонку одной. */}
      <div className="pointer-events-none fixed top-[calc(env(safe-area-inset-top,0px)+0.75rem)] right-4 left-4 z-[var(--z-toast)] flex flex-col items-center gap-2 md:top-auto md:right-6 md:bottom-[calc(1.5rem_+_var(--corner-stack,0px))] md:left-auto md:items-end">
        <div role="alert" className="contents">
          {toasts.filter((toast) => toast.type === "error").map((toast) => (
            <ToastView key={toast.id} toast={toast} onDismiss={dismiss} />
          ))}
        </div>
        <div role="status" aria-live="polite" className="contents">
          {toasts.filter((toast) => toast.type !== "error").map((toast) => (
            <ToastView key={toast.id} toast={toast} onDismiss={dismiss} />
          ))}
        </div>
      </div>
    </ToastContext.Provider>
  );
}

/** Та же граница, что у `cabinet/usePhone`: ниже неё тост живёт наверху. */
const PHONE_QUERY = "(max-width: 767px)";
/** Доля высоты тоста, после которой отпускание убирает его, а не возвращает. */
const SWIPE_RATIO = 0.5;
/** Вниз тост не тянется, а упирается: за палец идёт пятая часть пути. */
const SWIPE_RESIST = 0.2;

type Swipe = {
  pointerId: number;
  startY: number;
  samples: { y: number; t: number }[];
  dragging: boolean;
};

/**
 * Один тост. Приезжает и уезжает туда, где живёт сам: на телефоне — вверх, за
 * край экрана, на широком экране — вниз.
 *
 * На телефоне его можно смахнуть вверх, тем же путём, которым он уходит сам.
 * Жест читается здесь же, а не в `useSheetDrag`: у шторки он двигает панель с
 * затемнением и доводкой по высоте, у тоста — одну плашку. Общими остались
 * числа, по которым палец отличают от нажатия и бросок от передумавшего
 * (`DRAG_SLOP`, `DISMISS_VELOCITY`): две разные чувствительности на одном
 * экране читались бы как два интерфейса.
 *
 * Сдвиг пишется в `style.translate` в обход React: на каждый кадр жеста
 * перерисовывать дерево незачем. Захват указателя берётся только после
 * `DRAG_SLOP` — взятый сразу, он увёл бы `click` с кнопки «Вернуть».
 *
 * Вход задан через `@starting-style` (вариант `starting:`), то есть стилями,
 * а не состоянием: React вставляет узел, браузер применяет начальные
 * значения и сам ведёт переход. Отдельного «появился» в коде не заводится.
 *
 * `scale-[0.96]`, а не ноль: из ничего в реальном мире не появляется ничто, и
 * вырастающий из точки тост читается как фокус, а не как сообщение.
 *
 * Выход короче входа (`fast` против `base`) и по обычной кривой: приезд — это
 * сообщение, которое надо успеть заметить, а уезд — уборка за собой. Путь тот
 * же самый: уехавший вбок тост означал бы, что пришёл он откуда-то ещё.
 *
 * На телефоне сдвиг входа и выхода — собственная высота тоста (`-100%`), а не
 * 12px: плашка выезжает из-за края экрана, и короткий сдвиг там читался бы как
 * дрожание, а не как приезд.
 *
 * Длительность и кривая ставятся выбором, а не двумя классами разом:
 * `duration-fast` и `duration-base` — обе пишут `transition-duration`
 * напрямую, и, стоя на одном элементе, спорили бы порядком в готовом CSS.
 *
 * Крестик есть у каждого тоста: раньше закрыть его было нельзя, и ошибка с
 * длинным текстом либо не дочитывалась, либо стояла на пути к кнопке под ней.
 */
function ToastView({ toast, onDismiss }: { toast: Toast; onDismiss: (id: number) => void }) {
  const swipe = useRef<Swipe | null>(null);
  // Жест закончился перетаскиванием: `click`, который браузер пришлёт следом,
  // относится к нему, а не к кнопке под пальцем.
  const swallowClick = useRef(false);

  const settle = (el: HTMLElement, away: boolean) => {
    // Пустая строка возвращает переход из классов: дальше плашку ведёт CSS, от
    // того места, где её оставил палец.
    el.style.transition = "";
    el.style.translate = away ? "0 -150%" : "";
    if (away) el.style.opacity = "0";
  };

  const onPointerDown = (event: React.PointerEvent<HTMLDivElement>) => {
    if (toast.exiting || !window.matchMedia(PHONE_QUERY).matches) return;
    swallowClick.current = false;
    swipe.current = {
      pointerId: event.pointerId,
      startY: event.clientY,
      samples: [{ y: event.clientY, t: event.timeStamp }],
      dragging: false,
    };
  };

  const onPointerMove = (event: React.PointerEvent<HTMLDivElement>) => {
    const s = swipe.current;
    if (!s || s.pointerId !== event.pointerId) return;
    const dy = event.clientY - s.startY;
    if (!s.dragging) {
      if (Math.abs(dy) < DRAG_SLOP) return;
      s.dragging = true;
      event.currentTarget.setPointerCapture(event.pointerId);
      event.currentTarget.style.transition = "none";
    }
    s.samples.push({ y: event.clientY, t: event.timeStamp });
    event.currentTarget.style.translate = `0 ${dy < 0 ? dy : dy * SWIPE_RESIST}px`;
  };

  const onPointerEnd = (event: React.PointerEvent<HTMLDivElement>) => {
    const s = swipe.current;
    if (!s || s.pointerId !== event.pointerId) return;
    swipe.current = null;
    if (!s.dragging) return;
    swallowClick.current = true;
    const el = event.currentTarget;
    const dy = event.clientY - s.startY;
    // Скорость вверх отрицательная: у шторки тот же замер закрывает движением вниз.
    const thrown = dy < 0 && velocity(s.samples) < -DISMISS_VELOCITY;
    const away =
      event.type !== "pointercancel" && (thrown || -dy > el.offsetHeight * SWIPE_RATIO);
    settle(el, away);
    if (away) onDismiss(toast.id);
  };

  return (
    <div
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerEnd}
      onPointerCancel={onPointerEnd}
      onClickCapture={(event) => {
        if (!swallowClick.current) return;
        swallowClick.current = false;
        event.preventDefault();
        event.stopPropagation();
      }}
      // `pan-x` отдаёт вертикальный жест странице только там, где тост не
      // смахивают: без него браузер забрал бы палец под прокрутку и прислал
      // `pointercancel` на первом же сдвиге.
      className={`pointer-events-auto flex max-w-96 items-center gap-2 rounded-xl py-2 pl-5 pr-2 text-sm font-medium shadow-lg transition-[opacity,translate,scale] max-md:touch-pan-x max-md:select-none starting:-translate-y-full starting:scale-[0.96] starting:opacity-0 md:starting:translate-y-3 ${
        toast.exiting
          ? "-translate-y-full opacity-0 duration-fast ease-out md:translate-y-2"
          : "duration-base ease-settle"
      } ${STYLES[toast.type]}`}
    >
      <span className="material-symbols-outlined text-xl">{ICONS[toast.type]}</span>
      <span className="py-1">{toast.message}</span>
      {toast.action ? (
        <button
          type="button"
          onClick={() => {
            toast.action?.onClick();
            onDismiss(toast.id);
          }}
          className="ml-1 h-9 shrink-0 rounded-lg bg-white/20 px-3 text-sm font-bold transition-colors hover:bg-white/30"
        >
          {toast.action.label}
        </button>
      ) : null}
      <button
        type="button"
        onClick={() => onDismiss(toast.id)}
        aria-label="Закрыть уведомление"
        className="flex size-9 shrink-0 items-center justify-center rounded-lg opacity-80 transition-[opacity,background-color] hover:bg-white/20 hover:opacity-100"
      >
        <span className="material-symbols-outlined text-[20px]">close</span>
      </button>
    </div>
  );
}

/**
 * Вне провайдера возвращает функцию-заглушку, а не бросает исключение: тост —
 * украшение, и падать всей страницей из-за того, что уведомление некуда
 * показать, несоразмерно.
 */
export function useToast() {
  const ctx = useContext(ToastContext);
  const fallback = useMemo(() => () => {}, []);
  return ctx ?? fallback;
}
