"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { Icon, type IconName } from "@/components/icons";
import { motionMs, prefersReducedMotion } from "@/lib/motion";
import type { EmailStatus } from "@/lib/session";

import type { CabinetNavItem } from "./CabinetChrome";
import { NavLink } from "./NavLink";
import { allowNavigation } from "./useConnection";
import { requestLeave } from "./useUnsavedGuard";
import { useOverToast } from "./useOverToast";
import { useSheetDrag } from "./useSheetDrag";
import { useTabScrub } from "./useTabScrub";

/**
 * Нижняя навигация кабинета — только для телефона (`md:hidden`).
 *
 * Заменяет собой бургер с выезжающим сайдбаром: на экране шириной в телефон
 * сайдбар был десктопным меню, повёрнутым набок, и открывался переключением
 * `hidden` → `fixed`, то есть появлялся без перехода. Разделов у кабинета
 * семь, в панель помещается четыре, остальное — в ящике за кнопкой «Ещё».
 *
 * Устроена как панель вкладок iOS: стеклянная таблетка с четырьмя вкладками
 * плавает над содержимым, рядом с ней отдельным кругом стоит «Ещё». Текущую
 * вкладку показывает пузырёк, который переезжает от пункта к пункту;
 * удержание пальца приподнимает таблетку, и пузырёк можно повести пальцем
 * на соседнюю вкладку (`useTabScrub`). Подписи под значками остаются: круг
 * «Ещё» без подписи читался бы как поиск, а не как меню. Стекло — CSS в
 * `globals.css` (`.tabbar-*`), почему не библиотека, сказано там же.
 *
 * Высота таблетки, её подъём над низом и место, которое панель забирает у
 * `<main>` и плавающих кнопок, объявлены один раз переменными
 * `--nav-bar-*` в `globals.css`: свою высоту здесь не пишет никто.
 *
 * «Ещё» открывает не модальную шторку поверх экрана, а ящик, приросший к
 * панели. Разница не косметическая: панель остаётся НАД затемнением, и
 * значок «Ещё» на глазах превращается в крестик. Накрой панель шторкой — и
 * этот морф произойдёт за закрытой дверью, а он и есть ответ на вопрос «как
 * это закрыть». Ящик выезжает снизу за плавающей панелью, его нижняя часть
 * видна сквозь стекло.
 *
 * Ящик утягивается вниз пальцем. Ручка сверху — обещание этого жеста, и
 * обещание выполняется: полоска, за которую нельзя взяться, врёт.
 */

/** Пункт ящика: раздел кабинета. */
type Tile = {
  key: string;
  icon: IconName;
  label: string;
  /** Подпись для узкой плитки сгруппированного ящика, см. `short` в меню. */
  short?: string;
  href: string;
  /** Группа меню (только у админки): в ящике по ней ставятся заголовки. */
  group?: string;
  /** Непрочитанные обращения в поддержку. */
  badge?: number;
  /** Жёлтая точка «привяжите почту» — та же, что на «Ещё», у плитки аккаунта. */
  warn?: boolean;
  /** Метка `data-tour`, если на плитку ссылается подсказка (`lib/tours.ts`). */
  tour?: string;
};

type Props = {
  /** Пункты панели, в порядке слева направо. Их всегда четыре: «Ещё» рядом. */
  primary: CabinetNavItem[];
  /** Всё остальное — в ящик. */
  more: Tile[];
  /**
   * Строка над плитками ящика — поиск админки. Нажатие по диалогу из неё
   * закрывает ящик: открытый, он стоит выше тоста и любой шторки, и поиск
   * открылся бы под ним.
   */
  drawerTop?: React.ReactNode;
  current: string;
  /** Непрочитанные обращения: точка на «Ещё», число на плитке поддержки. */
  unread: number;
  /** В ящике ждёт ещё что-то своё: новые предложения комплектации. */
  moreWaiting?: boolean;
  emailStatus: EmailStatus;
  /**
   * Карточка аккаунта под плитками: переключатель, настройки и выход
   * (`AccountSwitcher`). Функцией, а не узлом: шторкой аккаунтов управляет
   * эта панель — открывая её, закрывает ящик, а нажатием на «Ещё» закрывает
   * её саму. Шторка стоит под панелью, и круг «Ещё» над ней остаётся живым.
   */
  account: (sheet: AccountSheet) => React.ReactNode;
};

export type AccountSheet = {
  open: boolean;
  onOpen: () => void;
  onClose: () => void;
};

