"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { AdminPage } from "@/components/admin/AdminPage";
import { FilterField, FiltersButton, FiltersSheet } from "@/components/admin/FiltersSheet";
import { SegmentedControl } from "@/components/analytics/SegmentedControl";
import { usePhone } from "@/components/cabinet/usePhone";
import { Icon } from "@/components/icons";
import {
  FEED_KINDS,
  FEED_LIMITS,
  FEEDS,
  PRODUCT_SCOPES,
  fetchFeedPreview,
  type FeedKind,
  type FeedProductItem,
  type FeedProjectItem,
  type FeedTarget,
  type ProductScope,
} from "@/lib/feed-preview";

/**
 * Лента в приложении — /admin/feed-preview.
 *
 * Показывает то, что в JSON глазами не ловится: одинаков ли порядок у двух
 * сессий (поле «Устройство» даёт вторую), не повторилась ли карточка на
 * следующей странице, что приходит в пустом табе. Повтор обведён красным, и
 * под сеткой тогда же печатается, что это значит. Переключатель наверху решает,
 * какая лента: проекты или товары — движок один, различаются только строка
 * управления и карточка.
 *
 * Состояние ленты держится в ref рядом со state: дозагрузку зовут и кнопка, и
 * наблюдатель прокрутки, и курсор им нужен последний, а не тот, что был при
 * последнем рендере. Смена ленты, таба, раздела, id, города, размера или
 * устройства начинает ленту заново и делает ответы на прежние запросы
 * устаревшими (`generation`).
 */

type Card<Item> = { item: Item; dupe: boolean };

type ProjectsFeed = {
  target: "projects";
  feedId: string | null;
  algo: string | null;
  cursor: string | null;
  pages: number;
  cards: Card<FeedProjectItem>[];
  dupes: number;
};

type ProductsFeed = {
  target: "products";
  feedId: string | null;
  algo: string | null;
  cursor: string | null;
  pages: number;
  cards: Card<FeedProductItem>[];
  dupes: number;
};

type Feed = ProjectsFeed | ProductsFeed;

type LogRow = {
  n: number;
  query: string;
  status: number | null;
  ms: number;
  items: number;
  next: string;
};

type Failure = { status: number | null; detail: string };

function emptyFeed(target: FeedTarget): Feed {
  if (target === "projects") {
    return { target, feedId: null, algo: null, cursor: null, pages: 0, cards: [], dupes: 0 };
  }
  return { target, feedId: null, algo: null, cursor: null, pages: 0, cards: [], dupes: 0 };
}

/** Обе ленты нумеруют товар/проект числовым `id` — дедуп общий для обеих. */
function mergeItems<Item extends { id: number }>(
  base: { cards: Card<Item>[]; dupes: number },
  items: Item[],
): { cards: Card<Item>[]; dupes: number } {
  const seen = new Set(base.cards.map((card) => card.item.id));
  const cards = [...base.cards];
  let dupes = base.dupes;
  for (const item of items) {
    const dupe = seen.has(item.id);
    if (dupe) dupes += 1;
    else seen.add(item.id);
    cards.push({ item, dupe });
  }
  return { cards, dupes };
}

const CONTROL =
  "h-10 rounded-lg border border-neutral-border bg-white px-3 text-sm text-neutral-text shadow-sm";

