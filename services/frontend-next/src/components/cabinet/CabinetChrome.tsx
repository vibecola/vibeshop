"use client";

import { useRouter } from "next/navigation";
import { Fragment, useEffect, useLayoutEffect, useRef, useState } from "react";

import { Icon, type IconName } from "@/components/icons";
import { TourHost } from "@/components/tour/TourHost";
import { useToast } from "@/components/ui/Toast";
import { WHATS_NEW_PATH } from "@/lib/changelog";
import { prefersReducedMotion } from "@/lib/motion";
import { writeOpenGroups } from "@/lib/nav-groups";
import type { EmailProblem, EmailStatus } from "@/lib/session";
import type { TourAudience } from "@/lib/tours";

import { DrawerAccountCard, SidebarAccountButton } from "./AccountSwitcher";
import { BottomNav } from "./BottomNav";
import { EmailProblemBanner } from "./EmailProblemBanner";
import { ProcurementBanner } from "./ProcurementBanner";
import { NavLink } from "./NavLink";
import { NeedNetwork } from "./NeedNetwork";
import { PrivacyConsentGate } from "./PrivacyConsentGate";
import { SessionGuard } from "./SessionGuard";
import {
  passRestoredNotice,
  releaseSection,
  takeRestoredNotice,
  useConnection,
} from "./useConnection";
import { useOverToast } from "./useOverToast";
import { useScrollMemory } from "./useScrollMemory";
import { PROCUREMENT_COUNT_PATH, useProcurementUnread } from "./useProcurementUnread";
import { useUnreadSupport } from "./useUnreadSupport";
import { useViewportBottom } from "./useViewportBottom";
import { writeSidebarCollapsed } from "@/lib/sidebar-pref";

/**
 * Каркас кабинета: сайдбар, мобильное меню, подвал с аккаунтом и выходом.
 *
 * Один компонент на оба кабинета — порт companies/dashboard.html и
 * experts/dashboard.html сразу. В Jinja это были два файла с одинаковой
 * вёрсткой и разными данными, и они успели разойтись: у эксперта на мобильном
 * шапке аватар, у компании логотип, у эксперта своя копия бейджа поддержки со
 * своим `window.refreshSupportBadge`. Различий, которые действительно нужны,
 * ровно три — имя, картинка и список пунктов, — и все три здесь пропсы.
 *
 * Тёмной темы нет: в Jinja-шаблонах классы `dark:` были, но включать её было
 * нечему — переключателя не существует, а `prefers-color-scheme` на этой
 * половине сайта не слушают. Мёртвые классы не переносим; появится тема —
 * появится в одном месте.
 *
 * Сворачивание сайдбара в иконки (`compact`) нужно ровно одной странице —
 * заказам, где экран уже поделен на две панели. В Jinja это делалось классом на
 * `body`, который ставил orders.js, и флагом в localStorage, чтобы соседняя
 * страница не разворачивала меню рывком. Здесь ширина — свойство страницы:
 * каждая рисует своё меню сама. Флаг `orders_sidebar_collapsed` поэтому не
 * ставится.
 *
 * Рывок при этом никуда не делся, только сменил сторону: страницы кабинета
 * живут в разных документах, и новый рисовал свою ширину сразу, без перехода.
 * Поэтому ширину прошлой страницы сервер узнаёт из `Referer` и передаёт сюда
 * (`enterCompact`, см. src/lib/cabinet-sidebar.ts): первый кадр — как на прошлом
 * экране, дальше переход до своей. Хранилище для этого не годится — его читают
 * уже после первого кадра.
 */

export type CabinetNavItem = {
  href: string;
  /**
   * Имя значка. Тип, а не строка: значки сайдбара рисуются инлайновым SVG из
   * карты контуров, и опечатка в имени должна падать на typecheck, а не
   * оставлять на экране пустое место. Шрифтовая лигатура падала молча.
   */
  icon: IconName;
  label: string;
  /**
   * Короткая подпись для нижней панели. В колонке шириной в пятую часть экрана
   * «Профиль компании» не помещается, а обрезать его многоточием — значит
   * подписать кнопку огрызком. Нет короткой — берётся `label`.
   */
  short?: string;
  /**
   * Группа пункта. Есть только у админки: её меню в сорок строк без разбивки
   * читается как свалка. У кабинетов групп нет, там семь пунктов. Группа — это
   * соседние пункты с одним названием; пункт без группы виден всегда.
   */
  group?: string;
  /** Бейдж непрочитанных обращений. Только у пункта поддержки. */
  support?: boolean;
  /** Бейдж комплектации: новые предложения у дизайнера, новые заявки у компании. */
  procurement?: boolean;
};

