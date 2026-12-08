"use client";

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

import { Icon } from "@/components/icons";
import { useToast } from "@/components/ui/Toast";
import {
  ACTION_FILTER,
  countForTab,
  customerOrders,
  deliveryDueBadge,
  fetchActiveOrders,
  fetchOrder,
  fetchOrders,
  ORDERS_PAGE_SIZE,
  filterOrders,
  fmtDateTime,
  fmtMoney,
  fmtRelative,
  listFingerprint,
  orderNumber,
  phonePretty,
  pluralize,
  sortOrders,
  statusCls,
  statusLabel,
  TABS,
  tsToDate,
  WORK_FILTER,
  type OrderListItem,
  type OrdersStats,
} from "@/lib/orders";

import { useCabinetUser } from "@/components/cabinet/CabinetUserProvider";
import {
  isUnreachable,
  reportReachable,
  reportUnreachable,
  resetConnection,
  useConnection,
} from "@/components/cabinet/useConnection";
import {
  API_TIMEOUT_MS,
  isFreshMark,
  OFFLINE_PAGES,
  SAVE_SHELL_MESSAGE,
  timeoutSignal,
} from "@/lib/offline-pages";
import {
  claimOwner,
  deleteDetails,
  readDetailMeta,
  readList,
  readUnreachableMark,
  requestPersistentStorage,
  saveDetail,
  saveList,
  type OfflineOwner,
} from "@/lib/orders-offline";
import {
  ACTIVE_KEEP,
  activeListDue,
  DETAIL_SYNC_PARALLEL,
  detailKey,
  isActiveOrder,
  isUnreachableError,
  LIST_STAMP_EVERY_MS,
  mergeActive,
  nextPollDelay,
  planDetailSync,
  planEviction,
  searchLocal,
} from "@/lib/orders-offline-plan";

import { CustomerScanSheet, type ScanVerdict } from "./CustomerScanSheet";
import { OfflineLine } from "./OfflineLine";
import { OrderDetail } from "./OrderDetail";

import "@/app/orders.css";
import { tablistKeyDown } from "@/components/cabinet/tablist";

/**
 * Раздел «Заказы» — порт static/js/orders.js.
 *
 * Две панели: список слева, выбранный заказ справа. Ниже 1024px панель одна,
 * и выбор заказа прячет список — за это отвечают классы `.orders-page` и
 * `has-selection` в orders.css.
 *
 * Список тянется целиком (сто последних заказов) и фильтруется вкладками на
 * месте, без запроса: у компании их десятки, а не тысячи, и поход на сервер за
 * тем, что уже лежит в памяти, только добавил бы задержку к переключению
 * вкладки. Поиск — наоборот, серверный: он ищет и по тем заказам, которых в
 * этой сотне нет.
 *
 * Раз в две секунды список перечитывается фоном. Перерисовка происходит только
 * когда изменился отпечаток (`listFingerprint`) — иначе таймер дёргал бы
 * разметку под курсором дважды в секунду ни за чем.
 *
 * Чего в этом порте намеренно нет — вызовов `reloadAllCounts()`. В оригинале их
 * восемь, и такой функции там не существует: каждый из них бросал
 * ReferenceError внутри try-блока, из-за чего успешное действие («заказ
 * принят», «позиция удалена») договаривало сообщением об ошибке. Счётчики
 * приезжают в `stats` вместе со списком, отдельно их обновлять нечем и незачем.
 */

const SEARCH_DEBOUNCE_MS = 220;
const FLASH_MS = 1000;

/**
 * Какой заказ открыт — написано в адресе, `?order=<id>`.
 *
 * Раньше этот параметр был только диплинком из письма о новом заказе и
 * вычищался при чтении, чтобы F5 не выдёргивал менеджера на старый заказ.
 * Теперь его пишет и сама страница, и вопрос «выдёргивает» снимается по
 * построению: заказ открыт не «когда-то», а прямо сейчас, и перезагрузка
 * обязана вернуть то же, что было на экране. Заодно у письма перестал быть
 * особый адрес — оно присылает ровно то, что страница показывает в строке
 * браузера, и этой ссылкой можно поделиться.
 *
 * Мусор в параметре — это отсутствие выбора, а не ошибка: `?order=abc` откроет
 * список. Ругаться там не на что, человек этот адрес не набирал.
 */
function orderIdFromUrl(): number | null {
  const raw = new URLSearchParams(window.location.search).get("order");
  if (raw === null) return null;
  const id = Number.parseInt(raw, 10);
  return Number.isInteger(id) && id > 0 ? id : null;
}

/** Тот же адрес с другим заказом (или без него). */
function urlWithOrder(id: number | null): string {
  const url = new URL(window.location.href);
  if (id === null) url.searchParams.delete("order");
  else url.searchParams.set("order", String(id));
  return url.pathname + url.search + url.hash;
}

const isTwoPane = () => window.matchMedia("(min-width: 1024px)").matches;

/**
 * Попросить воркер снять копию документа этой страницы. Сам он снимает её
 * только на переходе, а в «Заказы» приходят клиентским переходом с
 * `/products`: навигации на `/orders` воркер не видит, и копии не было бы у
 * того, кто начинает день с товаров. Адрес берётся из списка страниц без
 * сети, а воркер проверяет его ещё раз.
 */