export function FeedPreviewClient() {
  const [feedTarget, setFeedTarget] = useState<FeedTarget>("projects");
  const [kind, setKind] = useState<FeedKind>("design");
  const [scope, setScope] = useState<ProductScope>("recommended");
  const [categoryId, setCategoryId] = useState("");
  const [categoryIdDraft, setCategoryIdDraft] = useState("");
  const [roomId, setRoomId] = useState("");
  const [roomIdDraft, setRoomIdDraft] = useState("");
  const [cityId, setCityId] = useState("");
  const [cityIdDraft, setCityIdDraft] = useState("");
  const [limit, setLimit] = useState<number>(20);
  const [device, setDevice] = useState("");
  const [deviceDraft, setDeviceDraft] = useState("");
  const [auto, setAuto] = useState(true);
  const [feed, setFeed] = useState<Feed>(() => emptyFeed("projects"));
  const [log, setLog] = useState<LogRow[]>([]);
  const [failure, setFailure] = useState<Failure | null>(null);
  const [loading, setLoading] = useState(false);
  const phone = usePhone();
  const [paramsOpen, setParamsOpen] = useState(false);

  const feedRef = useRef<Feed>(feed);
  const busy = useRef(false);
  const generation = useRef(0);
  const sentinel = useRef<HTMLDivElement>(null);

  const commit = (next: Feed) => {
    feedRef.current = next;
    setFeed(next);
  };

  const load = useCallback(
    async (fresh: boolean) => {
      if (fresh) {
        generation.current += 1;
      } else if (busy.current || (feedRef.current.pages > 0 && !feedRef.current.cursor)) {
        return;
      }
      const gen = generation.current;
      const stale = fresh ? emptyFeed(feedTarget) : feedRef.current;
      if (fresh) {
        commit(stale);
        setLog([]);
      }
      setFailure(null);
      busy.current = true;
      setLoading(true);

      const started = performance.now();
      const n = stale.pages + 1;

      if (stale.target === "projects") {
        const base = stale;
        const result = await fetchFeedPreview({ feed: "projects", kind, cursor: base.cursor, limit, device });
        if (gen !== generation.current) return;
        busy.current = false;
        setLoading(false);
        const ms = Math.round(performance.now() - started);
        const query = (base.cursor ? `cursor=…${base.cursor.slice(-8)}` : `kind=${kind}`) + ` limit=${limit}`;

        if (!result.ok) {
          // Курсор не трогаем: «Показать ещё» повторит ту же страницу.
          commit({ ...base, pages: n });
          setLog((prev) => [{ n, query, status: result.status, ms, items: 0, next: "—" }, ...prev]);
          setFailure({ status: result.status, detail: result.detail });
          return;
        }

        const { cards, dupes } = mergeItems(base, result.page.items);
        commit({
          target: "projects",
          feedId: result.page.feed_id,
          algo: result.page.algo,
          cursor: result.page.next_cursor,
          pages: n,
          cards,
          dupes,
        });
        setLog((prev) => [
          {
            n,
            query,
            status: result.status,
            ms,
            items: result.page.items.length,
            next: result.page.next_cursor ? "есть" : "null",
          },
          ...prev,
        ]);
        return;
      }

      const base = stale;
      const result = await fetchFeedPreview({
        feed: "products",
        scope,
        categoryId,
        roomId,
        cityId,
        cursor: base.cursor,
        limit,
        device,
      });
      if (gen !== generation.current) return;
      busy.current = false;
      setLoading(false);
      const ms = Math.round(performance.now() - started);
      const query =
        (base.cursor
          ? `cursor=…${base.cursor.slice(-8)}`
          : `scope=${scope}` +
            (scope === "category" && categoryId ? `&category_id=${categoryId}` : "") +
            (scope === "room" && roomId ? `&room_id=${roomId}` : "") +
            (cityId ? `&city_id=${cityId}` : "")) + ` limit=${limit}`;

      if (!result.ok) {
        commit({ ...base, pages: n });
        setLog((prev) => [{ n, query, status: result.status, ms, items: 0, next: "—" }, ...prev]);
        setFailure({ status: result.status, detail: result.detail });
        return;
      }

      const { cards, dupes } = mergeItems(base, result.page.items);
      commit({
        target: "products",
        feedId: result.page.feed_id,
        algo: result.page.algo,
        cursor: result.page.next_cursor,
        pages: n,
        cards,
        dupes,
      });
      setLog((prev) => [
        {
          n,
          query,
          status: result.status,
          ms,
          items: result.page.items.length,
          next: result.page.next_cursor ? "есть" : "null",
        },
        ...prev,
      ]);
    },
    [feedTarget, kind, scope, categoryId, roomId, cityId, limit, device],
  );

  useEffect(() => {
    void load(true);
  }, [load]);

  // Наблюдатель заводится один раз, а зовёт всегда свежие load и auto.
  const loadRef = useRef(load);
  const autoRef = useRef(auto);
  useEffect(() => {
    loadRef.current = load;
    autoRef.current = auto;
  }, [load, auto]);

  useEffect(() => {
    const node = sentinel.current;
    if (!node) return;
    // Прокручивается <main> кабинета, а не окно: корнем берём его, иначе
    // запас в 400px считался бы от края окна и ничего не давал.
    const observer = new IntersectionObserver(
      (entries) => {
        if (autoRef.current && entries.some((entry) => entry.isIntersecting)) {
          void loadRef.current(false);
        }
      },
      { root: node.closest("main"), rootMargin: "400px" },
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  const applyDevice = () => {
    const value = deviceDraft.trim();
    if (value !== device) setDevice(value);
  };
  const applyCategoryId = () => {
    const value = categoryIdDraft.trim();
    if (value !== categoryId) setCategoryId(value);
  };
  const applyRoomId = () => {
    const value = roomIdDraft.trim();
    if (value !== roomId) setRoomId(value);
  };
  const applyCityId = () => {
    const value = cityIdDraft.trim();
    if (value !== cityId) setCityId(value);
  };

  const done = feed.pages > 0 && !feed.cursor && !failure;
  const expired = failure?.status === 410;

  // Число на кнопке «Параметры»: сколько отличается от того, с чем экран
  // открывается. Закрытая шторка не должна прятать, что лента смотрится
  // с чужим устройством или по одной категории.
  const paramsCount = [
    feedTarget === "projects" ? kind !== "design" : scope !== "recommended",
    feedTarget === "products" && scope === "category" && categoryId !== "",
    feedTarget === "products" && scope === "room" && roomId !== "",
    feedTarget === "products" && cityId !== "",
    limit !== 20,
    device !== "",
    !auto,
  ].filter(Boolean).length;

  const resetParams = () => {
    setKind("design");
    setScope("recommended");
    setCategoryId("");
    setCategoryIdDraft("");
    setRoomId("");
    setRoomIdDraft("");
    setCityId("");
    setCityIdDraft("");
    setLimit(20);
    setDevice("");
    setDeviceDraft("");
    setAuto(true);
  };

  // Контролы одни на оба дерева: на широком экране они стоят строками под
  // переключателем ленты, на телефоне те же самые лежат в шторке. Второй
  // набор полей означал бы два поля ввода на одно значение.
  const kindControl =
    feedTarget === "projects" ? (
      <SegmentedControl
        options={FEED_KINDS}
        value={kind}
        onChange={setKind}
        ariaLabel="Таб ленты"
        stretch
      />
    ) : (
      <SegmentedControl
        options={PRODUCT_SCOPES}
        value={scope}
        onChange={setScope}
        ariaLabel="Раздел ленты товаров"
        stretch
      />
    );
  const input = phone ? "h-11 w-full" : "w-40";
  const idControls =
    feedTarget === "products" ? (
      <>
        {scope === "category" ? (
          <Field phone={phone} label="Категория (id)" code="category_id">
            <input
              value={categoryIdDraft}
              onChange={(event) => setCategoryIdDraft(event.target.value)}
              onBlur={applyCategoryId}
              onKeyDown={(event) => {
                if (event.key === "Enter") applyCategoryId();
              }}
              inputMode="numeric"
              placeholder="id категории"
              className={`${CONTROL} ${input}`}
            />
          </Field>
        ) : null}
        {scope === "room" ? (
          <Field phone={phone} label="Комната (id)" code="room_id">
            <input
              value={roomIdDraft}
              onChange={(event) => setRoomIdDraft(event.target.value)}
              onBlur={applyRoomId}
              onKeyDown={(event) => {
                if (event.key === "Enter") applyRoomId();
              }}
              inputMode="numeric"
              placeholder="id комнаты"
              className={`${CONTROL} ${input}`}
            />
          </Field>
        ) : null}
        <Field phone={phone} label="Город (id)" code="city_id">
          <input
            value={cityIdDraft}
            onChange={(event) => setCityIdDraft(event.target.value)}
            onBlur={applyCityId}
            onKeyDown={(event) => {
              if (event.key === "Enter") applyCityId();
            }}
            inputMode="numeric"
            placeholder="все города"
            className={`${CONTROL} ${input}`}
          />
        </Field>
      </>
    ) : null;
  const limitControl = (
    <Field phone={phone} label="На странице">
      <select
        value={limit}
        onChange={(event) => setLimit(Number(event.target.value))}
        className={`${CONTROL} ${phone ? "h-11 w-full" : ""}`}
      >
        {FEED_LIMITS.map((value) => (
          <option key={value} value={value}>
            {value}
          </option>
        ))}
      </select>
    </Field>
  );
  const deviceControl = (
    <Field phone={phone} label="Устройство">
      <input
        value={deviceDraft}
        onChange={(event) => setDeviceDraft(event.target.value)}
        onBlur={applyDevice}
        onKeyDown={(event) => {
          if (event.key === "Enter") applyDevice();
        }}
        placeholder="X-Device-Id, необязательно"
        className={`${CONTROL} ${phone ? "h-11 w-full" : "w-56"} min-w-0`}
      />
    </Field>
  );
  // В шторке флажок стоит справа, а строка целиком — цель нажатия.
  const autoControl = (
    <label
      className={
        phone
          ? "flex min-h-11 flex-row-reverse items-center justify-between gap-3 text-sm font-bold text-neutral-text"
          : "flex items-center gap-2 text-sm text-neutral-text-secondary"
      }
    >
      <input
        type="checkbox"
        checked={auto}
        onChange={(event) => setAuto(event.target.checked)}
        className={phone ? "size-5 shrink-0 accent-primary" : ""}
      />
      Догружать при прокрутке
    </label>
  );

  return (
    <AdminPage
      title="Лента в приложении"
      description="То, что приложение показывает в ленте. Порядок решает сервер."
    >
      <div className="flex flex-col gap-3">
        <SegmentedControl
          options={FEEDS}
          value={feedTarget}
          onChange={setFeedTarget}
          ariaLabel="Какая лента"
          stretch
        />

        {phone ? (
          // Снаружи остаются лента, «Параметры» и «Обновить»: шесть строк
          // полей отодвигали первую карточку за экран.
          <>
            <FiltersButton
              label="Параметры"
              count={paramsCount}
              onClick={() => setParamsOpen(true)}
              className="w-full justify-center"
            />
            <button
              type="button"
              onClick={() => void load(true)}
              className="inline-flex h-11 w-full items-center justify-center gap-2 rounded-lg border border-neutral-border bg-white px-4 text-sm font-bold text-neutral-text shadow-sm transition-colors hover:bg-gray-50"
            >
              <Icon name="refresh" className="text-lg" />
              Обновить
            </button>
          </>
        ) : (
          <>
            {kindControl}
            {idControls ? (
              <div className="flex flex-wrap items-center gap-3">{idControls}</div>
            ) : null}
            <div className="flex flex-wrap items-center gap-3">
              {limitControl}
              {deviceControl}
              <button
                type="button"
                onClick={() => void load(true)}
                className="inline-flex h-10 items-center gap-2 rounded-lg border border-neutral-border bg-white px-4 text-sm font-bold text-neutral-text shadow-sm transition-colors hover:bg-gray-50"
              >
                <Icon name="refresh" className="text-lg" />
                Открыть заново
              </button>
              {autoControl}
            </div>
          </>
        )}
      </div>

      {phone ? (
        <FiltersSheet
          open={paramsOpen}
          onClose={() => setParamsOpen(false)}
          title="Параметры"
          count={paramsCount}
          onReset={resetParams}
        >
          <FilterField label={feedTarget === "projects" ? "Таб ленты" : "Раздел"}>
            {kindControl}
          </FilterField>
          {idControls}
          {limitControl}
          {deviceControl}
          {autoControl}
        </FiltersSheet>
      ) : null}

      <div className="flex min-w-0 flex-wrap gap-x-5 gap-y-1 break-words text-[13px] text-neutral-text-secondary">
        <Meta label="feed_id" value={feed.feedId} mono />
        <Meta label="algo" value={feed.algo} />
        <Meta label="Страниц" value={String(feed.pages)} />
        <Meta label="Карточек" value={String(feed.cards.length)} />
        <Meta
          label="next_cursor"
          value={feed.cursor ? "есть" : done ? "null, конец" : null}
        />
        {feed.dupes > 0 ? (
          <span className="font-bold text-red-600">Повторов: {feed.dupes}</span>
        ) : null}
      </div>

      {failure ? (
        <div className="flex flex-wrap items-center gap-3 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          <span className="font-bold">{failure.status ?? "Сеть"}</span>
          <span className="min-w-0 break-words">{failure.detail}</span>
          {expired ? (
            <button
              type="button"
              onClick={() => void load(true)}
              className="ml-auto inline-flex h-9 items-center rounded-lg border border-red-200 bg-white px-3 font-bold text-red-700 hover:bg-red-100"
            >
              Открыть заново
            </button>
          ) : null}
        </div>
      ) : null}

      {feed.cards.length > 0 ? (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(240px,1fr))] gap-3">
          {feed.target === "projects"
            ? feed.cards.map((card, index) => (
                <ProjectFeedCard key={`${card.item.id}-${index}`} card={card} />
              ))
            : feed.cards.map((card, index) => (
                <ProductFeedCard key={`${card.item.id}-${index}`} card={card} />
              ))}
        </div>
      ) : null}

      {feed.dupes > 0 ? (
        <p className="text-sm text-red-600">
          Красная рамка: эта карточка уже была выше. Страницы ленты не должны пересекаться.
        </p>
      ) : null}

      <div className="text-sm text-neutral-text-secondary">
        {loading ? (
          "Загружаем…"
        ) : feed.cursor ? (
          <button
            type="button"
            onClick={() => void load(false)}
            className="inline-flex h-11 items-center gap-2 rounded-lg border border-neutral-border bg-white px-5 text-sm font-bold text-neutral-text shadow-sm transition-colors hover:bg-gray-50"
          >
            Показать ещё
          </button>
        ) : done ? (
          feed.cards.length > 0 ? (
            "Лента кончилась: next_cursor пустой."
          ) : (
            "Пусто: здесь пока ничего нет."
          )
        ) : null}
      </div>
      <div ref={sentinel} className="h-px" />

      {log.length > 0 && phone ? (
        // Шесть колонок в 320px не помещаются, а таблица с боковой прокруткой
        // прячет код ответа — то, ради чего журнал и смотрят.
        <ul className="flex flex-col divide-y divide-neutral-border text-xs text-neutral-text-secondary">
          {log.map((row) => (
            <li key={row.n} className="flex flex-col gap-0.5 py-2 tabular-nums">
              <span className="flex flex-wrap gap-x-3">
                <span>#{row.n}</span>
                <span
                  className={`font-bold ${row.status === 200 ? "text-green-700" : "text-red-600"}`}
                >
                  {row.status ?? "сеть"}
                </span>
                <span>{row.ms} мс</span>
                <span>items {row.items}</span>
                <span>next_cursor {row.next}</span>
              </span>
              <span className="break-all font-mono">{row.query}</span>
            </li>
          ))}
        </ul>
      ) : log.length > 0 ? (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-xs text-neutral-text-secondary">
            <thead>
              <tr>
                {["#", "Запрос", "Код", "мс", "items", "next_cursor"].map((head) => (
                  <th key={head} className="whitespace-nowrap px-2 py-1 text-left font-semibold">
                    {head}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {log.map((row) => (
                <tr key={row.n} className="border-t border-neutral-border tabular-nums">
                  <td className="whitespace-nowrap px-2 py-1">{row.n}</td>
                  <td className="whitespace-nowrap px-2 py-1 font-mono">{row.query}</td>
                  <td
                    className={`whitespace-nowrap px-2 py-1 font-bold ${
                      row.status === 200 ? "text-green-700" : "text-red-600"
                    }`}
                  >
                    {row.status ?? "сеть"}
                  </td>
                  <td className="whitespace-nowrap px-2 py-1">{row.ms}</td>
                  <td className="whitespace-nowrap px-2 py-1">{row.items}</td>
                  <td className="whitespace-nowrap px-2 py-1">{row.next}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}

      <p className="max-w-3xl text-[13px] leading-relaxed text-neutral-text-secondary">
        Порядок закреплён за feed_id, поэтому страницы не пересекаются. Номер на карточке
        считается с нуля, в аналитику уходит на единицу больше. Курсор живёт два часа, потом
        лента отвечает 410. Это не поломка: ленту просто открывают заново. Размер 51 в списке
        нужен, чтобы увидеть ответ 422.
      </p>
    </AdminPage>
  );
}

/**
 * Подпись поля: на широком экране слева от контрола, в шторке — над ним
 * (`FilterField`). `code` — сырое имя параметра, как его называет ручка; на
 * широком экране оно и стоит подписью, в шторке контрол шире и подпись
 * по-русски читается быстрее.
 */
function Field({
  phone,
  label,
  code,
  children,
}: {
  phone: boolean;
  label: string;
  code?: string;
  children: React.ReactNode;
}) {
  if (phone) return <FilterField label={label}>{children}</FilterField>;
  return (
    <label className="flex min-w-0 items-center gap-2 text-sm text-neutral-text-secondary">
      {code ?? label}
      {children}
    </label>
  );
}

function Meta({ label, value, mono }: { label: string; value: string | null; mono?: boolean }) {
  return (
    <span>
      {label}{" "}
      <b className={`font-semibold text-neutral-text tabular-nums ${mono ? "font-mono text-xs" : ""}`}>
        {value || "—"}
      </b>
    </span>
  );
}

function ProjectFeedCard({ card }: { card: Card<FeedProjectItem> }) {
  const { item, dupe } = card;
  const [raw, setRaw] = useState(false);
  const cover = item.images[0] ?? null;

  return (
    <article
      className={`flex flex-col overflow-hidden rounded-xl border bg-white shadow-sm ${
        dupe ? "border-red-500 ring-1 ring-red-500" : "border-neutral-border"
      }`}
    >
      <div className="relative aspect-[4/3] max-w-full bg-gray-100">
        {cover ? (
          // Обычный img, а не next/image: файлы лежат в Object Storage, чей
          // хост в remotePatterns не заведён.
          <img
            src={cover.thumbnail_url || cover.url}
            alt=""
            loading="lazy"
            className="h-full w-full object-cover"
          />
        ) : (
          <span className="absolute inset-0 grid place-items-center text-xs text-neutral-text-secondary">
            Нет фото
          </span>
        )}
        <span className="absolute left-2 top-2 rounded-md bg-black/75 px-1.5 py-0.5 text-[11px] font-semibold text-white tabular-nums">
          #{item.position}
        </span>
        {item.images.length > 1 ? (
          <span className="absolute right-2 top-2 rounded-md bg-black/60 px-1.5 py-0.5 text-[11px] text-white">
            {item.images.length} фото
          </span>
        ) : null}
      </div>

      <div className="flex flex-1 flex-col gap-2 p-3">
        <p className="font-semibold leading-snug text-neutral-text">
          {item.title}
          {dupe ? <span className="ml-1 text-red-600">повтор</span> : null}
        </p>
        {item.description ? (
          <p className="line-clamp-2 text-[13px] text-neutral-text-secondary">{item.description}</p>
        ) : null}

        <div className="flex min-w-0 items-center gap-2 text-[13px]">
          {item.author.avatar_url ? (
            <img
              src={item.author.avatar_url}
              alt=""
              loading="lazy"
              className="h-6 w-6 shrink-0 rounded-full object-cover"
            />
          ) : (
            <span className="h-6 w-6 shrink-0 rounded-full bg-gray-200" />
          )}
          <span className="truncate text-neutral-text">{item.author.name}</span>
          {item.author.is_verified ? <span className="text-primary">✓</span> : null}
          {item.author.type === "platform" ? (
            <span className="shrink-0 text-neutral-text-secondary">· редакция</span>
          ) : null}
        </div>

        {item.attributes.length > 0 ? (
          <div className="flex flex-wrap gap-1">
            {item.attributes.map((attribute, index) => (
              <span
                key={`${attribute.type_name}-${index}`}
                className="rounded-md bg-gray-100 px-1.5 py-0.5 text-[11px] text-neutral-text-secondary"
              >
                {attribute.type_name}: {attribute.value}
              </span>
            ))}
          </div>
        ) : null}

        <div className="mt-auto flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-neutral-text-secondary">
          <span>id {item.id}</span>
          <span>{item.kind}</span>
          <span>Товаров: {item.product_count}</span>
          {item.share_code ? (
            <span>{item.share_code}</span>
          ) : (
            <span className="font-bold text-red-600">Без share</span>
          )}
          <button
            type="button"
            onClick={() => setRaw((value) => !value)}
            className="ml-auto inline-flex h-9 items-center rounded-md border border-neutral-border px-2.5 hover:bg-gray-50 md:h-auto md:px-2 md:py-0.5"
          >
            JSON
          </button>
        </div>
      </div>

      {raw ? (
        <pre className="mx-3 mb-3 max-h-80 overflow-auto rounded-lg bg-gray-900 p-2.5 text-[11px] text-gray-200">
          {JSON.stringify(item, null, 2)}
        </pre>
      ) : null}
    </article>
  );
}

/** `Number(...)` + `toLocaleString`: сумма приходит строкой, не числом. */
function formatMoney(value: string | null): string | null {
  if (value === null) return null;
  const amount = Number(value);
  if (Number.isNaN(amount)) return value;
  return amount.toLocaleString("ru-RU");
}

function stockLabel(quantity: string | null): string {
  if (quantity === null) return "Под заказ";
  return Number(quantity) > 0 ? "В наличии" : "Нет в наличии";
}

function ProductFeedCard({ card }: { card: Card<FeedProductItem> }) {
  const { item, dupe } = card;
  const [raw, setRaw] = useState(false);
  const cover = item.images[0] ?? null;

  return (
    <article
      className={`flex flex-col overflow-hidden rounded-xl border bg-white shadow-sm ${
        dupe ? "border-red-500 ring-1 ring-red-500" : "border-neutral-border"
      }`}
    >
      <div className="relative aspect-[4/3] max-w-full bg-gray-100">
        {cover ? (
          // Обычный img, а не next/image: файлы лежат в Object Storage, чей
          // хост в remotePatterns не заведён.
          <img
            src={cover.thumbnail_url || cover.image_url}
            alt=""
            loading="lazy"
            className="h-full w-full object-cover"
          />
        ) : (
          <span className="absolute inset-0 grid place-items-center text-xs text-neutral-text-secondary">
            Нет фото
          </span>
        )}
        <span className="absolute left-2 top-2 rounded-md bg-black/75 px-1.5 py-0.5 text-[11px] font-semibold text-white tabular-nums">
          #{item.position}
        </span>
        {item.images.length > 1 ? (
          <span className="absolute right-2 top-2 rounded-md bg-black/60 px-1.5 py-0.5 text-[11px] text-white">
            {item.images.length} фото
          </span>
        ) : null}
      </div>

      <div className="flex flex-1 flex-col gap-2 p-3">
        <p className="font-semibold leading-snug text-neutral-text">
          {item.name}
          {dupe ? <span className="ml-1 text-red-600">повтор</span> : null}
        </p>

        <div className="flex flex-wrap items-baseline gap-2">
          <span className="font-semibold text-neutral-text">
            {item.price !== null ? `${formatMoney(item.price)} ₽` : "Цена не указана"}
          </span>
          <span className="text-[12px] text-neutral-text-secondary">/ {item.unit}</span>
          {item.old_price !== null ? (
            <span className="text-[12px] text-neutral-text-secondary line-through">
              {formatMoney(item.old_price)} ₽
            </span>
          ) : null}
        </div>

        <p className="text-[13px] text-neutral-text-secondary">{stockLabel(item.quantity)}</p>

        <div className="flex min-w-0 items-center gap-2 text-[13px]">
          {item.company?.logo_thumbnail ? (
            <img
              src={item.company.logo_thumbnail}
              alt=""
              loading="lazy"
              className="h-6 w-6 shrink-0 rounded-full object-cover"
            />
          ) : (
            <span className="h-6 w-6 shrink-0 rounded-full bg-gray-200" />
          )}
          <span className="truncate text-neutral-text">{item.company?.name || "Компания не указана"}</span>
        </div>

        <div className="mt-auto flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-neutral-text-secondary">
          <span>id {item.id}</span>
          <span>Характеристик: {item.attributes.length}</span>
          <span>Вариантов: {item.variants.length}</span>
          {item.share_code ? (
            <span>{item.share_code}</span>
          ) : (
            <span className="font-bold text-red-600">Без ссылки</span>
          )}
          <button
            type="button"
            onClick={() => setRaw((value) => !value)}
            className="ml-auto inline-flex h-9 items-center rounded-md border border-neutral-border px-2.5 hover:bg-gray-50 md:h-auto md:px-2 md:py-0.5"
          >
            JSON
          </button>
        </div>
      </div>

      {raw ? (
        <pre className="mx-3 mb-3 max-h-80 overflow-auto rounded-lg bg-gray-900 p-2.5 text-[11px] text-gray-200">
          {JSON.stringify(item, null, 2)}
        </pre>
      ) : null}
    </article>
  );
}
