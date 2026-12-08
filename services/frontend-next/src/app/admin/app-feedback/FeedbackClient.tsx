"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { oneOf, useUrlQuery } from "@/components/admin/useUrlQuery";
import {
  SelectCheck,
  SelectionAction,
  SelectionBar,
  bulkSummary,
  useSelection,
} from "@/components/cabinet/SelectionBar";

import { AdminPage } from "@/components/admin/AdminPage";
import { SegmentedControl } from "@/components/analytics/SegmentedControl";
import { usePhone } from "@/components/cabinet/usePhone";
import { Icon } from "@/components/icons";
import { useToast } from "@/components/ui/Toast";
import {
  fetchFeedback,
  formatMoscow,
  PAGE_SIZE,
  setFeedbackStatus,
  techLines,
  type FeedbackItem,
  type FeedbackStatus,
} from "@/lib/app-feedback";
import { plural } from "@/lib/format";

/**
 * Обращения из мобильного приложения — /admin/app-feedback.
 *
 * Мобильный близнец тех. поддержки, и намеренно не она: там тред с ответами и
 * непрочитанным, здесь одностороннее сообщение. Всё действие экрана — прочитать
 * и закрыть; ответ уходит почтой из своего ящика, поэтому адрес стоит ссылкой
 * `mailto:`, а формы ответа тут нет.
 *
 * Данные грузятся в браузере, а не на сервере: фильтр переключают постоянно, и
 * ставить первый такой запрос перед TTFB незачем — с сервера приехала бы
 * страница, которую тут же перезапросят. Та же причина, что у
 * /admin/app-installs.
 *
 * Закрытое обращение НЕ исчезает из списка «Новые» сразу. Строка остаётся с
 * новым бейджем до следующей загрузки: иначе она пропадала бы под курсором
 * вместе с кнопкой «Вернуть в новые», и отменить случайное нажатие было бы
 * нечем, а список прыгал бы на каждое действие.
 */

const FILTERS = [
  { value: "new", label: "Новые" },
  { value: "resolved", label: "Решённые" },
  { value: "all", label: "Все" },
] as const;

type Filter = (typeof FILTERS)[number]["value"];

type State = "loading" | "ready" | "error";

/** Отбор в адресе: `status`. «Новые» стоят по умолчанию и в адрес не пишутся. */
const CODEC = {
  parse: (params: URLSearchParams): { status: Filter } => ({
    status: oneOf(params, "status", ["new", "resolved", "all"] as const),
  }),
  serialize: (state: { status: Filter }) => ({
    status: state.status === "new" ? null : state.status,
  }),
};