type Props = {
  /** Имя компании или специалиста в шапке сайдбара. */
  title: string;
  /**
   * Подпись под именем: роль и логин, «Компания · nec584_shop»
   * (`accountSubtitle` из lib/accounts.ts). Шапка — переключатель аккаунтов,
   * и логин там отличает две компании с похожими названиями.
   */
  subtitle: string;
  /** Картинка шапки: логотип компании (квадрат) или аватар (круг). */
  avatar: { src: string | null; shape: "square" | "circle"; placeholderIcon: IconName };
  nav: CabinetNavItem[];
  /**
   * Какие группы меню раскрыты на входе. Приходит с сервера из куки
   * (`lib/nav-groups.ts`), поэтому первый кадр уже правильный. Группа текущей
   * страницы раскрывается сверх этого сама: иначе подсвеченный пункт был бы
   * спрятан. Не задано — раскрыто всё.
   */
  openGroups?: string[];
  /**
   * Что стоит между шапкой сайдбара и меню. Сейчас это поиск админки: слот, а
   * не флаг, чтобы каркас не знал, кто его открыл.
   */
  sidebarTop?: React.ReactNode;
  /**
   * То же для ящика «Ещё» нижней панели: строка над плитками. Отдельный слот,
   * а не `sidebarTop` второй раз: сайдбар на телефоне остаётся смонтированным
   * (он только спрятан), и второй экземпляр того же поиска повесил бы второй
   * обработчик Ctrl+K — два переключения подряд не открывают ничего.
   */
  drawerTop?: React.ReactNode;
  /** Текущий путь — для подсветки активного пункта. */
  current: string;
  /**
   * Привязана ли почта. Бейдж рисуется только на "missing": "unknown"
   * означает, что api-server не ответил и про почту ничего не известно.
   */
  emailStatus: EmailStatus;
  /** Почта аккаунта отвечает отказом — плашка над страницей. */
  emailProblem?: EmailProblem | null;
  /**
   * Показывать ли «Аккаунт» в подвале сайдбара. У админа его нет: /account —
   * страница пользователя кабинета (почта, пароль, удаление), и админской
   * учётке она не адресована, а бейдж «Привяжите email» на ней и подавно.
   */
  accountLink?: boolean;
  /** Ручка счётчика непрочитанных обращений: у админки она своя. */
  supportCountPath?: string;
  /**
   * Сайдбар только из иконок — для страниц, которым нужна вся ширина экрана.
   * Подписи заменяются подсказкой при наведении: без неё иконка «inventory»
   * рядом с «chair» ничего не сообщает. На мобильном меню всегда полное — оно
   * и так выезжает поверх страницы.
   */
  compact?: boolean;
  /**
   * Кнопка «Свернуть меню» в подвале сайдбара: человек сам решает, нужна ли
   * ему вся ширина. Выбор помнит кука (`lib/sidebar-pref.ts`), с неё же
   * страница и открывается, чтобы меню не прыгало после гидрации.
   */
  collapsible?: boolean;
  /** С каким меню открыться, если `collapsible`: из куки на сервере. */
  initialCollapsed?: boolean;
  /**
   * Ширина, с которой страница открывается, — ширина предыдущей страницы
   * кабинета (её считает `sidebarEnterCompact` из `Referer`). Если она не
   * совпадает со своей, сайдбар доезжает до своей переходом сразу после первого
   * кадра: соседние страницы кабинета живут в разных документах, и по-другому
   * смена ширины видна как подмена.
   */
  enterCompact?: boolean;
  /**
   * Адреса, закреплённые в нижней панели на телефоне, слева направо. Задан —
   * на мобильном рисуется панель, а бургер и выезжающий сайдбар исчезают;
   * не задан — всё как было.
   *
   * Проп, а не константа внутри: набор пунктов у кабинетов разный, а у админки
   * их тридцать с лишним, и выбирать за неё четвёрку главных здесь было бы
   * решением, принятым не на том экране. Четвёрку админки выбирает
   * `AdminShell`, а её остальные пункты ящик раскладывает по группам.
   */
  bottomNav?: string[];
  /**
   * Телефон без панели и без шапки с бургером: режим редактора.
   *
   * Редактор статьи держит свою полосу блоков внизу, редактор работы — полосу
   * «В черновик / Опубликовать», и обе стояли бы вплотную над таблеткой
   * панели, ровно там, куда попадает палец при наборе. Шапка с бургером тоже
   * лишняя: у редактора своя, со стрелкой «назад». На широком экране сайдбар
   * остаётся: там он не мешает.
   */
  bareMobile?: boolean;
  /**
   * Чей это кабинет — id из гейта. Нужен окну сессии: вход в соседней вкладке
   * под тем же человеком возвращает эту вкладку к жизни, а под другим требует
   * перезагрузки. `null` — неизвестно: без api-server гейт отдаёт каркас с
   * заглушкой, у которой id 0.
   */
  userId: number | null;
  /**
   * Редакция политики конфиденциальности, которую человек ещё не принял.
   * Задана — кабинет закрыт окном согласия. У админки не задаётся никогда.
   */
  privacyConsentVersion?: string | null;
  /**
   * Чей это кабинет для подсказок об обновлениях и страницы «Что нового»
   * (`lib/tours.ts`): компания, эксперт, мастер или админ. Роль здесь известна
   * серверу, и каркас получает её пропом, а не угадывает по меню.
   */
  audience: TourAudience;
  children: React.ReactNode;
};

/**
 * Схлопывающаяся подпись пункта меню.
 *
 * Ширина сайдбара едет `--duration-slow`, а подписи раньше пропадали в первом
 * же кадре — рядом с плавно уезжающей границей это и читалось как рывок.
 * Схлопывать приходится `max-width`: у `width: auto` нет числового значения, с
 * которого браузер начал бы переход. Отступ слева тоже здесь, а не в `gap` у
 * строки, — иначе в свёрнутом виде между иконкой и пустотой оставалось бы 12px.
 *
 * Длительность обязана совпадать с той, что стоит у самого сайдбара, и число
 * здесь не выбирается заново: разойдясь, подписи заканчивают схлопываться
 * раньше, чем доезжает граница, — тот самый рывок, ради которого этот переход и
 * заведён. По шкале движения ширина сайдбара это `slow` («то, что едет через
 * экран»), и всё, что едет вместе с ней, идёт тем же сроком.
 *
 * Свойства перехода перечислены, а не `transition-all`, — и внутри сайдбара это
 * правило для всех. `visibility` наследуется, а `all` включает и её: закрытое
 * мобильное меню стоит `invisible`, и на открытии каждый потомок с `all`
 * проигрывал СВОЙ переход видимости из hidden, вложенный в переход родителя.
 * На iPhone такая цепочка застревала в hidden: меню выезжало со значками,
 * заголовками групп и подсветкой, но без подписей, имени и кружка аватара —
 * ровно тех, у кого `all` стоял на втором уровне вложенности.
 */