function requestShellCopy(): void {
  const path = OFFLINE_PAGES.find((page) => page === window.location.pathname);
  if (!path || !("serviceWorker" in navigator)) return;
  try {
    void navigator.serviceWorker.ready
      .then((reg) => reg.active?.postMessage({ type: SAVE_SHELL_MESSAGE, path }))
      .catch(() => undefined);
  } catch {
    /* воркер недоступен (приватный режим, запрет): копии просто не будет */
  }
}

export function OrdersClient() {
  const showToast = useToast();

  const [list, setList] = useState<OrderListItem[]>([]);
  /**
   * Заказы старше первой сотни, догруженные по кнопке «Показать ещё».
   * Отдельно от `list`: тот перечитывается фоном раз в две секунды и всегда
   * означает «последние сто», а догруженные страницы фоновый опрос не
   * трогает. Вкладка «Все» до этого молча показывала сотню и называла её
   * всеми.
   */
  const [older, setOlder] = useState<OrderListItem[]>([]);
  const [total, setTotal] = useState(0);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const [stats, setStats] = useState<OrdersStats | null>(null);
  const [listLoaded, setListLoaded] = useState(false);
  const [filter, setFilter] = useState<string>(ACTION_FILTER);
  const [searchText, setSearchText] = useState("");
  const [query, setQuery] = useState("");
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [flashId, setFlashId] = useState<number | null>(null);
  // Покупатель показал QR — список сужен до его заказов. Код, а не список id:
  // фоновое обновление приносит свежие строки, и фильтр обязан ловить их же.
  const [customerCode, setCustomerCode] = useState<string | null>(null);
  const [scannerOpen, setScannerOpen] = useState(false);

  // Без связи с сервером (NEC-457): на экране копия с телефона, и плашка
  // говорит, на какое время.
  const { unreachable } = useConnection();
  const { user, company } = useCabinetUser();
  const [syncedAt, setSyncedAt] = useState<number | null>(null);
  const failures = useRef(0);
  const savedAt = useRef(0);
  const savedFingerprint = useRef("");
  const syncing = useRef(false);
  // Последний записанный полный список и незавершённые сверх него: копию
  // списка пишут двое (опрос и докачка), и каждый обязан взять свежее от обоих.
  const remembered = useRef<{ items: OrderListItem[]; stats: OrdersStats | null } | null>(null);
  const activeList = useRef<OrderListItem[]>([]);
  const activeFetched = useRef<{ fingerprint: string; at: number } | null>(null);
  const shellRequested = useRef(false);
  const bootstrap = useRef<Promise<void> | null>(null);
  // Гейт без api-server отдаёт заглушку с id 0: чья это копия, неизвестно, и
  // писать в неё в таком состоянии нельзя.
  const ownerRef = useRef<OfflineOwner | null>(null);
  ownerRef.current = user.id ? { userId: user.id, companyId: company?.id ?? null } : null;

  // Значения, которые нужны фоновому таймеру и обработчикам, но не должны
  // пересобирать их на каждый рендер.
  const seq = useRef(0);
  // Страница на экране. Запрос, повисший до таймаута, может ответить уже после
  // ухода, и без этой метки вернул бы кабинету «сервер недоступен».
  const mounted = useRef(true);
  const listRef = useRef<OrderListItem[]>([]);
  const queryRef = useRef("");
  const filterRef = useRef(filter);
  const selectedRef = useRef<number | null>(null);
  const initialLoad = useRef(true);
  const pendingOrderId = useRef<number | null>(null);
  const detailInHistory = useRef(false);
  const listScrollTop = useRef(0);

  // Полоса вкладок прилипла к верху — значит заголовок с поиском уехал, и
  // полосе пора отрастить кнопку поиска.
  const [stuck, setStuck] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);
  const detailPaneRef = useRef<HTMLElement>(null);
  const sentinelRef = useRef<HTMLDivElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);

  queryRef.current = query;
  filterRef.current = filter;
  selectedRef.current = selectedId;

  /*
   * Открыть заказ. Адрес меняется всегда, история — только на узком экране.
   *
   * Запись в истории нужна там, где заказ занимает экран целиком: это переход,
   * и системное «назад» обязано вести к списку. Без неё свайп от левого края в
   * Safari, жест и кнопка в Android уносили со страницы целиком — выбор жил
   * только в состоянии React. В установленном приложении кнопок браузера нет
   * вовсе, то есть этот жест там единственный. Кнопка возврата в шапке остаётся
   * видимым дублем: до верхнего левого угла одной рукой не дотянуться, до
   * жеста — всегда.
   *
   * Запись ровно одна на всю панель детали, а не по одной на заказ: переходы
   * «другие заказы клиента» внутри неё историю не наращивают, и «назад» из
   * любого места возвращает к списку, а не отматывает цепочку просмотренных.
   *
   * На широком экране записи нет, а адрес обновляется: обе панели на виду,
   * выбор строки переходом не является, и «назад», отматывающее два десятка
   * просмотренных заказов вместо ухода со страницы, было бы ловушкой. Адрес при
   * этом честный: им можно поделиться, его можно перезагрузить.
   */
  const selectOrder = useCallback((id: number) => {
    const first = selectedRef.current === null && !isTwoPane();
    if (first) {
      // Прокрутку списка сохраняем до того, как он потеряет блок раскладки:
      // ниже md панель гасится `display: none`, а вместе с блоком раскладки
      // браузер обнуляет и `scrollTop`.
      listScrollTop.current = scrollRef.current?.scrollTop ?? 0;
      detailInHistory.current = true;
      window.history.pushState(null, "", urlWithOrder(id));
    } else {
      window.history.replaceState(null, "", urlWithOrder(id));
    }
    setSelectedId(id);
  }, []);

  /** Возврат к списку: своей записью в истории, если она есть. */
  const closeDetail = useCallback(() => {
    // Своя запись снимается только шагом назад: выбор обнулит `popstate`, он же
    // и есть путь возврата у системного жеста. Сняв выбор здесь вдобавок, мы
    // оставили бы в истории шаг, который потом ничего не делает.
    if (detailInHistory.current) {
      window.history.back();
      return;
    }
    // Записи нет: заказ открыт по ссылке из письма или показан второй панелью.
    // Возвращаться в истории некуда, но адрес обязан перестать обещать заказ.
    window.history.replaceState(null, "", urlWithOrder(null));
    setSelectedId(null);
  }, []);

  /*
   * Шаг по истории: что открыто, решает адрес, а не память страницы. Так же
   * отрабатывает и «вперёд» — заказ из адреса откроется заново.
   */
  useEffect(() => {
    const onPop = () => {
      detailInHistory.current = false;
      setSelectedId(orderIdFromUrl());
    };
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  /*
   * Тап по «Заказы» в нижней панели, когда открыт заказ, — это тоже возврат к
   * списку, и второе, что на телефоне пробуют после системного жеста. Сам по
   * себе он не делает ничего: маршрут тот же, `OrdersClient` не пересоздаётся,
   * — то есть активная кнопка панели на нажатие не отвечает, и читается это как
   * подвисшая страница. Хуже того, ссылка ведёт на `/orders` без `?order=`:
   * пройди этот переход, и адрес разошёлся бы с открытым заказом.
   *
   * Слушатель на документе, а не проп у панели: `BottomNav` и сайдбар общие для
   * обоих кабинетов и админки, и знание про выбранный заказ там ни к чему.
   * Перехват на фазе погружения — до того, как роутер положит в историю шаг,
   * который потом ничего не меняет.
   */
  useEffect(() => {
    if (selectedId === null) return;
    const onClick = (event: MouseEvent) => {
      // Модификаторы — это «открыть рядом», а не «вернуться к списку».
      const modified =
        event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0;
      if (event.defaultPrevented || modified) return;
      const link = (event.target as HTMLElement | null)?.closest?.("a");
      if (!link || link.getAttribute("href") !== "/orders") return;
      // Переход отменяется на обеих ширинах: адрес без `?order=` разошёлся бы с
      // открытым заказом — маршрут тот же, страница не пересоздаётся. А закрывать
      // заказ есть смысл там, где он занял экран целиком: на широкой это нажатие
      // на раздел, в котором и так находишься.
      event.preventDefault();
      if (!isTwoPane()) closeDetail();
    };
    document.addEventListener("click", onClick, true);
    return () => document.removeEventListener("click", onClick, true);
  }, [selectedId, closeDetail]);

  /*
   * Прокрутка списка возвращается там же, где была потеряна, — до кадра.
   * `useLayoutEffect`, а не `useEffect`: панель получает блок раскладки в том
   * же коммите, и присвоение после отрисовки человек увидел бы прыжком.
   */
  useLayoutEffect(() => {
    if (selectedId !== null || !listScrollTop.current) return;
    const root = scrollRef.current;
    if (!root || !root.offsetParent) return;
    root.scrollTop = listScrollTop.current;
    listScrollTop.current = 0;
  }, [selectedId]);

  /*
   * Новый заказ открывается сверху. Панель детали — свой прокручиваемый блок и
   * между заказами не пересоздаётся (пересоздаётся только её содержимое, по
   * `key`), поэтому переход по «другим заказам клиента» с прокрученной страницы
   * открывал следующий заказ где-то в его середине.
   */
  useEffect(() => {
    if (selectedId !== null) detailPaneRef.current?.scrollTo({ top: 0 });
  }, [selectedId]);

  /*
   * Что показать первым: заказ из письма (`pendingOrderId`) переключает на
   * «Все» и не трогает выбор, пустая «Действия» на старте тоже уезжает на
   * «Все», а на широком экране без выбора открывается первый видимый заказ.
   * Общая для первой удачной загрузки и для копии, когда та выводит список на
   * экран впервые: раздельно эти два места разошлись бы на первой же правке.
   */
  const applyInitialTab = useCallback((items: OrderListItem[]) => {
    // Заказ из письма может не попадать в стартовую вкладку «Действия» —
    // например его уже приняли в работу. Переключаемся на «Все», иначе
    // строка не подсветится и менеджер решит, что заказ потерялся. Заказа
    // может не быть и в списке вовсе (грузим сто последних) — деталь всё
    // равно откроется, она тянется отдельным запросом по id.
    if (pendingOrderId.current) {
      pendingOrderId.current = null;
      initialLoad.current = false;
      setFilter("all");
      return;
    }

    let currentFilter = filterRef.current;
    if (initialLoad.current) {
      initialLoad.current = false;
      // Пустая очередь действий на старте — не повод показывать пустой
      // экран: работа есть, просто она в другой вкладке.
      if (currentFilter === ACTION_FILTER && filterOrders(items, ACTION_FILTER).length === 0) {
        currentFilter = "all";
        setFilter("all");
      }
    }

    if (selectedRef.current === null && isTwoPane()) {
      const visible = sortOrders(filterOrders(items, currentFilter));
      if (visible.length) setSelectedId(visible[0].id);
    }
  }, []);

  /*
   * Копия с телефона. `force` нужен поиску без связи: сузить можно только
   * полный список, а на экране мог остаться ответ серверного поиска.
   */
  const showSnapshot = useCallback(
    async (force: boolean) => {
      const snapshot = await readList();
      if (!snapshot) return false;
      setSyncedAt(snapshot.syncedAt);
      if (listRef.current.length && !force) return true;
      listRef.current = snapshot.items;
      setList(snapshot.items);
      setStats(snapshot.stats);
      setListLoaded(true);
      // Первый показ копии на экране решает стартовую вкладку и выбор так же,
      // как первая удачная загрузка с сервера; повторный показ (список уже
      // стоял на экране) этот выбор трогать не должен.
      if (initialLoad.current || pendingOrderId.current) applyInitialTab(snapshot.items);
      return true;
    },
    [applyInitialTab],
  );

  /** Копия списка: сотня последних и незавершённые сверх неё. */
  const writeList = useCallback(async () => {
    const latest = remembered.current;
    if (!latest) return;
    await saveList({
      items: mergeActive(latest.items, activeList.current),
      stats: latest.stats,
      fingerprint: savedFingerprint.current,
      syncedAt: savedAt.current,
    });
  }, []);

  /*
   * Незавершённые заказы (до `ACTIVE_KEEP`) приезжают своим запросом: в сотне
   * последних по времени правки старого активного заказа может не быть.
   * Карточки докачиваются все, в несколько потоков, а лишние стираются. Что
   * именно, решает `planDetailSync`/`planEviction`; здесь только походы.
   */
  const syncDetails = useCallback(async (items: OrderListItem[]) => {
    if (syncing.current || document.hidden) return;
    syncing.current = true;
    try {
      const now = Date.now();
      const fingerprint = listFingerprint(items);
      let active = activeList.current;
      if (activeListDue(activeFetched.current, fingerprint, now)) {
        const timeout = timeoutSignal(API_TIMEOUT_MS);
        try {
          active = (await fetchActiveOrders(ACTIVE_KEEP, timeout.signal)).items ?? [];
          activeFetched.current = { fingerprint, at: now };
        } catch (err) {
          // Фоновая докачка кабинет в офлайн не переводит: одна зависшая
          // карточка ещё не «сервер недоступен». Это решает опрос списка.
          if (isUnreachableError(err)) return;
          // Сервер ответил отказом: активные хотя бы из сотни последних.
          active = items.filter((order) => isActiveOrder(order.status));
        } finally {
          timeout.clear();
        }
        activeList.current = active;
        if (!mounted.current) return;
        await writeList();
      }

      const stored = new Map((await readDetailMeta()).map((meta) => [meta.id, meta]));
      const queue = planDetailSync(active, stored, Date.now());
      let stop = false;
      const worker = async () => {
        for (let id = queue.shift(); id !== undefined && !stop; id = queue.shift()) {
          if (document.hidden || isUnreachable() || !mounted.current) {
            stop = true;
            break;
          }
          const timeout = timeoutSignal(API_TIMEOUT_MS);
          try {
            const detail = await fetchOrder(id, timeout.signal);
            await saveDetail(detail, detailKey(detail), false);
          } catch (err) {
            if (isUnreachableError(err)) stop = true;
            // 404 и 403: заказ ушёл между списком и карточкой, копировать нечего.
          } finally {
            timeout.clear();
          }
        }
      };
      await Promise.all(Array.from({ length: DETAIL_SYNC_PARALLEL }, worker));
      if (!mounted.current) return;
      const keep = new Set(active.slice(0, ACTIVE_KEEP).map((order) => order.id));
      await deleteDetails(planEviction(await readDetailMeta(), keep));
    } finally {
      syncing.current = false;
    }
  }, [writeList]);

  /*
   * Запомнить полный список. Опрос идёт раз в две секунды, поэтому пишем,
   * только когда список изменился, а время копии обновляем не чаще раза в
   * 30 секунд: на плашке минуты, а не секунды.
   */
  const remember = useCallback(
    async (items: OrderListItem[], nextStats: OrdersStats | null) => {
      if (!ownerRef.current) return;
      const now = Date.now();
      const fingerprint = listFingerprint(items);
      if (fingerprint === savedFingerprint.current && now - savedAt.current < LIST_STAMP_EVERY_MS) return;
      const first = savedAt.current === 0;
      savedFingerprint.current = fingerprint;
      savedAt.current = now;
      remembered.current = { items, stats: nextStats };
      await writeList();
      setSyncedAt(now);
      if (first) {
        requestPersistentStorage();
        // Сканер без сети откроется, только если его чанк уже в кэше.
        void import("jsqr").catch(() => undefined);
      }
      void syncDetails(items);
    },
    [writeList, syncDetails],
  );

  const load = useCallback(
    async (silent: boolean) => {
      await bootstrap.current;
      const my = ++seq.current;
      const q = queryRef.current;
      // Без связи экран сервер сам не спрашивает: связь проверяет фоновый
      // опрос, а поиск идёт по копии на телефоне.
      if (!silent && isUnreachable()) {
        await showSnapshot(Boolean(q));
        return;
      }
      const timeout = timeoutSignal(API_TIMEOUT_MS);
      try {
        const data = await fetchOrders(q, timeout.signal);
        if (my !== seq.current || !mounted.current) return;
        failures.current = 0;
        reportReachable();

        const items = data.items ?? [];
        setStats(data.stats ?? null);
        if (!q) setTotal(data.total ?? items.length);
        if (!silent || listFingerprint(items) !== listFingerprint(listRef.current)) {
          listRef.current = items;
          setList(items);
        }
        setListLoaded(true);
        // Копию пишет только полный список: ответ поиска сотню последних не заменяет.
        if (!q) {
          void remember(items, data.stats ?? null);
          // Копию документа просим один раз за показ страницы, после первого
          // полного списка: страница точно нарисовалась у живого сервера.
          if (!shellRequested.current) {
            shellRequested.current = true;
            requestShellCopy();
          }
        }
        if (silent) return;

        applyInitialTab(items);
      } catch (err) {
        if (my !== seq.current || !mounted.current) return;
        if (!isUnreachableError(err)) {
          if (!silent) showToast("Не удалось загрузить список заказов", "error");
          return;
        }
        failures.current += 1;
        reportUnreachable();
        // Есть копия: об отсутствии связи уже говорит плашка, тост лишний.
        const shown = await showSnapshot(Boolean(q));
        if (!shown && !silent) showToast("Не удалось загрузить список заказов", "error");
      } finally {
        timeout.clear();
      }
    },
    [showToast, showSnapshot, remember, applyInitialTab],
  );

  /*
   * Уход со страницы снимает «сервер недоступен»: сообщает о связи только она,
   * и после ухода жестом «назад» или по ссылке внутри страницы другие разделы
   * остались бы закрыты до перезагрузки. Метка `mounted` ставится здесь же, а
   * не только начальным значением: в StrictMode эффекты размонтируются и
   * монтируются заново, и метка застряла бы в «ушли».
   *
   * Снимает именно `resetConnection`, а не `reportReachable`: это «мы
   * перестали следить», а не «сервер ответил». Второе каркас объявляет словами
   * и открывает запертый раздел, и уход со страницы такого сообщения не
   * заслуживает.
   */
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      resetConnection();
    };
  }, []);

  /*
   * Первым делом: чья копия лежит на телефоне и молчал ли сервер только что.
   * Эффект объявлен раньше загрузки, и `load` его дожидается: иначе первый
   * ответ записался бы в копию чужого аккаунта раньше, чем её сотрут.
   */
  useEffect(() => {
    bootstrap.current = (async () => {
      // Без ownerRef (гейт не достучался до api-server) читать копию всё равно
      // безопасно: redirectAfterAuth в auth-client.ts стирает её при каждом входе.
      if (ownerRef.current) await claimOwner(ownerRef.current);
      if (isFreshMark(await readUnreachableMark(), Date.now())) {
        if (!mounted.current) return;
        failures.current = Math.max(failures.current, 1);
        reportUnreachable();
        await showSnapshot(false);
      }
    })();
  }, [showSnapshot]);

  /*
   * Заказ из адреса открывается сразу, не дожидаясь списка: деталь тянется
   * отдельным запросом по id, и ждать сотню строк ради неё незачем. Списку он
   * при этом нужен — тот переключит вкладку, когда приедет.
   */
  useEffect(() => {
    const id = orderIdFromUrl();
    if (id === null) return;
    pendingOrderId.current = id;
    setSelectedId(id);
  }, []);

  useEffect(() => {
    const timer = setTimeout(() => setQuery(searchText.trim()), SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [searchText]);

  useEffect(() => {
    void load(false);
  }, [query, load]);

  /*
   * Фоновое обновление. На скрытой вкладке пропускаем такт: обновлять список,
   * на который никто не смотрит, значит греть сервер за чужой счёт.
   *
   * Без связи опрос редеет (`nextPollDelay`): при белом списке каждый запрос
   * висит до таймаута, и частый опрос только держал бы соединения. Событие
   * `online` и возврат на вкладку проверяют сразу.
   */
  useEffect(() => {
    let timer = 0;
    let stopped = false;
    let running = false;
    const tick = async () => {
      if (running || stopped) return;
      running = true;
      window.clearTimeout(timer);
      try {
        if (!document.hidden) await load(true);
      } finally {
        running = false;
      }
      if (!stopped) timer = window.setTimeout(tick, nextPollDelay(failures.current));
    };
    const onVisible = () => {
      if (!document.hidden && failures.current) void tick();
    };
    const onOnline = () => void tick();
    timer = window.setTimeout(tick, nextPollDelay(failures.current));
    window.addEventListener("online", onOnline);
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      window.removeEventListener("online", onOnline);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [load]);

  useEffect(() => {
    if (flashId === null) return;
    const timer = setTimeout(() => setFlashId(null), FLASH_MS);
    return () => clearTimeout(timer);
  }, [flashId]);

  /*
   * Прилипание считает наблюдатель за пустой меткой над полосой, а не сравнение
   * `scrollTop` с высотой шапки. Высота эта не постоянная: подпись под
   * заголовком переносится на вторую строку, когда заказов много, — и порог,
   * вычисленный один раз, промахнулся бы ровно у тех, у кого список длинный.
   */
  useEffect(() => {
    const sentinel = sentinelRef.current;
    const root = scrollRef.current;
    if (!sentinel || !root) return;
    const observer = new IntersectionObserver(
      ([entry]) => setStuck(!entry.isIntersecting),
      { root, threshold: 1 },
    );
    observer.observe(sentinel);
    return () => observer.disconnect();
  }, []);

  /** Кнопка поиска в прилипшей полосе: вернуть поле на экран и встать в него. */
  const focusSearch = useCallback(() => {
    scrollRef.current?.scrollTo({ top: 0, behavior: "smooth" });
    searchRef.current?.focus({ preventScroll: true });
  }, []);

  const handleOrderChanged = useCallback(
    (id: number) => {
      setFlashId(id);
      void load(false);
    },
    [load],
  );

  /*
   * Сканер ищет по загруженному списку, поэтому поиск на открытии сбрасывается:
   * он серверный и сужает тот же список, и заказ покупателя мог не попасть в
   * выдачу по чужой фамилии. Пока покупатель достаёт телефон, список успевает
   * перечитаться целиком.
   */
  const openScanner = useCallback(() => {
    setSearchText("");
    setScannerOpen(true);
  }, []);

  const closeScanner = useCallback(() => setScannerOpen(false), []);

  /*
   * Код со сканера → заказы покупателя. Решение на месте, без запроса: код уже
   * лежит в каждой строке списка (`customer_qr_code`).
   *
   * Открывается заказ сразу, только когда выбирать не из чего: один готовый к
   * выдаче или один заказ вообще. Несколько готовых на телефоне остаются
   * списком: открыть первый значило бы спрятать остальные за кнопкой «назад».
   * На широком экране список и так рядом, и первый открывается всегда.
   */
  const resolveCustomerCode = useCallback(
    (code: string): ScanVerdict => {
      const found = customerOrders(listRef.current, code);
      if (!found.length) return "no_orders";

      setScannerOpen(false);
      setCustomerCode(code);
      const ready = found.filter((o) => o.status === "ready_for_pickup");
      const target =
        ready.length === 1 || found.length === 1 ? found[0] : isTwoPane() ? found[0] : null;
      if (target) {
        selectOrder(target.id);
        setFlashId(target.id);
      }
      return "found";
    },
    [selectOrder],
  );

  // Показал покупатель QR — вкладки не в счёт: отдают всё, что готово, в каком
  // бы разделе оно ни лежало.
  const customerList = customerCode ? customerOrders(list, customerCode) : null;
  // Без связи поиск сужает копию на телефоне: серверу его не задать.
  // Догруженные страницы стоят за первой сотней; те, что уже поднялись в
  // неё фоновым опросом, не дублируются. Поиск идёт по серверу и старые
  // страницы не касается.
  const known = new Set(list.map((order) => order.id));
  const full = query ? list : [...list, ...older.filter((order) => !known.has(order.id))];
  const searchable = unreachable && query ? searchLocal(list, query) : full;
  const hasOlder = !query && !customerList && !unreachable && total > full.length;

  const loadOlder = async () => {
    if (loadingOlder) return;
    setLoadingOlder(true);
    try {
      const page = Math.floor(full.length / ORDERS_PAGE_SIZE) + 1;
      const data = await fetchOrders("", undefined, page);
      setTotal(data.total ?? total);
      setOlder((prev) => {
        const seen = new Set([...list, ...prev].map((order) => order.id));
        return [...prev, ...(data.items ?? []).filter((order) => !seen.has(order.id))];
      });
    } catch {
      showToast("Не удалось загрузить старые заказы", "error");
    } finally {
      setLoadingOlder(false);
    }
  };
  const visible = customerList ?? sortOrders(filterOrders(searchable, filter));
  const actionCount = countForTab(ACTION_FILTER, stats);
  const totalCount = stats?.total_active ?? 0;
  const verb = pluralize(actionCount, "требует", "требуют", "требуют");

  return (
    <div
      className={`orders-page flex min-h-0 flex-1 bg-background-light ${
        selectedId ? "has-selection" : ""
      }`}
    >
      {/* ── Колонка списка ──────────────────────────────────── */}
      {/*
        Заголовок с поиском лежит ВНУТРИ прокручиваемой области, а не над ней:
        на телефоне список занимает экран целиком, и 126 пикселей шапки,
        закреплённой навсегда, — это две строки заказов, отданные под то, что
        прочитано один раз. Уезжает шапка, остаётся полоса вкладок.
      */}
      <aside className="orders-list-pane flex min-h-0 w-full flex-col border-r border-gray-200 bg-white md:w-[280px] md:flex-shrink-0 lg:w-[340px] xl:w-[400px]">
        <div ref={scrollRef} className="custom-scrollbar flex-1 overflow-y-auto">
          <div className="px-4 pb-3 pt-4">
            <div className="flex items-center justify-between gap-3">
              <h1 className="text-[22px] font-bold leading-tight tracking-[-0.01em] text-[#111418]">
                Заказы
              </h1>
              <button type="button" className="orders-scan-cta" onClick={openScanner}>
                <Icon name="qr_code_scanner" className="text-[18px]" />
                Сканировать QR
              </button>
            </div>
            <div className="mt-0.5 text-[11.5px] text-[#617589]">
              {stats ? subtitle(totalCount, actionCount, verb) : " "}
            </div>

            <div className="relative mt-3">
              <Icon name="search" className="absolute left-3 top-1/2 -translate-y-1/2 text-[20px] text-gray-400" />
              <input
                ref={searchRef}
                type="text"
                autoComplete="off"
                value={searchText}
                onChange={(e) => {
                  setSearchText(e.target.value);
                  // Серверный поиск и список одного покупателя вместе не
                  // живут: набранное имя — это уже другой вопрос.
                  setCustomerCode(null);
                }}
                placeholder="Имя, телефон или номер заказа"
                className="w-full rounded-xl border-none bg-[#f0f2f4] py-2.5 pl-10 pr-12 text-sm text-[#111418] placeholder-[#94a3b8] transition-all focus:bg-white focus:outline-none focus:ring-2 focus:ring-primary"
              />
            </div>
          </div>

          {/* Метка, по уходу которой полоса считается прилипшей. */}
          <div ref={sentinelRef} aria-hidden="true" className="h-px" />

          <div className={`orders-tabbar ${stuck ? "is-stuck" : ""}`}>
            <div className="orders-tabbar-row">
              {customerList ? (
                <CustomerBar orders={customerList} onReset={() => setCustomerCode(null)} />
              ) : (
              <div className="orders-tabs" role="tablist"
      onKeyDown={tablistKeyDown} aria-label="Состояние заказов">
                {TABS.map((tab) => (
                  <button
                    type="button"
                    key={tab.filter}
                    role="tab"
                    aria-selected={filter === tab.filter}
                    className={`orders-tab ${filter === tab.filter ? "active" : ""}`}
                    onClick={() => setFilter(tab.filter)}
                  >
                    {tab.label}
                    {/* Пока счётчики не приехали, чисел нет вовсе: нарисованный
                        ноль читается как ответ, а его никто не давал. */}
                    {stats ? (
                      <span className="orders-tab-count">{countForTab(tab.filter, stats)}</span>
                    ) : null}
                  </button>
                ))}
              </div>
              )}
              {stuck ? (
                <>
                  <button
                    type="button"
                    className="orders-searchbtn"
                    aria-label="Сканировать QR-код покупателя"
                    onClick={openScanner}
                  >
                    <Icon name="qr_code_scanner" className="text-[20px]" />
                  </button>
                  <button
                    type="button"
                    className="orders-searchbtn"
                    aria-label="Поиск по заказам"
                    onClick={focusSearch}
                  >
                    <Icon name="search" className="text-[20px]" />
                  </button>
                </>
              ) : null}
            </div>
            {unreachable ? <OfflineLine syncedAt={syncedAt} /> : null}
          </div>

          {!listLoaded ? (
            <ListSkeleton />
          ) : visible.length ? (
            visible.map((order) => (
              <OrderRow
                key={order.id}
                order={order}
                active={order.id === selectedId}
                flash={order.id === flashId}
                // Срок отгрузки — только там, где о нём и спрашивают. На
                // вкладке звонков вопрос другой: кому звонить сейчас.
                showDue={filter === WORK_FILTER && !customerList}
                onSelect={selectOrder}
              />
            ))
          ) : (
            <EmptyList
              searching={!!query || !!customerList}
              onReset={() => {
                setSearchText("");
                setCustomerCode(null);
              }}
            />
          )}

          {listLoaded && hasOlder ? (
            <div className="flex flex-col items-center gap-1 px-4 py-4 text-center">
              <p className="text-xs text-neutral-text-secondary">
                Показаны {full.length} из {total}
              </p>
              <button
                type="button"
                onClick={() => void loadOlder()}
                disabled={loadingOlder}
                className="inline-flex h-10 items-center gap-1.5 rounded-lg border border-gray-200 bg-white px-4 text-sm font-bold text-neutral-text transition-colors hover:bg-gray-50 disabled:opacity-50"
              >
                <Icon name="keyboard_arrow_down" className="text-lg" />
                {loadingOlder ? "Загружаем…" : "Показать ещё"}
              </button>
            </div>
          ) : null}
        </div>
      </aside>

      {/* ── Колонка детали ──────────────────────────────────── */}
      <section
        ref={detailPaneRef}
        className="orders-detail-pane custom-scrollbar hidden min-h-0 flex-1 flex-col overflow-y-auto bg-background-light md:flex"
      >
        {/* Шапку с возвратом к списку рисует сам заказ: в ней стоят его номер и
            состояние, а знает их только он. */}
        {selectedId === null ? (
          <div className="flex flex-1 flex-col items-center justify-center px-6 text-center">
            <Icon name="order_approve" className="mb-4 text-[64px] text-gray-300" />
            <p className="mb-1 font-semibold text-[#111418]">Выберите заказ слева</p>
            <p className="max-w-sm text-sm text-[#617589]">
              Здесь появятся детали заказа, действия менеджера и история.
            </p>
          </div>
        ) : (
          <OrderDetail
            key={selectedId}
            orderId={selectedId}
            onOrderChanged={handleOrderChanged}
            onOpenOrder={selectOrder}
            onBack={closeDetail}
            fallback={list.find((o) => o.id === selectedId) ?? null}
            offlineSyncedAt={syncedAt}
          />
        )}
      </section>

      <CustomerScanSheet open={scannerOpen} onClose={closeScanner} onCode={resolveCustomerCode} />
    </div>
  );
}

/**
 * Чьи заказы сейчас на экране — после скана QR. Имя берётся из самого заказа:
 * другого источника у кабинета нет, а телефон стоит запасным, как в шторке
 * «Заказы клиента».
 */
function CustomerBar({ orders, onReset }: { orders: OrderListItem[]; onReset: () => void }) {
  const first = orders[0];
  const name = first ? first.customer_name || phonePretty(first.phone) : "Покупатель";
  const ready = orders.filter((o) => o.status === "ready_for_pickup").length;
  return (
    <div className="orders-customer-bar">
      <span className="orders-customer-icon">
        <Icon name="qr_code_scanner" />
      </span>
      <div className="min-w-0">
        <div className="orders-customer-name">{name}</div>
        <div className="orders-customer-meta">
          {orders.length
            ? `${orders.length} ${pluralize(orders.length, "заказ", "заказа", "заказов")}`
            : "Заказов нет"}
          {ready ? <span className="is-ready"> · {ready} к выдаче</span> : null}
        </div>
      </div>
      <button
        type="button"
        className="orders-customer-reset"
        aria-label="Показать все заказы"
        onClick={onReset}
      >
        <Icon name="close" className="text-[20px]" />
      </button>
    </div>
  );
}

/** Подпись под заголовком списка. Нулевую очередь действий не проговариваем. */
function subtitle(total: number, action: number, verb: string): string {
  const orders = `${total} ${pluralize(total, "заказ", "заказа", "заказов")}`;
  return action ? `${orders} · ${action} ${verb} действия` : orders;
}

/**
 * Строка списка — три строки, а не две.
 *
 * Порядок продиктован тем, в каком порядке на неё смотрят: сначала «чей заказ и
 * на сколько», потом «в каком он состоянии», потом «куда везти». Бейдж статуса
 * съезжает во вторую строку именно поэтому: рядом с именем он отнимал у него
 * половину ширины, и в узкой колонке от имени оставалось многоточие.
 *
 * Перезвон стоит НАД именем и покрашен, когда просрочен. Это причина, по
 * которой заказ оказался первым в списке (`sortOrders`), и прочитать её надо
 * раньше, чем всё остальное.
 */
function OrderRow({
  order,
  active,
  flash,
  showDue,
  onSelect,
}: {
  order: OrderListItem;
  active: boolean;
  flash: boolean;
  showDue: boolean;
  onSelect: (id: number) => void;
}) {
  const needsAction = ["new", "awaiting_call", "callback_scheduled"].includes(order.status);
  const callbackAt = order.callback_scheduled_at ? new Date(order.callback_scheduled_at) : null;
  const overdue = !!callbackAt && callbackAt.getTime() < Date.now();
  const due = showDue ? deliveryDueBadge(order.delivery_date) : null;

  return (
    <button
      type="button"
      onClick={() => onSelect(order.id)}
      className={`order-row ${active ? "is-active" : ""} ${needsAction ? "needs-action" : ""} ${
        flash ? "just-updated" : ""
      }`}
    >
      {callbackAt ? (
        <div className={`order-row-callback ${overdue ? "is-late" : ""}`}>
          <Icon name="phone_callback" />
          {overdue ? "Перезвон просрочен" : "Перезвон"} · {fmtDateTime(callbackAt)}
        </div>
      ) : null}

      <div className="order-row-top">
        <span className="order-name truncate text-[15px] font-bold text-[#111418]">
          {order.customer_name || "—"}
        </span>
        {order.status === "new" ? <span className="order-row-new-dot" /> : null}
        <span className="order-row-sum">{fmtMoney(order.total_amount)}</span>
      </div>

      <div className="order-row-meta">
        <span className={`status-badge ${statusCls(order.status)} shrink-0`}>
          {statusLabel(order.status)}
        </span>
        <span className="order-row-id truncate">
          {orderNumber(order)} · {fmtRelative(tsToDate(order.created_at))}
        </span>
      </div>

      <div className="order-row-where">
        {order.type === "delivery" ? <Icon name="local_shipping" /> : <Icon name="storefront" />}
        <span className="truncate">
          {order.type === "delivery"
            ? order.delivery_address || "Адрес не указан"
            : "Самовывоз"}
        </span>
        {due ? <span className={`order-row-due is-${due.tone}`}>{due.label}</span> : null}
      </div>
    </button>
  );
}

function ListSkeleton() {
  return (
    <div className="animate-pulse">
      {Array.from({ length: 6 }).map((_, i) => (
        <div key={i} className="flex flex-col gap-2 border-b border-gray-100 px-4 py-3.5">
          <div className="flex items-center justify-between gap-2">
            <div className="flex flex-1 flex-col gap-1.5">
              <div className="h-3.5 w-2/5 rounded bg-gray-200" />
              <div className="h-3 w-1/3 rounded bg-gray-100" />
            </div>
            <div className="h-5 w-16 shrink-0 rounded-full bg-gray-200" />
          </div>
          <div className="flex items-center justify-between gap-2">
            <div className="h-3 w-1/2 rounded bg-gray-100" />
            <div className="h-3.5 w-14 shrink-0 rounded bg-gray-200" />
          </div>
        </div>
      ))}
    </div>
  );
}

function EmptyList({ searching, onReset }: { searching: boolean; onReset: () => void }) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-14 text-center">
      <Icon name={searching ? "search_off" : "shopping_bag"} className="mb-3 text-[52px] text-gray-300" />
      <p className="mb-1 font-semibold text-[#111418]">
        {searching ? "Ничего не найдено" : "Заказов пока нет"}
      </p>
      <p className="text-sm text-[#617589]">
        {searching
          ? "Попробуйте изменить запрос или сбросить его."
          : "Когда клиенты оформят заказы, они появятся здесь."}
      </p>
      {/*
        Кнопка сброса нужна ровно на узком экране: поле поиска там уезжает под
        прилипшую полосу, и выход из поиска обязан быть там, куда человек
        смотрит. На широком экране поле рядом, но и там кнопка не мешает.
      */}
      {searching ? (
        <button type="button" className="btn-secondary mt-4" onClick={onReset}>
          Сбросить поиск
        </button>
      ) : null}
    </div>
  );
}