export function FeedbackClient() {
  const toast = useToast();
  const phone = usePhone();

  const [{ status: filter }, setQuery] = useUrlQuery(CODEC);
  const setFilter = useCallback((status: Filter) => setQuery({ status }), [setQuery]);
  const [items, setItems] = useState<FeedbackItem[]>([]);
  const [total, setTotal] = useState(0);
  const [state, setState] = useState<State>("loading");
  const [error, setError] = useState("");
  const [loadingMore, setLoadingMore] = useState(false);
  /** id обращения, по которому идёт запрос: блокирует его кнопку, не экран. */
  const [busy, setBusy] = useState<number | null>(null);
  /** Массовое закрытие: галочки на карточках и «Закрыть N». */
  const selection = useSelection<number>();
  const [bulkBusy, setBulkBusy] = useState(false);

  // Гонка ответов: фильтр переключается быстрее сети, и ответ на прошлый
  // запрос, придя вторым, перезаписал бы текущий список.
  const requestId = useRef(0);

  const load = useCallback(
    async (next: Filter) => {
      const id = (requestId.current += 1);
      setState("loading");
      try {
        const page = await fetchFeedback({ status: next === "all" ? null : next });
        if (id !== requestId.current) return;
        setItems(page.items);
        setTotal(page.total);
        setState("ready");
      } catch (e) {
        if (id !== requestId.current) return;
        setError(e instanceof Error ? e.message : "Не удалось загрузить обращения.");
        setState("error");
      }
    },
    [],
  );

  useEffect(() => {
    void load(filter);
  }, [filter, load]);

  const loadMore = useCallback(async () => {
    const id = requestId.current;
    setLoadingMore(true);
    try {
      const page = await fetchFeedback({
        status: filter === "all" ? null : filter,
        offset: items.length,
      });
      if (id !== requestId.current) return;
      // Дозагрузка склеивается по id: между страницами обращение могли закрыть,
      // и та же строка приехала бы вторым экземпляром со сдвинутым offset.
      setItems((prev) => {
        const seen = new Set(prev.map((row) => row.id));
        return [...prev, ...page.items.filter((row) => !seen.has(row.id))];
      });
      setTotal(page.total);
    } catch (e) {
      toast(e instanceof Error ? e.message : "Не удалось загрузить ещё.", "error");
    } finally {
      setLoadingMore(false);
    }
  }, [filter, items.length, toast]);

  const setSelectedStatus = useCallback(
    async (next: FeedbackStatus) => {
      const ids = [...selection.selected];
      if (!ids.length) return;
      setBulkBusy(true);
      const results = await Promise.allSettled(ids.map((id) => setFeedbackStatus(id, next)));
      const updated = new Map<number, FeedbackItem>();
      results.forEach((result) => {
        if (result.status === "fulfilled") updated.set(result.value.id, result.value);
      });
      setItems((prev) => prev.map((row) => updated.get(row.id) ?? row));
      setBulkBusy(false);
      toast(
        bulkSummary(updated.size, ids.length, next === "resolved" ? "Закрыто" : "Возвращено в новые"),
        updated.size === ids.length ? "success" : "warning",
      );
      selection.clear();
      // eslint-disable-next-line react-hooks/exhaustive-deps
    },
    [selection.selected, selection.clear, toast],
  );

  const toggle = useCallback(
    async (item: FeedbackItem) => {
      const next: FeedbackStatus = item.status === "new" ? "resolved" : "new";
      setBusy(item.id);
      try {
        const updated = await setFeedbackStatus(item.id, next);
        setItems((prev) => prev.map((row) => (row.id === item.id ? updated : row)));
        toast(next === "resolved" ? "Обращение закрыто" : "Обращение вернули в новые");
      } catch (e) {
        toast(e instanceof Error ? e.message : "Не удалось изменить статус.", "error");
      } finally {
        setBusy(null);
      }
    },
    [toast],
  );

  return (
    <AdminPage
      title="Обращения из приложения"
      description="Что пользователи присылают через «Сообщить о проблеме». Ответ уходит почтой из вашего ящика."
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <SegmentedControl
          options={FILTERS}
          value={filter}
          onChange={setFilter}
          ariaLabel="Фильтр обращений"
          stretch
        />
        {state === "ready" ? (
          <p className="text-sm text-neutral-text-secondary">
            {plural(total, "обращение", "обращения", "обращений")}
          </p>
        ) : null}
      </div>

      {state === "loading" ? <Skeleton /> : null}

      {state === "error" ? (
        <div className="flex flex-col items-center gap-3 rounded-xl border border-dashed border-neutral-border bg-white px-8 py-12 text-center">
          <Icon name="cloud_off" className="text-[34px] text-neutral-text-secondary" />
          <p className="text-sm font-medium text-neutral-text">{error}</p>
          <button
            type="button"
            onClick={() => void load(filter)}
            className="inline-flex h-10 items-center gap-2 rounded-lg border border-neutral-border bg-white px-4 text-sm font-bold text-neutral-text shadow-sm transition-colors hover:bg-gray-50"
          >
            <Icon name="refresh" className="text-lg" />
            Повторить
          </button>
        </div>
      ) : null}

      {state === "ready" && items.length === 0 ? (
        <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-neutral-border bg-white px-8 py-12 text-center">
          <Icon name="inbox" className="text-[40px] text-neutral-text-secondary" />
          <p className="text-sm font-medium text-neutral-text">
            {filter === "new" ? "Новых обращений нет" : "Обращений нет"}
          </p>
          <p className="max-w-md text-sm text-neutral-text-secondary">
            Сюда попадает то, что присылают через «Сообщить о проблеме» в приложении.
          </p>
        </div>
      ) : null}

      {state === "ready" && items.length > 0 ? (
        <div className="flex flex-col gap-4">
          {items.map((item) => (
            <FeedbackCard
              key={item.id}
              item={item}
              busy={busy === item.id}
              phone={phone}
              onToggle={() => void toggle(item)}
              selected={selection.has(item.id)}
              onToggleSelect={() => selection.toggle(item.id)}
            />
          ))}

          <SelectionBar
            count={selection.selected.size}
            words={["обращение", "обращения", "обращений"]}
            busy={bulkBusy}
            onClear={selection.clear}
            onSelectAll={() => selection.selectAll(items.map((item) => item.id))}
          >
            <SelectionAction icon="check" label="Закрыть" primary disabled={bulkBusy} onClick={() => void setSelectedStatus("resolved")} />
            <SelectionAction icon="undo" label="Вернуть в новые" disabled={bulkBusy} onClick={() => void setSelectedStatus("new")} />
          </SelectionBar>

          {items.length < total ? (
            <button
              type="button"
              onClick={() => void loadMore()}
              disabled={loadingMore}
              className="mx-auto inline-flex h-11 items-center gap-2 rounded-lg border border-neutral-border bg-white px-5 text-sm font-bold text-neutral-text shadow-sm transition-colors hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-40"
            >
              {loadingMore ? "Загружаем…" : `Показать ещё ${Math.min(PAGE_SIZE, total - items.length)}`}
            </button>
          ) : null}
        </div>
      ) : null}
    </AdminPage>
  );
}