const RESTORED_NOTICE = "Связь восстановлена. Все разделы снова доступны";

const LABEL_BASE =
  "min-w-0 overflow-hidden whitespace-nowrap transition-[max-width,margin,opacity] duration-slow";
const LABEL_OPEN = "ml-3 max-w-[13rem] flex-1 opacity-100";
const LABEL_CLOSED = "ml-0 max-w-0 flex-none opacity-0";

/** То же для плашек справа: они прижаты `ml-auto`, отступ анимировать нечего. */
const PILL_BASE = "ml-auto overflow-hidden transition-[max-width,opacity] duration-slow";
const PILL_OPEN = "max-w-[10rem] opacity-100";
const PILL_CLOSED = "max-w-0 opacity-0";

/**
 * Прокрутка сайдбара, пережившая переход между страницами.
 *
 * Общего layout'а у кабинета нет: каждый экран рисует свой каркас, и переход
 * снимает сайдбар вместе со страницей, а новый монтируется с `scrollTop` в
 * нуле. У кабинетов это не было видно — семь пунктов влезают в экран. У админки
 * их сорок, и после каждого нажатия ниже «Каталога» меню улетало наверх, так что
 * до соседнего пункта приходилось листать заново.
 *
 * Модуль переход переживает, документ тот же, — как `lastIndex` у нижней
 * панели. Хранилище не годится по той же причине: его читают после первого
 * кадра, и меню успело бы мигнуть верхом. Полная перезагрузка сбрасывает
 * значение, и это правильно: новый документ открывается с начала.
 */
let sidebarScroll = 0;

/**
 * Меню по группам: соседние пункты с одним `group` — одна группа, пункты без
 * него идут отдельными кусками и рисуются без заголовка. Соседние, а не все с
 * этим названием: порядок меню задаёт массив, и группа, собранная из его
 * разных концов, переставила бы пункты молча.
 */
function splitSections(nav: CabinetNavItem[]) {
  const sections: { group?: string; items: CabinetNavItem[] }[] = [];
  for (const item of nav) {
    const last = sections[sections.length - 1];
    if (last && last.group === item.group) last.items.push(item);
    else sections.push({ group: item.group, items: [item] });
  }
  return sections;
}