/**
 * На какой вкладке пузырёк стоял перед уходом со страницы.
 *
 * Панель живёт внутри страницы: общего layout'а у кабинета нет, каждый экран
 * рисует свой `CabinetShell`, а роутер Next держит сегменты маршрута под
 * разными ключами. Переход поэтому снимает всё поддерево страницы и монтирует
 * новое — вместе с панелью и пузырьком. CSS-переход через монтирование не
 * тянется: у свежего узла нет прежнего значения, от которого ехать, и он
 * рисуется сразу на месте. Отсюда и жалоба «вкладки переключаются без
 * перехода, а ящик выезжает»: ящик — это состояние живого компонента, а
 * переключение вкладок — новый компонент вместо старого.
 *
 * Переход переживает модуль: документ тот же, бандл не перезагружается.
 * Поэтому прежний индекс лежит здесь, а не в состоянии. Тот же приём, что у
 * ширины сайдбара, только там прошлое состояние приходится узнавать из
 * `Referer` (`sidebarEnterCompact`): ширину меняет и полная загрузка
 * документа, а панель бывает только на телефоне и только внутри Next.
 *
 * Хранилище тут не годится по той же причине, что и там: его читают после
 * первого кадра, то есть уже после того, как пузырёк нарисован.
 */
let lastIndex: number | null = null;

/**
 * Сценка значка, запущенная выбором вкладки: какой пункт и когда.
 *
 * Значок выбранной вкладки проигрывает короткое движение (кадры
 * `.tabbar-play-*` в `globals.css`) и возвращается в тот же контур.
 * Запускается сценка в момент выбора — на тапе или на отпускании после
 * ведения, — чтобы отклик пришёл сразу, а не после ответа сервера. Но
 * переход размонтирует панель вместе с играющим значком (см. `lastIndex`
 * выше), и новая панель обязана продолжить сценку с того же кадра, а не
 * начать заново и не оборвать. Поэтому момент запуска лежит в модуле: свежая
 * панель читает его на первом кадре и ставит отрицательную задержку на
 * прошедшее время. Прошло больше длительности — сценка доиграла ещё на
 * старой панели, и продолжать нечего.
 *
 * `seq` меняется на каждом запуске и стоит ключом у обёртки значка:
 * повторный тап по той же вкладке пересоздаёт узел, и кадры идут с начала.
 */
let lastPlay: { index: number; at: number; seq: number } | null = null;

type Play = { index: number; seq: number; delayMs: number };

/**
 * Переезд пузырька, начатый тапом: откуда, куда и когда.
 *
 * Пузырёк трогается на самом тапе, а не после прихода страницы: роутер
 * отвечает не мгновенно, и всё это время он стоял бы под старой вкладкой,
 * пока значок уже играет сценку. Но за `--duration-slow` страница может
 * успеть приехать, и свежая панель нарисовала бы пузырёк сразу на месте —
 * с прыжком с середины пути. Поэтому момент старта лежит в модуле, как у
 * сценки: новая панель начинает тот же переход с прежней вкладки и ставит
 * `transition-delay` на минус прошедшее время, то есть подхватывает его с
 * того же кадра. Отрицательная задержка у перехода работает так же, как у
 * ключевых кадров.
 *
 * После ведения пальцем этого нет намеренно: там пузырёк уже стоит под
 * колонкой, на которой отпустили, и доводка короче кадра.
 */
let lastMove: { from: number; to: number; at: number } | null = null;

/**
 * Откуда пузырёк едет на первом кадре новой панели и с какой задержкой.
 *
 * `from: null` значит «ехать неоткуда, рисуем сразу на месте»: первая
 * страница в документе, возврат на ту же вкладку или `-1` с любой стороны.
 * Последнее важно: `-1` — это не позиция, а погашенный пузырёк (раздел живёт
 * в ящике), и «переход» от него свёлся бы к рывку в нулевую колонку под
 * гаснущую прозрачность.
 */
function enterState(activeIndex: number): { from: number | null; resumeMs: number | null } {
  if (activeIndex >= 0 && lastMove && lastMove.to === activeIndex && lastMove.from >= 0) {
    const elapsed = performance.now() - lastMove.at;
    if (elapsed < motionMs("slow")) return { from: lastMove.from, resumeMs: -elapsed };
    // Доехал ещё на старой панели: `lastIndex` уже равен новой вкладке, и
    // ниже это даст «рисуем на месте».
  }
  return lastIndex !== null && lastIndex >= 0 && activeIndex >= 0 && lastIndex !== activeIndex
    ? { from: lastIndex, resumeMs: null }
    : { from: null, resumeMs: null };
}