function FeedbackCard({
  item,
  busy,
  phone,
  onToggle,
  selected = false,
  onToggleSelect,
}: {
  item: FeedbackItem;
  busy: boolean;
  /** На телефоне кнопка решения стоит отдельной строкой внизу карточки. */
  phone: boolean;
  onToggle: () => void;
  selected?: boolean;
  onToggleSelect?: () => void;
}) {
  const resolved = item.status === "resolved";
  const tech = techLines(item);

  // Кнопка одна, а мест у неё два: в мета-ряду она на телефоне переносилась
  // одна на свою строку и висела справа в пустоте — читалась как часть шапки,
  // а не как решение по обращению. Внизу, во всю ширину, она стоит там, где
  // человек оказывается, дочитав текст. Дерево разное, поэтому `usePhone`,
  // а не два экземпляра под медиазапросами.
  const toggleButton = (
    <button
      type="button"
      onClick={onToggle}
      disabled={busy}
      className={`inline-flex items-center justify-center gap-2 rounded-lg text-sm font-bold shadow-sm transition-colors disabled:cursor-not-allowed disabled:opacity-40 ${
        phone ? "h-11 w-full" : "ml-auto h-10 shrink-0 px-4"
      } ${
        resolved
          ? "border border-neutral-border bg-white text-neutral-text hover:bg-gray-50"
          : "bg-primary text-white hover:bg-primary/90"
      }`}
    >
      <Icon name={resolved ? "undo" : "task_alt"} className="text-lg" />
      {resolved ? "Вернуть в новые" : "Решено"}
    </button>
  );

  return (
    <article
      className={`rounded-xl border bg-white p-4 shadow-sm transition-opacity sm:p-5 ${
        selected ? "border-primary ring-1 ring-primary" : "border-neutral-border"
      } ${busy ? "opacity-50" : ""}`}
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        {onToggleSelect ? (
          <SelectCheck
            checked={selected}
            label={selected ? `Снять выбор: обращение ${item.id}` : `Выбрать обращение ${item.id}`}
            onChange={onToggleSelect}
            className="-my-2 -ml-2"
          />
        ) : null}
        <span className="text-sm font-bold text-neutral-text">№{item.id}</span>
        <span className="text-sm text-neutral-text-secondary">
          {formatMoscow(item.created_at)}
        </span>
        <StatusBadge resolved={resolved} />
        {item.account_id === null ? (
          <span className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-xs font-bold text-amber-700">
            Без входа
          </span>
        ) : (
          <span className="inline-flex items-center gap-1 rounded-full border border-neutral-border bg-gray-50 px-2.5 py-0.5 text-xs font-bold text-neutral-text-secondary">
            Аккаунт {item.account_id}
          </span>
        )}

        {phone ? null : toggleButton}
      </div>

      <p className="mt-3 whitespace-pre-wrap break-words text-[15px] leading-relaxed text-neutral-text">
        {item.body}
      </p>

      {item.media.length > 0 ? (
        <div className="mt-4 flex flex-wrap gap-2">
          {item.media.map((photo, index) => (
            <a
              key={photo.url}
              href={photo.url}
              target="_blank"
              rel="noreferrer"
              className="group relative block overflow-hidden rounded-lg border border-neutral-border transition-opacity hover:opacity-80 active:opacity-80"
            >
              {/* Обычный img, а не next/image: файлы лежат в Object Storage,
                  чей хост в remotePatterns не заведён, а превью и так 512px. */}
              <img
                src={photo.thumbnail_url || photo.url}
                alt={`Скриншот ${index + 1}`}
                loading="lazy"
                className="h-24 w-24 object-cover sm:h-28 sm:w-28"
              />
              {/* Значок «открыть» виден на телефоне всегда: там нет наведения,
                  и без него превью не отличить от простой картинки. */}
              <span className="absolute bottom-1 right-1 flex size-6 items-center justify-center rounded-md bg-black/60 text-white md:opacity-0 md:transition-opacity md:group-hover:opacity-100">
                <Icon name="open_in_new" className="text-sm" />
              </span>
            </a>
          ))}
        </div>
      ) : null}

      {tech.length > 0 ? (
        <div className="mt-4 flex flex-wrap gap-x-4 gap-y-1.5">
          {tech.map((line) => (
            <span key={line.label} className="text-[13px] text-neutral-text-secondary">
              {line.label}: <span className="font-semibold text-neutral-text">{line.value}</span>
            </span>
          ))}
        </div>
      ) : null}

      <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-neutral-border/60 pt-3">
        {item.email ? (
          <a
            href={`mailto:${item.email}?subject=${encodeURIComponent(`Обращение №${item.id}`)}`}
            className="inline-flex h-10 max-w-full items-center gap-1.5 rounded-full border border-neutral-border bg-white px-3 text-sm font-bold text-primary md:h-auto md:rounded-none md:border-0 md:px-0 md:hover:underline"
          >
            <Icon name="mail" className="shrink-0 text-lg" />
            <span className="truncate">{item.email}</span>
          </a>
        ) : (
          <span className="inline-flex items-center gap-1.5 text-sm text-neutral-text-secondary">
            <Icon name="mail" className="text-lg" />
            Почты нет: ответить нечем
          </span>
        )}

        {item.device_id ? (
          <span
            className="max-w-full truncate font-mono text-xs text-neutral-text-secondary"
            title={item.device_id}
          >
            device_id: {item.device_id}
          </span>
        ) : null}

        {item.resolved_at ? (
          <span className="text-xs text-neutral-text-secondary">
            Закрыто {formatMoscow(item.resolved_at)}
          </span>
        ) : null}
      </div>

      {phone ? <div className="mt-3">{toggleButton}</div> : null}
    </article>
  );
}

function StatusBadge({ resolved }: { resolved: boolean }) {
  return resolved ? (
    <span className="inline-flex items-center gap-1 rounded-full border border-green-200 bg-green-50 px-2.5 py-0.5 text-xs font-bold text-green-700">
      <Icon name="check_circle" className="text-sm" />
      Решено
    </span>
  ) : (
    <span className="inline-flex items-center gap-1 rounded-full border border-blue-200 bg-blue-50 px-2.5 py-0.5 text-xs font-bold text-blue-700">
      <Icon name="fiber_new" className="text-sm" />
      Новое
    </span>
  );
}

function Skeleton() {
  return (
    <div className="flex flex-col gap-4">
      {[0, 1, 2].map((row) => (
        <div
          key={row}
          className="h-40 animate-pulse rounded-xl border border-neutral-border bg-white"
        />
      ))}
    </div>
  );
}