export function CabinetChrome({
  title,
  subtitle,
  avatar,
  nav,
  openGroups,
  sidebarTop,
  drawerTop,
  current,
  emailStatus,
  emailProblem = null,
  accountLink = true,
  supportCountPath,
  compact: compactProp = false,
  collapsible = false,
  initialCollapsed = false,
  enterCompact,
  bottomNav,
  bareMobile = false,
  userId,
  privacyConsentVersion = null,
  audience,
  children,
}: Props) {
  const [mobileOpen, setMobileOpen] = useState(false);
  // Разделы, открытые этому аккаунту: подсказки и «Что нового» о них только тем, у кого пункт есть.
  const features = { procurement: nav.some((item) => item.procurement) };
  const whatsNew = { href: WHATS_NEW_PATH[audience], audience, features };
  // Свёрнуто рукой: поверх ширины, которую просит страница.
  const [collapsed, setCollapsed] = useState(initialCollapsed);
  const compact = compactProp || (collapsible && collapsed);
  // Выехавшее меню закрывается и Escape, как ящик «Ещё» и шторки.
  useEffect(() => {
    if (!mobileOpen) return;
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") setMobileOpen(false);
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [mobileOpen]);
  // Шапка с бургером есть только там, где нет ни панели, ни режима редактора.
  const mobileHeader = !bottomNav && !bareMobile;
  // Выехавшее меню стоит выше тоста, пока оно на экране: плашка на четыре
  // секунды ложилась поверх его же пунктов. Почему так, а не наоборот, —
  // `useOverToast`.
  const overToast = useOverToast(mobileOpen);
  const { unread } = useUnreadSupport(supportCountPath);
  // Счётчик спрашивается, только если пункт есть в меню: у мастера и админа
  // ручка ответила бы 403 на каждый экран. У компании ручка своя.
  const procurementNew = useProcurementUnread(
    nav.some((item) => item.procurement)
      ? PROCUREMENT_COUNT_PATH[audience === "company" ? "company" : "designer"]
      : null,
  );
  const badgeOf = (item: CabinetNavItem) =>
    item.support ? unread : item.procurement ? procurementNew : 0;

  // Без связи нажатый раздел не открывается, а показывает экран «нужна сеть».
  // Панель при этом подсвечивает нажатое: иначе нажатие выглядело бы
  // неработающим.
  const { unreachable, blockedHref } = useConnection();
  const activeHref = blockedHref ?? current;
  const blockedLabel =
    blockedHref === "/account"
      ? "Аккаунт"
      : (nav.find((item) => item.href === blockedHref)?.label ?? "Раздел");

  /*
   * Связь вернулась — об этом говорят словами.
   *
   * Без сообщения возвращение связи выглядело как самопроизвольная смена
   * экрана: запертый раздел просто исчезал, и понять, чинить связь дальше или
   * уже нет, было неоткуда. Тост отвечает на оба вопроса сразу — и что сеть
   * появилась, и что кабинет снова открыт целиком.
   *
   * Заодно исполняется то нажатие, ради которого человек и уткнулся в «нужна
   * сеть»: он выбрал раздел, не пустила его только сеть. Ждать на экране
   * ошибки, пока он нажмёт второй раз, незачем, а выбросить его вместо этого
   * обратно в заказы значило бы отменить его выбор молча. Отпускаем экран сами
   * (`reportReachable` этого намеренно не делает) и уходим туда, куда звали.
   *
   * Метка своя у каждого каркаса, а не в сторе: сообщение адресовано тому, кто
   * сейчас на экране. Исключение одно: переход, который делаем мы сами. Тосты
   * живут в провайдере страницы, и показанный перед `router.push` уехал бы
   * вместе с ней. Поэтому сообщение передаёт стор, а показывает каркас
   * раздела, в который пришли (`passRestoredNotice`).
   */
  const router = useRouter();
  const showToast = useToast();
  const wasUnreachable = useRef(false);
  useEffect(() => {
    if (unreachable) {
      wasUnreachable.current = true;
      return;
    }
    if (!wasUnreachable.current) return;
    wasUnreachable.current = false;
    if (!blockedHref) {
      showToast(RESTORED_NOTICE);
      return;
    }
    releaseSection();
    passRestoredNotice();
    router.push(blockedHref);
  }, [unreachable, blockedHref, router, showToast]);
  useEffect(() => {
    if (takeRestoredNotice()) showToast(RESTORED_NOTICE);
  }, [showToast]);

  // Пришли с ширины прошлой страницы — держим её ровно один кадр, потом
  // отпускаем на свою. Смена класса после отрисовки — это и есть переход;
  // поставить конечную ширину сразу значило бы нарисовать её без анимации.
  const from = enterCompact ?? compact;
  const [arrived, setArrived] = useState(from === compact);
  useEffect(() => {
    if (arrived) return;
    // Тем, кто просил меньше движения, ширину меняем до первого кадра: переходу
    // не с чего начинаться, и он не запускается.
    if (prefersReducedMotion()) {
      setArrived(true);
      return;
    }
    // Два кадра, а не один: эффект успевает выполниться до отрисовки, и смена
    // класса в том же кадре была бы для браузера одним состоянием, а не двумя.
    let inner = 0;
    const outer = requestAnimationFrame(() => {
      inner = requestAnimationFrame(() => setArrived(true));
    });
    return () => {
      cancelAnimationFrame(outer);
      cancelAnimationFrame(inner);
    };
  }, [arrived]);

  // Выехавшее мобильное меню разворачивается всегда: там оно занимает не
  // колонку рядом с содержимым, а весь экран поверх него.
  const iconsOnly = (arrived ? compact : from) && !mobileOpen;

  // Сгруппированное меню — это админское, тридцать с лишним строк. Воздух между
  // пунктами кабинета там превращается в лишний экран прокрутки, а разделять
  // пункты уже есть чему — заголовкам разделов.
  const grouped = nav.some((item) => item.group);
  const sections = splitSections(nav);

  // Раскрытые группы. Начальное значение пересчитывается на каждой странице:
  // каркас монтируется заново, а сервер приносит свежую куку. Группа текущей
  // страницы раскрыта всегда, но в куку попадает, только когда человек сам
  // тронет меню: заход по ссылке со страницы не должен перекраивать раскладку.
  const activeGroup = nav.find((item) => item.href === activeHref)?.group;
  const [open, setOpen] = useState<string[]>(() => {
    const base = openGroups ?? sections.flatMap((section) => section.group ?? []);
    return activeGroup && !base.includes(activeGroup) ? [...base, activeGroup] : base;
  });
  const toggleGroup = (group: string) => {
    const next = open.includes(group) ? open.filter((name) => name !== group) : [...open, group];
    setOpen(next);
    writeOpenGroups(next);
  };

  // Прокручивается `<main>`, а не окно, поэтому возврат к списку сам собой на
  // прежнее место не попадает: и браузер, и роутер восстанавливают окно. См.
  // useScrollMemory.
  const mainRef = useRef<HTMLElement>(null);
  useScrollMemory(mainRef);

  // Сайдбар — вторая область прокрутки, и её место помнится иначе, см.
  // `sidebarScroll`. Запись по прокрутке, а не по нажатию, как у `<main>`, здесь
  // безопасна: содержимое сайдбара переход не меняет, и браузеру нечего
  // обрезать. Эффект разметочный: присвоение до отрисовки, иначе первый кадр
  // новой страницы показал бы верх меню.
  const asideRef = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    const el = asideRef.current;
    if (!el) return;
    el.scrollTop = sidebarScroll;
    const remember = () => {
      sidebarScroll = el.scrollTop;
    };
    el.addEventListener("scroll", remember, { passive: true });
    return () => el.removeEventListener("scroll", remember);
  }, []);

  // Настоящий низ видимой области: ни `fixed bottom-0`, ни `100dvh` его на
  // iPhone не знают. Замер живёт здесь, потому что низом пользуются и панель,
  // и плавающие кнопки страниц, а мерить его дважды значит однажды разойтись.
  const viewportProbeRef = useViewportBottom();

  // Разбор меню на нижнюю панель и её ящик. Порядок панели задаёт `bottomNav`,
  // а не порядок `nav`: в сайдбаре пункты стоят по логике раздела, в панели —
  // по частоте нажатий, и это разные порядки.
  const pinned = bottomNav
    ? bottomNav
        .map((href) => nav.find((item) => item.href === href))
        .filter((item): item is CabinetNavItem => Boolean(item))
    : [];
  // В ящик уходит всё непришпиленное. То, что живёт в подвале сайдбара, —
  // переключатель аккаунтов с настройками и выходом, — едет туда отдельной
  // карточкой (`account` у `BottomNav`): на телефоне подвала нет, и без неё
  // «Выйти» стало бы недостижимо.
  //
  // Пришпиленный пункт из группы в ящике остаётся: группа «Компании и
  // специалисты» без «Компаний» читается как пропавший раздел, а не как
  // «он уже внизу». Пункты без группы (дашборд, заказы) не дублируются —
  // у них в ящике нет заголовка, под которым их стали бы искать.
  const drawer = bottomNav
    ? nav
        .filter((item) => item.group || !bottomNav.includes(item.href))
        .map((item) => ({
          key: item.href,
          icon: item.icon,
          label: item.label,
          short: item.short,
          href: item.href,
          group: item.group,
          badge: badgeOf(item) || undefined,
          warn: false,
          tour: item.procurement ? "nav-procurement" : undefined,
        }))
        // «Аккаунт» из подвала сайдбара — последней плиткой. Настройки есть и
        // в шторке за карточкой аккаунта, но карточка подписана «Сменить
        // аккаунт», и за ней раздел не искали: на телефоне он читался
        // пропавшим. У админа /account нет, и плитки нет.
        .concat(
          accountLink
            ? [
                {
                  key: "/account",
                  icon: "manage_accounts",
                  label: "Аккаунт",
                  short: undefined,
                  href: "/account",
                  group: undefined,
                  badge: undefined,
                  warn: emailStatus === "missing",
                  tour: undefined,
                },
              ]
            : [],
        )
    : [];

  // Один пункт меню. В группе и без неё он рисуется одинаково, поэтому
  // разметка одна, а не две копии по обе стороны от заголовка группы.
  const renderItem = (item: CabinetNavItem) => (
      <NavLink
        key={item.href}
        href={item.href}
        onClick={() => setMobileOpen(false)}
        // В свёрнутом виде подпись живёт в title: иконка без неё
        // опознаётся только по памяти.
        title={iconsOnly ? item.label : undefined}
        // Текущий раздел для диктора: цветом его видно, словами не было.
        aria-current={item.href === activeHref ? "page" : undefined}
        data-tour={item.procurement ? "nav-procurement" : undefined}
        className={`group relative flex items-center rounded-lg py-2.5 transition-[padding,background-color] duration-slow ${
          iconsOnly ? "px-4" : "px-3"
        } ${item.href === activeHref ? "bg-primary/10" : "hover:bg-gray-100"}`}
      >
        <Icon
          name={item.icon}
          className={`shrink-0 text-2xl transition-colors ${
            item.href === activeHref
              ? "text-primary"
              : "text-neutral-text-secondary group-hover:text-primary"
          }`}
        />
        <span className={`${LABEL_BASE} ${iconsOnly ? LABEL_CLOSED : LABEL_OPEN}`}>
          <p
            className={`truncate text-sm leading-normal ${
              item.href === activeHref
                ? "font-bold text-primary"
                : "font-medium text-neutral-text"
            }`}
          >
            {item.label}
          </p>
        </span>
        {badgeOf(item) > 0 ? (
          // Свёрнутому пункту число ставить некуда — остаётся точка
          // над иконкой. Она отвечает на то же самое: «там ждут».
          // Обе рисуются всегда и переходят друг в друга прозрачностью:
          // подмена по условию мигала бы посреди едущей ширины.
          <>
            <span
              className={`absolute right-1.5 top-1.5 size-2 rounded-full bg-primary ring-2 ring-white transition-opacity duration-slow ${
                iconsOnly ? "opacity-100" : "opacity-0"
              }`}
            />
            {item.procurement && audience === "company" ? (
              <span className="sr-only">Чатов с новыми сообщениями: {badgeOf(item)}</span>
            ) : null}
            <span
              aria-hidden={item.procurement && audience === "company" ? true : undefined}
              className={`${PILL_BASE} ${iconsOnly ? PILL_CLOSED : "max-w-[3rem] opacity-100"}`}
            >
              <span className={`flex h-[18px] min-w-[18px] items-center justify-center rounded-full px-1 text-[10px] font-bold text-white ${
                item.procurement && audience === "company" ? "bg-proc-accent" : "bg-primary"
              }`}>
                {badgeOf(item) > 99 ? "99+" : badgeOf(item)}
              </span>
            </span>
          </>
        ) : null}
      </NavLink>
    );

  return (
    /* `cabinet-root` — метка для globals.css: документ под кабинетом не
       прокручивается и не пружинит. Высота корня — `svh`, то есть МАЛЫЙ
       viewport: он не бывает больше видимой области, поэтому документу нечего
       прокручивать и панели браузера не сворачиваются от жеста внутри
       `<main>`. С `dvh` было наоборот: на iPhone он ведёт себя как БОЛЬШОЙ
       viewport, корень оказывался выше видимой области, документ становился
       прокручиваемым на высоту адресной строки — а прокрутка документа на iOS
       уносит с собой `fixed`-слой. Отсюда и жалоба: панель уезжала вниз вместе
       со страницей и возвращалась, когда жест заканчивался. */
    <div className="cabinet-root relative flex h-[var(--app-h)] w-full flex-row overflow-hidden pl-[env(safe-area-inset-left)] pr-[env(safe-area-inset-right)]">
      {/* Продление сессии и окно «войдите снова» — здесь, а не на странице:
          вопрос один на весь кабинет, и на каждом экране он звучал бы одинаково.
          Окно уходит порталом в `<body>`, так что месту в разметке оно
          безразлично; важно только, что владелец один. */}
      <SessionGuard userId={userId} />
      {/* Согласие с политикой — поверх всего кабинета и один раз на каркас:
          без него работать в кабинете нельзя (PrivacyConsentGate). */}
      {privacyConsentVersion ? <PrivacyConsentGate version={privacyConsentVersion} /> : null}

      {/* Меню выезжает сбоку, а не появляется.

          Раньше открытие было переключением `hidden` → `fixed`: `display`
          промежуточных кадров не имеет, поэтому панель возникала на месте
          целиком, и понять, откуда она взялась и куда уедет обратно, было
          неоткуда. Теперь она стоит в разметке всегда и в закрытом виде
          отведена за левый край (`-translate-x-full`).

          В списке перехода — `translate`, а не `transform`: в Tailwind v4
          `-translate-x-full` пишет в самостоятельное свойство. `width` там же,
          потому что тем же переходом едет сворачивание в иконки на десктопе.

          `invisible` в закрытом виде — не украшение: уехавшая за край панель
          остаётся в потоке фокуса, и Tab уводил бы каретку в невидимое меню, а
          диктор читал бы его разделы поверх страницы. Свойство переключается
          ступенькой в конце перехода, поэтому выезд оно не обрезает.

          На десктопе ничего этого нет: `md:`-варианты возвращают панель на
          место (`md:sticky`, `md:translate-x-0`, `md:visible`) и стоят в
          готовом CSS позже, поэтому спорить с базовыми классами не могут. */}
      <aside
        ref={asideRef}
        className={`fixed left-0 top-0 ${
          overToast ? "z-[var(--z-nav-over)]" : "z-50"
        } flex h-[var(--app-h)] ${
          iconsOnly ? "w-[4.5rem]" : "w-72"
        } shrink-0 flex-col overflow-y-auto border-r border-gray-200 bg-white transition-[width,translate,visibility] duration-slow ease-sheet md:sticky md:top-0 md:z-auto md:visible md:translate-x-0 md:flex ${
          mobileOpen ? "visible translate-x-0" : "invisible -translate-x-full"
        }`}
      >
        <div
          className={`relative flex min-h-[var(--app-h)] flex-col transition-[padding] duration-slow ${
            // Верхнее слагаемое повторяет свой же отступ: отдельный верхний
            // отступ с `env(safe-area-inset-top)` не добавился бы к `p-4`, а
            // заменил его, и шапка меню на десктопе потеряла бы отступ ради
            // нуля на телефоне. Записывать его тут классом нельзя и по второй
            // причине: Tailwind сканирует комментарии наравне с разметкой, и
            // незакрытая скобка в примере уезжает в CSS настоящим правилом.
            //
            // Класс из комментария с многоточием внутри скобок собирался в
            // пустой верхний отступ: webpack это проглатывал, а парсер
            // Turbopack останавливает на нём сборку стилей целиком.
            iconsOnly
              ? "p-2 pt-[calc(0.5rem+env(safe-area-inset-top))]"
              : "p-4 pt-[calc(1rem+env(safe-area-inset-top))]"
          }`}
        >
          <button
            type="button"
            data-tour="menu-close"
            onClick={() => setMobileOpen(false)}
            aria-label="Закрыть меню"
            className="absolute right-3 top-3 z-10 flex size-11 items-center justify-center rounded-lg text-neutral-text-secondary transition-colors hover:bg-gray-100 hover:text-neutral-text md:hidden"
          >
            <Icon name="arrow_back" className="text-[22px]" />
          </button>

          <div className="flex flex-col gap-4">
            {/* Шапка — переключатель аккаунтов (NEC-584): логотип, название,
                роль и логин, справа стрелка; под ней всплывает панель с
                другими аккаунтами устройства, настройками и выходом. Кнопка,
                а не заголовок: нажимаешь на то, кто ты, и выбираешь, кем
                быть. Разбор — notes/cabinet-shell.md. */}
            <div
              className={`transition-[margin] duration-slow ${iconsOnly ? "mb-3" : "mb-5"}`}
            >
              <SidebarAccountButton
                me={{ title, subtitle, avatar }}
                accountLink={accountLink}
                iconsOnly={iconsOnly}
                labelClass={`${LABEL_BASE} ${iconsOnly ? LABEL_CLOSED : LABEL_OPEN}`}
                whatsNew={whatsNew}
              />
            </div>

            {sidebarTop ? (
              // Диалог, открытый из слота, заменяет выехавшее меню, а не ложится
              // на него. Открытое меню на телефоне стоит выше тостов
              // (`useOverToast`), то есть выше любой шторки, и поиск открывался
              // бы под ним. Каркас не знает, что лежит в слоте, поэтому узнаёт
              // диалог по `aria-haspopup`, как и диктор.
              <div
                onClick={(event) => {
                  if ((event.target as Element).closest('[aria-haspopup="dialog"]')) {
                    setMobileOpen(false);
                  }
                }}
              >
                {sidebarTop}
              </div>
            ) : null}

            <nav className={`flex flex-col ${grouped ? "gap-0.5" : "gap-2"}`}>
              {sections.map((section, sectionIndex) => {
                const { group, items } = section;
                if (!group) {
                  return <Fragment key={`loose-${sectionIndex}`}>{items.map(renderItem)}</Fragment>;
                }

                // В свёрнутом в иконки сайдбаре заголовков нет, а значит, и
                // раскрыть группу нечем: там видны все пункты.
                const shown = iconsOnly || open.includes(group);
                // Постоянный id, а не `useId`: тот разошёлся между сервером и
                // браузером, и гидрация ругалась на каждый заголовок. Сайдбар
                // на странице один, так что номера группы хватает.
                const bodyId = `nav-group-${sectionIndex}`;
                // Свёрнутая группа говорит, что внутри ждут, и где человек
                // сейчас: иначе непрочитанное и текущая страница пропали бы
                // вместе с пунктами.
                const waiting = items.some((item) => item.support) ? unread : 0;
                const holdsActive = group === activeGroup;
                return (
                  <div key={group} className="flex flex-col">
                    {/* Заголовок не снимаем, а сжимаем по высоте: иначе
                        весь список под ним прыгал бы вверх, пока граница
                        сайдбара ещё едет. */}
                    <button
                      type="button"
                      onClick={() => toggleGroup(group)}
                      aria-expanded={shown}
                      aria-controls={bodyId}
                      tabIndex={iconsOnly ? -1 : undefined}
                      className={`flex w-full items-center gap-2 overflow-hidden whitespace-nowrap rounded-lg px-3 text-left text-sm font-bold transition-[max-height,padding,margin,opacity,background-color] duration-slow hover:bg-gray-50 ${
                        iconsOnly
                          ? "max-h-0 py-0 opacity-0"
                          : `max-h-12 py-2.5 opacity-100 ${sectionIndex === 0 ? "" : "mt-1"}`
                      } ${
                        holdsActive && !shown
                          ? "text-primary"
                          : "text-gray-500 hover:text-neutral-text"
                      }`}
                    >
                      <span className="min-w-0 flex-1 truncate">{group}</span>
                      {waiting > 0 && !shown ? (
                        <span className="flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-primary px-1 text-[10px] font-bold tracking-normal text-white">
                          {waiting > 99 ? "99+" : waiting}
                        </span>
                      ) : null}
                      <Icon
                        name="keyboard_arrow_down"
                        className={`shrink-0 text-xl transition-[rotate] duration-base ease-in-out ${
                          shown ? "rotate-180" : ""
                        }`}
                      />
                    </button>
                    {/* Раскрытие едет высотой, тем же приёмом, что строка в
                        `analytics/MobileObjectList`: сетка `0fr` → `1fr`, а не
                        `max-height` с угаданным потолком, `min-h-0` у ребёнка,
                        иначе `0fr` не схлопнется, и `inert` на закрытом, иначе
                        Tab уходил бы в невидимые пункты. */}
                    <div
                      id={bodyId}
                      className={`grid transition-[grid-template-rows] duration-base ease-in-out ${
                        shown ? "grid-rows-[1fr]" : "grid-rows-[0fr]"
                      }`}
                    >
                      <div className="min-h-0 overflow-hidden">
                        <div
                          inert={!shown}
                          className={`flex flex-col gap-0.5 transition-opacity duration-fast ease-out ${
                            shown ? "opacity-100" : "opacity-0"
                          }`}
                        >
                          {items.map(renderItem)}
                        </div>
                      </div>
                    </div>
                  </div>
                );
              })}
            </nav>
          </div>

          {collapsible ? (
            <button
              type="button"
              onClick={() => {
                const next = !collapsed;
                setCollapsed(next);
                writeSidebarCollapsed(next);
              }}
              aria-pressed={collapsed}
              title={iconsOnly ? "Развернуть меню" : undefined}
              className={`mt-auto hidden items-center rounded-lg py-2.5 text-neutral-text-secondary transition-[padding,background-color] duration-slow hover:bg-gray-100 hover:text-neutral-text md:flex ${
                iconsOnly ? "px-4" : "px-3"
              }`}
            >
              <Icon
                name={iconsOnly ? "chevron_right" : "chevron_left"}
                className="shrink-0 text-2xl"
              />
              <span className={`${LABEL_BASE} ${iconsOnly ? LABEL_CLOSED : LABEL_OPEN}`}>
                <p className="truncate text-sm font-medium leading-normal">Свернуть меню</p>
              </span>
            </button>
          ) : null}

          {/* Подвал: ссылка в настройки аккаунта с плашкой про почту. Выход
              отсюда ушёл в панель шапки, к аккаунту, из которого выходят. У
              админа подвала нет: /account ему не адресована, а выход у него
              там же, в панели. */}
          {accountLink ? (
            <div className="mt-auto flex flex-col gap-1 border-t border-gray-100 pt-4">
              <NavLink
                href="/account"
                title={iconsOnly ? "Аккаунт" : undefined}
                className={`group relative flex w-full items-center rounded-lg py-2.5 transition-[padding,background-color] duration-slow ${
                  iconsOnly ? "px-4" : "px-3"
                } ${activeHref === "/account" ? "bg-primary/10" : "hover:bg-gray-100"}`}
              >
                <Icon
                  name="manage_accounts"
                  className={`shrink-0 text-2xl transition-colors ${
                    activeHref === "/account"
                      ? "text-primary"
                      : "text-neutral-text-secondary group-hover:text-primary"
                  }`}
                />
                <span className={`${LABEL_BASE} ${iconsOnly ? LABEL_CLOSED : LABEL_OPEN}`}>
                  <p
                    className={`truncate text-sm leading-normal transition-colors ${
                      activeHref === "/account"
                        ? "font-bold text-primary"
                        : "font-medium text-neutral-text group-hover:text-primary"
                    }`}
                  >
                    Аккаунт
                  </p>
                </span>
                {/* Тот же бейдж, что #account-nav-no-email в шаблонах. Почта
                    известна ещё на сервере — рисуем сразу, без подмигивания
                    после гидрации. */}
                {emailStatus === "missing" ? (
                  <>
                    <span
                      className={`absolute right-1.5 top-1.5 size-2 rounded-full bg-amber-500 ring-2 ring-white transition-opacity duration-slow ${
                        iconsOnly ? "opacity-100" : "opacity-0"
                      }`}
                    />
                    <span className={`${PILL_BASE} ${iconsOnly ? PILL_CLOSED : PILL_OPEN}`}>
                      <span className="inline-flex items-center gap-1 whitespace-nowrap rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-700">
                        <Icon name="warning" className="text-[13px]" />
                        Привяжите email
                      </span>
                    </span>
                  </>
                ) : null}
              </NavLink>
            </div>
          ) : null}
        </div>
      </aside>

      {/* Затемнение тоже стоит всегда и гаснет прозрачностью: условный
          рендеринг снимал его в тот же кадр, когда панель только начинала
          уезжать, и последние полсекунды она ехала по светлой странице. */}
      <div
        className={`fixed inset-0 ${
          overToast ? "z-[var(--z-nav-over-scrim)]" : "z-40"
        } bg-black/50 transition-opacity duration-slow ease-out md:hidden ${
          mobileOpen ? "opacity-100" : "pointer-events-none opacity-0"
        }`}
        aria-hidden="true"
        onClick={() => setMobileOpen(false)}
      />

      {/* Колонка вокруг области прокрутки: она и держит верхнюю безопасную
          зону, а `<main>` начинается уже под строкой состояния.

          Отступ стоял на самом `<main>`, и это было неверно. Верхний отступ
          прокручиваемого блока лежит ВНУТРИ его области прокрутки: первый кадр
          выглядел правильно, но стоило тронуть страницу, и содержимое
          проезжало в эту полосу — то есть под часы и батарею установленного
          приложения. Липкие полосы уезжали туда же: `sticky top-0` меряется от
          края области прокрутки, а не от края содержимого.

          Зона снаружи скроллера этого не допускает вовсе: под строкой
          состояния нет области прокрутки, и рисовать там нечего. Заодно
          `getBoundingClientRect().top` у `<main>` стал честным верхом
          содержимого — на него опираются пороги липких полос в карточке товара
          и в детали заказа.

          Низ устроен иначе и намеренно: там отступ у самого `<main>`, потому
          что панель непрозрачна и висит поверх, а последняя строка списка
          обязана доезжать выше неё. */}
      <div
        className={`flex h-[var(--app-h)] min-w-0 flex-1 flex-col bg-background-light ${
          mobileHeader ? "" : "pt-[env(safe-area-inset-top)] md:pt-0"
        }`}
      >
        <main
          ref={mainRef}
          className={`flex min-h-0 flex-1 flex-col overflow-y-auto overflow-x-hidden bg-background-light ${
            // Панель висит поверх содержимого, значит последняя строка списка
            // должна доезжать выше неё — иначе до неё нельзя доскроллить.
            bottomNav ? "pb-[var(--nav-bar-space)] md:pb-0" : ""
          }`}
        >
          {/* Шапка нужна ради бургера, поэтому её нет там, где есть нижняя
              панель: бургера при ней не бывает, и в шапке не остаётся ни одного
              действия — только имя компании, которая в кабинете одна, и её
              логотип. Пятьдесят с лишним пикселей под то, что и так известно, а
              куда нажимать, говорит панель.

              Верхний отступ считается от `env(safe-area-inset-top)`: корневой
              layout объявляет `viewport-fit=cover`, и в установленном приложении
              (манифест — `display: standalone`) документ рисуется под строкой
              состояния, а не под ней начинается. Без шапки этот отступ уезжает на
              сам `<main>` выше. */}
          {mobileHeader ? (
            <div className="sticky top-0 z-20 flex items-center justify-between border-b border-gray-200 bg-white p-4 pt-[calc(1rem+env(safe-area-inset-top))] md:hidden">
              <div className="flex min-w-0 items-center gap-2">
                <button
                  type="button"
                  data-tour="menu-open"
                  onClick={() => setMobileOpen(true)}
                  aria-label="Открыть меню"
                  className="-m-1.5 flex size-11 shrink-0 items-center justify-center rounded-lg transition-colors hover:bg-gray-100"
                >
                  <Icon name="menu" className="text-2xl text-gray-700" />
                </button>
                <span className="truncate text-lg font-bold text-gray-900">{title}</span>
              </div>
              <div
                className={`flex size-8 shrink-0 items-center justify-center overflow-hidden border border-gray-100 bg-white ${
                  avatar.shape === "circle" ? "rounded-full" : "rounded-lg"
                }`}
              >
                {avatar.src ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src={avatar.src}
                    alt=""
                    className={`size-full object-cover ${
                      avatar.shape === "square" ? "object-contain p-0.5" : ""
                    }`}
                  />
                ) : (
                  <Icon name={avatar.placeholderIcon} className="text-[18px] text-gray-400" />
                )}
              </div>
            </div>
          ) : null}

          {blockedHref ? <NeedNetwork label={blockedLabel} /> : null}
          {/* Страница под экраном «нужна сеть» не размонтируется: вернувшись
              «К заказам», человек находит открытый заказ и прокрутку там же. */}
          {emailProblem && !blockedHref ? <EmailProblemBanner problem={emailProblem} /> : null}
          <div className={blockedHref ? "hidden" : "contents"}>{children}</div>
        </main>
      </div>

      {/* Щуп замера низа: пустой блок на том же `fixed bottom-0`, что и панель.
          Он не сдвигается никогда — иначе замер считал бы собственную поправку
          и гонялся бы за ней. Подробности в useViewportBottom. */}
      <div ref={viewportProbeRef} aria-hidden="true" className="pointer-events-none fixed inset-x-0 bottom-0 h-0" />

      {/* Кабинеты с комплектацией (компания и дизайнер): вне раздела — уведомления о событиях
          в правом нижнем углу, источник тот же, что у счётчика меню. Вне `<main>`: стопка
          `fixed` и не должна зависеть от того, что делает прокручиваемая колонка. */}
      {features.procurement && !blockedHref ? (
        <ProcurementBanner audience={audience === "company" ? "company" : "designer"} />
      ) : null}

      {bottomNav ? (
        <BottomNav
          primary={pinned}
          more={drawer}
          drawerTop={drawerTop}
          current={activeHref}
          unread={unread}
          moreWaiting={procurementNew > 0}
          emailStatus={emailStatus}
          account={(sheet) => (
            <DrawerAccountCard
              me={{ title, subtitle, avatar }}
              accountLink={accountLink}
              sheet={sheet}
              whatsNew={whatsNew}
            />
          )}
        />
      ) : null}

      {/* Подсказки об обновлениях: один владелец на весь кабинет, как окно
          сессии. Уходит порталом в `<body>` поверх всего. */}
      <TourHost audience={audience} userId={userId} current={current} features={features} />
    </div>
  );
}