export function BottomNav({
  primary,
  more,
  drawerTop,
  current,
  unread,
  moreWaiting = false,
  emailStatus,
  account,
}: Props) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  // Шторка аккаунтов из ящика. Ящик и она на экране одновременно не бывают:
  // открывая шторку, ящик уезжает, а «Ещё» при открытой шторке закрывает её
  // и возвращает ящик, из которого человек в неё пришёл.
  const [accountOpen, setAccountOpen] = useState(false);
  const closeAccount = useCallback(() => setAccountOpen(false), []);
  // Пока ящик на экране, панель и её затемнение стоят выше тоста: иначе плашка
  // «Письма о новых заказах включены» с прошлого экрана накрывает плитки.
  const overToast = useOverToast(open);
  const panelRef = useRef<HTMLDivElement>(null);
  const scrimRef = useRef<HTMLDivElement>(null);
  const rowRef = useRef<HTMLDivElement>(null);
  const slotRef = useRef<HTMLSpanElement>(null);
  const lensRef = useRef<HTMLSpanElement>(null);

  // Аппаратная кнопка «назад» и Esc закрывают ящик, а не уносят со страницы.
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);

  // Жест утягивания вниз общий с фильтрами товаров: обе шторки кабинета
  // обязаны закрываться одинаково. Физика и её числа — в useSheetDrag.
  // Тело сгруппированного ящика (у админки): оно листается, и за него ящик
  // утягивают, только когда список стоит в начале. У обычного ящика его нет.
  const bodyRef = useRef<HTMLDivElement>(null);
  const dragHandlers = useSheetDrag({
    open,
    onDismiss: () => setOpen(false),
    panelRef,
    scrimRef,
    scrollRef: bodyRef,
  });

  /*
   * Отклик на нажатие — `active:scale-95`, тот же, что у кнопок по всему
   * кабинету. Панель без него была единственной поверхностью, которая на тап
   * не отвечала ничем: цвет меняется только у того пункта, куда УЖЕ пришли,
   * то есть после перехода, а до перехода палец не получал ответа вовсе.
   *
   * В списке перехода стоит `scale`, а не `transform`, и это та же поправка,
   * что у морфа бургера ниже: в Tailwind v4 `scale-95` объявляет
   * самостоятельное свойство `scale`, и со списком из одного `transform`
   * нажатие применялось бы мгновенно, без возврата.
   */
  const itemBase =
    "relative z-10 flex flex-1 min-w-0 flex-col items-center justify-center gap-0.5 " +
    "transition-[color,scale] duration-fast ease-settle active:scale-95";

  /*
   * Какая вкладка текущая по адресу. `-1` — «ни одна»: так бывает на
   * разделах, которые живут в ящике (поддержка), и пузырёк тогда гаснет, а
   * не встаёт под случайным пунктом.
   */
  const activeIndex = primary.findIndex((item) => item.href === current);
  const columns = primary.length;

  /*
   * Ящик по группам — у админки: в ней тридцать с лишним разделов, и сетка
   * из двух колонок без заголовков стала бы стеной плиток в три экрана. Тогда
   * плитки мельче (три в ряд), над каждой группой её название, как в
   * сайдбаре, а ящик ограничен по высоте и листается внутри.
   */
  const grouped = more.some((tile) => tile.group);
  // Поддержка закреплена в панели — число стоит на её вкладке, и точка на
  // «Ещё» повторяла бы его вторым сигналом об одном и том же.
  const supportPinned = primary.some((item) => item.support);
  const drawerWaiting = (unread > 0 && !supportPinned) || moreWaiting;

  // Открытый ящик показывает текущий раздел: в длинном списке он мог уехать
  // ниже края, и человек не видел бы, где находится.
  useEffect(() => {
    if (!open || !grouped) return;
    const body = bodyRef.current;
    const here = body?.querySelector<HTMLElement>('[aria-current="page"]');
    if (!body || !here) return;
    const top = here.offsetTop - body.clientHeight / 2 + here.offsetHeight / 2;
    body.scrollTop = Math.max(0, top);
  }, [open, grouped]);

  /*
   * Вкладка, которую выбрали (тапом или пальцем), но страница ещё едет.
   * Роутер отвечает не мгновенно, и всё это время пузырёк и цвет обязаны
   * стоять там, куда нажали, а не ждать ответа под старой вкладкой.
   * Сбрасывается сменой адреса: обычно вместе с ней панель и вовсе
   * монтируется заново.
   */
  const [pending, setPending] = useState<number | null>(null);
  useEffect(() => {
    setPending(null);
    // Жест оставил пузырьку положение в пикселях, чтобы он не дёрнулся, пока
    // страница едет. Адрес сменился: возвращаем его правилу CSS, где
    // положение в процентах и переживёт поворот экрана.
    if (slotRef.current) slotRef.current.style.transform = "";
  }, [current]);

  // Первый кадр после перехода: если сценка выбранной вкладки ещё идёт,
  // продолжаем её с прошедшего времени. `performance.now()` здесь, а не в
  // эффекте: значение нужно до отрисовки, иначе первый кадр будет статичным.
  const [play, setPlay] = useState<Play | null>(() => {
    if (!lastPlay || lastPlay.index !== activeIndex) return null;
    const elapsed = performance.now() - lastPlay.at;
    if (elapsed >= motionMs("drift")) return null;
    return { index: lastPlay.index, seq: lastPlay.seq, delayMs: -elapsed };
  });

  const startPlay = (index: number) => {
    const seq = (lastPlay?.seq ?? 0) + 1;
    lastPlay = { index, at: performance.now(), seq };
    setPlay({ index, seq, delayMs: 0 });
  };

  const scrub = useTabScrub({
    rowRef,
    slotRef,
    lensRef,
    count: columns,
    activeIndex,
    enabled: !open,
    onPick: (index) => {
      // Уходим с той вкладки, под которой пузырёк стоит сейчас: первый кадр
      // новой страницы нарисуется по этому индексу, и пузырёк не дёрнется.
      lastIndex = index;
      lastMove = null;
      setPending(index);
      startPlay(index);
      // Жест зовёт роутер мимо `NavLink`, поэтому оба правила ухода
      // спрашиваются здесь отдельно: «без связи в раздел не пускать» — у того
      // же `allowNavigation`, «несохранённое не бросать» — у общей защиты
      // форм, которая перехватывает только клики по ссылкам.
      const href = primary[index].href;
      if (!allowNavigation(href)) return;
      if (requestLeave(href)) {
        router.push(href);
        return;
      }
      // Вопрос задан, страница пока остаётся: пузырёк возвращается под
      // текущую вкладку. Уйдёт по ответу «Покинуть» сама форма.
      lastIndex = activeIndex;
      setPending(null);
      if (slotRef.current) slotRef.current.style.transform = "";
    },
  });

  /*
   * Подсвеченный пункт: под пальцем — тот, над которым палец; выбранный, но
   * ещё не приехавший — он; иначе текущий. Открытый ящик забирает подсветку
   * себе: пока он открыт, человек смотрит в него, а не в раздел, из которого
   * его открыл, и два синих пункта разом означали бы два места сразу.
   */
  const litIndex = open ? -1 : scrub.hover >= 0 ? scrub.hover : (pending ?? activeIndex);

  /*
   * Первый кадр после перехода — на прежней вкладке; на своё место пузырёк
   * едет уже переходом. Откуда и с какой задержкой, решает `enterState`, и
   * решает один раз: `performance.now()` нужен до отрисовки, а не в эффекте.
   */
  const [entry] = useState(() => enterState(activeIndex));
  const [enterFrom, setEnterFrom] = useState<number | null>(entry.from);
  const [resumeMs, setResumeMs] = useState<number | null>(entry.resumeMs);

  // Запоминаем то, что человек видел, уходя: не текущий раздел, а именно
  // подсвеченный пункт. Открытый ящик гасит пузырёк, и уход из него обязан
  // начинаться без пузырька, а не от вкладки под ним.
  useEffect(() => {
    lastIndex = open ? -1 : (pending ?? activeIndex);
  }, [activeIndex, open, pending]);

  useEffect(() => {
    if (enterFrom === null) return;
    // Просившим меньше движения пузырёк ставим на место до первого кадра:
    // переходу не с чего начинаться, и он не запускается.
    if (prefersReducedMotion()) {
      setEnterFrom(null);
      return;
    }
    // Два кадра, а не один, — как у ширины сайдбара в `CabinetChrome`: эффект
    // успевает выполниться до отрисовки, и смена сдвига в том же кадре была бы
    // для браузера одним состоянием, а не двумя.
    let inner = 0;
    const outer = requestAnimationFrame(() => {
      inner = requestAnimationFrame(() => setEnterFrom(null));
    });
    return () => {
      cancelAnimationFrame(outer);
      cancelAnimationFrame(inner);
    };
  }, [enterFrom]);

  // Отрицательная задержка нужна ровно в кадре, где переход стартует (сдвиг
  // сменился, `enterFrom` стал `null`). Кадром позже её снимаем: на идущий
  // переход это не влияет, а следующий переезд начинался бы с середины.
  // Отдельный эффект, а не третий кадр в эффекте выше: тот снимается, когда
  // `enterFrom` становится `null`, и третий кадр был бы отменён вместе с ним.
  useEffect(() => {
    if (enterFrom !== null || resumeMs === null) return;
    const id = requestAnimationFrame(() => setResumeMs(null));
    return () => cancelAnimationFrame(id);
  }, [enterFrom, resumeMs]);

  const bubbleIndex = enterFrom ?? pending ?? activeIndex;
  const bubbleShown = !open && bubbleIndex >= 0;

  return (
    <>
      <div
        ref={scrimRef}
        onClick={() => setOpen(false)}
        aria-hidden="true"
        className={`fixed inset-x-0 top-0 bottom-[var(--vv-bottom)] ${
          overToast ? "z-[var(--z-nav-over-scrim)]" : "z-30"
        } bg-neutral-text/40 transition-opacity duration-base ease-out md:hidden ${
          open ? "opacity-100" : "pointer-events-none opacity-0"
        }`}
      />

      {/* Прозрачна для нажатий вся обёртка, а нажатия принимают панель и
          ящик поимённо.

          Иначе низ экрана перестаёт отвечать. Закрытый ящик уезжает вниз
          трансформацией, но место в потоке за собой оставляет, поэтому этот
          блок ростом с ящик плюс панель стоит поверх страницы всегда, и с
          `z-40` забирает себе всё, что попало в нижнюю треть: круглую кнопку
          «Добавить товар» и «В начало» (они на `z-30` ровно там), а заодно и
          прокрутку — палец, начавший движение в этой полосе, до
          прокручиваемого `<main>` не доходил, и страница стояла на месте.
          Просвет между таблеткой и кругом «Ещё» тоже прозрачен: под ним
          содержимое, и оно обязано листаться.

          Ставить `pointer-events-none` на внутреннюю обёртку ящика мало:
          событие тогда просто достаётся её родителю, то есть этому же блоку.
          Прозрачным обязан быть он сам.

          Низ у блока не `0`, а `var(--vv-bottom)` — поправка из
          `useViewportBottom`. Сам по себе `fixed bottom: 0` на iPhone
          отмеряется от layout viewport, замеренного при ВИДИМЫХ панелях
          браузера, и после их сворачивания не пересчитывается: панель
          зависает на высоте спрятанной адресной строки. Поправка обычно
          равна нулю и оживает ровно в этом случае. Плавающей таблетке, в
          отличие от прежней полосы, заливка под собой на эти полторы
          десятых секунды не нужна: под ней и так фон страницы.

          Привязать блок к `100dvh`-корню кабинета вместо этого нельзя, хотя
          выглядит это первым же решением: `100dvh` ведёт себя как БОЛЬШОЙ
          viewport и обратно не сжимается, поэтому при видимых панелях
          браузера панель ушла бы ниже экрана, а сам корень оказался бы выше
          видимой области — документ становится прокручиваемым, и уезжает вся
          страница вместе с навигацией. Проверено на iPhone, так и было.

          Ту же поправку берут плавающие кнопки на товарах и роликах: низ
          обязан быть одним измерением, иначе они разъедутся с панелью ровно
          на высоту спрятанной строки браузера.

          Пока ящик на экране, слой поднимается над тостом (`--z-nav-over`,
          `useOverToast`): плашка на четыре секунды, приехавшая с прошлого
          экрана, накрывала правую нижнюю плитку ящика. Закрытым слой остаётся
          на `z-40`, под шторками — шторка обязана накрывать панель, а не
          наоборот. Исключение одно — шторка аккаунтов, выехавшая из ящика
          (`BottomSheet underNav`): она продолжение ящика, и панель, как и над
          ним, остаётся над ней. */}
      <div
        className={`pointer-events-none fixed inset-x-0 bottom-[var(--vv-bottom)] md:hidden ${
          overToast ? "z-[var(--z-nav-over)]" : "z-40"
        }`}
      >
        {/* Ящик стоит в потоке и уходит вниз трансформацией на всю свою
            высоту: закрытый, он целиком за нижним краем экрана, обрезать его
            нечем и незачем. Нижний отступ — место панели плюс просвет, чтобы
            плитки стояли над таблеткой, а не под её стеклом. */}
        <div
          ref={panelRef}
          role="dialog"
          aria-label="Ещё разделы"
          aria-hidden={!open}
          inert={!open}
          {...(grouped ? null : dragHandlers)}
          className={`pointer-events-auto relative z-0 select-none rounded-t-[28px] bg-white pb-[calc(var(--nav-bar-space)+0.5rem)] shadow-[0_-8px_30px_rgba(17,20,24,0.12)] transition-transform duration-slow ease-sheet will-change-transform data-[drag]:transition-none ${
            // Сгруппированный ящик листается, поэтому тянут его только за
            // шапку: `touch-none` на всём ящике забрал бы у списка прокрутку.
            // Высота — до верхней безопасной зоны с запасом, чтобы ящик не
            // упирался в часы и было видно, что под ним страница.
            grouped
              ? "flex max-h-[calc(var(--app-h)-env(safe-area-inset-top)-1.5rem)] flex-col"
              : "touch-none"
          } ${open ? "translate-y-0" : "translate-y-full"}`}
        >
          <div {...(grouped ? dragHandlers : null)} className={grouped ? "shrink-0 touch-none" : undefined}>
            <div className="mx-auto mt-2 mb-1 h-1 w-9 rounded-full bg-gray-300" />
            <h2 className="mx-4 mb-2.5 text-xs font-bold uppercase tracking-wider text-neutral-text-secondary">
              Ещё разделы
            </h2>
            {drawerTop ? (
              // Диалог из строки (поиск) заменяет ящик, а не ложится под него:
              // открытый ящик стоит выше тоста и любой шторки. Узнаём диалог
              // по `aria-haspopup`, как и сайдбар в `CabinetChrome`.
              <div
                className="mb-3 pl-[calc(0.75rem+env(safe-area-inset-left))] pr-[calc(0.75rem+env(safe-area-inset-right))]"
                onClick={(event) => {
                  if ((event.target as Element).closest('[aria-haspopup="dialog"]')) setOpen(false);
                }}
              >
                {drawerTop}
              </div>
            ) : null}
          </div>
          {grouped ? (
            <div
              ref={bodyRef}
              className="min-h-0 flex-1 overflow-y-auto overscroll-contain pl-[calc(0.75rem+env(safe-area-inset-left))] pr-[calc(0.75rem+env(safe-area-inset-right))]"
            >
              {splitGroups(more).map(({ group, tiles }, index) => (
                <section key={group ?? `loose-${index}`} className="mb-3">
                  {group ? (
                    <h3 className="mb-1.5 px-1 text-[11px] font-bold uppercase tracking-wider text-neutral-text-secondary">
                      {group}
                    </h3>
                  ) : null}
                  <div className="grid grid-cols-3 gap-1.5">
                    {tiles.map((tile) => (
                      <MoreTile
                        key={tile.key}
                        tile={tile}
                        compact
                        active={tile.href === current}
                        onNavigate={() => setOpen(false)}
                      />
                    ))}
                  </div>
                </section>
              ))}
              <div className="grid grid-cols-2 gap-2">
                {account({
                  open: accountOpen,
                  onOpen: () => {
                    setOpen(false);
                    setAccountOpen(true);
                  },
                  onClose: closeAccount,
                })}
              </div>
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-2 pl-[calc(0.75rem+env(safe-area-inset-left))] pr-[calc(0.75rem+env(safe-area-inset-right))]">
              {more.map((tile) => (
                <MoreTile
                  key={tile.key}
                  tile={tile}
                  active={tile.href === current}
                  onNavigate={() => setOpen(false)}
                />
              ))}
              {account({
                open: accountOpen,
                onOpen: () => {
                  setOpen(false);
                  setAccountOpen(true);
                },
                onClose: closeAccount,
              })}
            </div>
          )}
        </div>

        <nav
          aria-label="Разделы кабинета"
          /* Панель стоит на нижнем краю слоя абсолютно: ящик под ней в потоке,
             и ей нельзя зависеть от его высоты. Её собственный блок — таблетка
             плюс подъём над низом (`--nav-bar-lift`), ровно столько, сколько
             `<main>` оставляет под неё в `padding-bottom` через
             `--nav-bar-space`. Замер низа для липких полос и e2e — этот блок.

             Боковые отступы — из безопасной зоны: в альбомной ориентации
             вырез iPhone съедает край экрана, и крайний пункт панели уезжал бы
             под него. В портрете эти значения нули. */
          className="pointer-events-none absolute inset-x-0 bottom-0 z-10 flex items-end gap-2.5 px-[calc(0.75rem+env(safe-area-inset-left))] pr-[calc(0.75rem+env(safe-area-inset-right))] pb-[var(--nav-bar-lift)]"
        >
          {/* Таблетка. Жест удержания и ведения слушает `useTabScrub` на
              этом же узле. `touch-none`: сдвиг пальца по панели — наш жест, а
              не прокрутка; `select-none`: удержание не выделяет подписи. */}
          <div
            ref={rowRef}
            data-lift={scrub.lifted ? "" : undefined}
            {...scrub.handlers}
            className="tabbar-glass tabbar-row pointer-events-auto flex h-[var(--nav-bar-height)] min-w-0 flex-1 touch-none select-none rounded-full px-1.5"
          >
            {/* Ряд пунктов отдельным блоком, и это не лишняя обёртка.

                Пузырёк позиционируется абсолютно, то есть считается от padding
                box родителя, а пункты в потоке делят между собой content box.
                У таблетки есть боковые отступы, и пузырёк поехал бы
                относительно пунктов тем сильнее, чем правее вкладка.
                Внутренний ряд своих отступов не имеет, поэтому обе величины
                считаются от одной области. От него же меряет колонки
                `useTabScrub`. */}
            <div className="relative flex w-full">
              {/* Пузырёк под текущей вкладкой: он и есть переход между
                  вкладками. Цвет подписи меняется мгновенно у двух пунктов
                  сразу (старый гаснет, новый загорается), и связи между ними не
                  видно — а пузырёк эту связь и показывает: ушёл отсюда сюда.

                  Колонка (`slot`) шириной ровно в пункт стоит по
                  `--bubble-index`, сам пузырёк (`lens`) внутри неё: колонке
                  положение, пузырьку растяжение, и одно не спорит с другим.
                  Ширина считается от числа колонок, а не замеряется: пункты
                  равны по ширине (`flex-1`), и замер дал бы то же число,
                  только вторым способом.

                  `aria-hidden`: какая вкладка текущая, уже сказано
                  `aria-current` у самой ссылки, и второй голос об этом же
                  экранный диктор прочитал бы как второй элемент. */}
              <span
                ref={slotRef}
                aria-hidden="true"
                data-lift={scrub.lifted ? "" : undefined}
                className={`tabbar-bubble-slot pointer-events-none absolute bottom-1.5 left-0 top-1.5 ${
                  bubbleShown ? "opacity-100" : "opacity-0"
                }`}
                style={
                  {
                    width: `${100 / columns}%`,
                    "--bubble-index": Math.max(bubbleIndex, 0),
                    ...(resumeMs !== null ? { transitionDelay: `${resumeMs}ms` } : null),
                  } as React.CSSProperties
                }
              >
                <span ref={lensRef} className="tabbar-bubble absolute inset-0 rounded-full" />
              </span>

              {primary.map((item, index) => {
                const active = current === item.href;
                const scene = play !== null && play.index === index ? play : null;
                return (
                  <NavLink
                    key={item.href}
                    href={item.href}
                    aria-current={active ? "page" : undefined}
                    draggable={false}
                    /* После ведения клик сюда не доходит (`onClickCapture` у
                       ряда), и там всё это делает `onPick`. */
                    onClick={() => {
                      setOpen(false);
                      startPlay(index);
                      if (index !== bubbleIndex) {
                        // Пузырёк трогается сейчас, а не по приходу страницы;
                        // первый кадр новой панели подхватит его на пути.
                        lastIndex = index;
                        lastMove = { from: bubbleIndex, to: index, at: performance.now() };
                        setPending(index);
                      }
                    }}
                    /* `aria-current` не зависит от подсветки: раздел под
                       ящиком или под пальцем не перестал быть текущим, об
                       этом молчит только цвет. */
                    className={`${itemBase} ${
                      litIndex === index ? "text-primary" : "text-neutral-text-secondary"
                    }`}
                  >
                    {/* Обёртка, а не сам SVG: `Icon` не пробрасывает события,
                        а `animationend` с него всплывает сюда. Ключ — номер
                        запуска, чтобы повторный тап начинал кадры заново. */}
                    <span
                      key={scene ? scene.seq : "still"}
                      className={scene ? `tabbar-play tabbar-play-${item.icon}` : "block"}
                      style={scene ? { animationDelay: `${scene.delayMs}ms` } : undefined}
                      onAnimationEnd={() => setPlay((p) => (p?.index === index ? null : p))}
                    >
                      <Icon name={item.icon} className="text-2xl" />
                    </span>
                    {item.support && unread > 0 ? (
                      <span className="absolute left-1/2 top-1 ml-1.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-error-text px-1 text-[10px] font-bold leading-none text-white ring-2 ring-white">
                        {unread > 99 ? "99+" : unread}
                      </span>
                    ) : null}
                    {/* На 320px четырём подписям тесно: «Поддержка» и
                        «Компании» наезжали друг на друга. На самых узких
                        экранах кегль на пункт меньше и разрядка плотнее —
                        ровно столько, чтобы самая длинная подпись вошла в
                        свою четверть полосы. */}
                    <span className="whitespace-nowrap text-[10px] font-bold leading-none max-[359px]:text-[9px] max-[359px]:tracking-[-0.03em]">
                      {item.short ?? item.label}
                    </span>
                  </NavLink>
                );
              })}
            </div>
          </div>

          <button
            type="button"
            data-tour="nav-more"
            onClick={() => {
              setAccountOpen(false);
              setOpen((v) => !v);
            }}
            aria-expanded={open}
            className={`tabbar-glass pointer-events-auto flex size-[var(--nav-bar-height)] shrink-0 flex-col items-center justify-center gap-0.5 rounded-full transition-[color,scale,background-color] duration-fast ease-settle active:scale-95 ${
              open ? "bg-primary/12 text-primary" : "text-neutral-text-secondary"
            }`}
          >
            <span className="relative block size-6 text-2xl">
              {/* Бургер и крестик лежат друг на друге и меняются поворотом:
                  это одна кнопка в двух состояниях, а не две кнопки.

                  В списке перехода стоит `rotate`, а не `transform`, и это не
                  описка. В Tailwind v4 `rotate-90` объявляет самостоятельное
                  свойство `rotate: 90deg`, а не `transform: rotate(...)`, как
                  было в v3 у половины на Jinja. С `transform` в списке
                  анимировалась одна прозрачность, а поворот применялся
                  мгновенно — морф выглядел как подмена значка. */}
              <span
                className={`absolute inset-0 flex items-center justify-center transition-[opacity,rotate] duration-base ease-out ${
                  open ? "rotate-90 opacity-0" : "rotate-0 opacity-100"
                }`}
              >
                <Icon name="menu" />
              </span>
              <span
                className={`absolute inset-0 flex items-center justify-center transition-[opacity,rotate] duration-base ease-out ${
                  open ? "rotate-0 opacity-100" : "-rotate-90 opacity-0"
                }`}
              >
                <Icon name="close" />
              </span>
              {/* Поддержка спрятана в ящик, а это единственный раздел, который
                  сам просит внимания: точку поднимаем на «Ещё». */}
              {!open && (drawerWaiting || emailStatus === "missing") ? (
                <span
                  className={`absolute -right-1 -top-0.5 size-2 rounded-full ring-2 ring-white ${
                    drawerWaiting ? "bg-error-text" : "bg-amber-500"
                  }`}
                />
              ) : null}
            </span>
            <span className="text-[10px] font-bold leading-none">Ещё</span>
          </button>
        </nav>
      </div>
    </>
  );
}

/**
 * Группы ящика: соседние плитки с одной группой — одна секция. Соседние, а не
 * все с этим названием, — то же правило, что у сайдбара (`splitSections` в
 * `CabinetChrome`): порядок задаёт меню, и группа из разных его концов
 * переставила бы пункты молча.
 */
function splitGroups(tiles: Tile[]) {
  const groups: { group?: string; tiles: Tile[] }[] = [];
  for (const tile of tiles) {
    const last = groups[groups.length - 1];
    if (last && last.group === tile.group) last.tiles.push(tile);
    else groups.push({ group: tile.group, tiles: [tile] });
  }
  return groups;
}

function MoreTile({
  tile,
  active,
  compact = false,
  onNavigate,
}: {
  tile: Tile;
  active: boolean;
  /** Плитка в три колонки: значок над подписью по центру, подпись короткая. */
  compact?: boolean;
  onNavigate: () => void;
}) {
  // `scale` в списке перехода — по той же причине, что у пунктов панели:
  // в Tailwind v4 это самостоятельное свойство, а не `transform`.
  const shell =
    (compact
      ? "relative flex min-h-[4.25rem] flex-col items-center justify-center gap-1 rounded-xl border px-1.5 py-2 text-center "
      : "relative flex flex-col items-start gap-2 rounded-xl border p-3 text-left ") +
    "transition-[color,background-color,border-color,scale] duration-fast ease-settle active:scale-95 " +
    (active
      ? "border-primary/30 bg-primary/5 text-primary"
      : "border-gray-200 text-neutral-text");

  const inner = (
    <>
      <Icon
        name={tile.icon}
        className={`text-[22px] ${active ? "text-primary" : "text-neutral-text-secondary"}`}
      />
      <span
        className={
          compact
            ? "line-clamp-2 break-words text-[11px] font-bold leading-tight"
            : "text-[13px] font-bold leading-tight"
        }
      >
        {compact ? (tile.short ?? tile.label) : tile.label}
      </span>
      {tile.badge ? (
        <span
          className={`absolute flex ${compact ? "right-1.5 top-1.5" : "right-2.5 top-2.5"
          } h-5 min-w-5 items-center justify-center rounded-full bg-error-text px-1.5 text-[11px] font-bold text-white`}
        >
          {tile.badge > 99 ? "99+" : tile.badge}
        </span>
      ) : null}
      {tile.warn ? (
        <span
          className={`absolute size-2 rounded-full bg-amber-500 ${compact ? "right-2 top-2" : "right-3 top-3"}`}
        />
      ) : null}
    </>
  );

  return (
    <NavLink
      href={tile.href}
      aria-current={active ? "page" : undefined}
      onClick={onNavigate}
      data-tour={tile.tour}
      className={shell}
    >
      {inner}
    </NavLink>
  );
}
