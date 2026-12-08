"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { AdminPage } from "@/components/admin/AdminPage";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import { num } from "@/lib/format";
import {
  collectionLabel,
  fetchReindexStatus,
  REINDEX_COLLECTIONS,
  setupCollections,
  startReindex,
  timeLabel,
  type ReindexCollectionProgress,
  type ReindexJobStatus,
} from "@/lib/typesense-reindex";
import { AdminSkeleton } from "@/components/admin/States";

/**
 * Пульт переиндексации Typesense.
 *
 * Список коллекций на экране один, а не два: та же строка, где стоит флажок,
 * показывает и ход работы по этой коллекции. Двумя списками одни и те же семь
 * названий разъехались бы на первой правке, а человеку пришлось бы сверять
 * глазами, какая строка про какую коллекцию.
 *
 * Ход забирается опросом раз в две секунды и только пока работа идёт: сервер
 * держит её в памяти процесса и отвечает мгновенно, но спрашивать «ну что там»
 * у законченной работы незачем.
 */

const POLL_MS = 2000;

type State = "loading" | "ready" | "error";

export function ReindexClient() {
  const toast = useToast();
  const confirm = useConfirm();

  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [job, setJob] = useState<ReindexJobStatus | null>(null);
  const [state, setState] = useState<State>("loading");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const alive = useRef(true);

  /**
   * Опрос состояния. Цепочка `setTimeout`, а не `setInterval`: следующий
   * вопрос задаётся после ответа на предыдущий, поэтому запросы не копятся,
   * если сервер отвечает медленнее, чем тикает интервал.
   */
  const poll = useCallback(async () => {
    try {
      const next = await fetchReindexStatus();
      if (!alive.current) return;
      setJob(next);
      setState("ready");
      if (next.status === "running") {
        timer.current = setTimeout(() => void poll(), POLL_MS);
      }
    } catch (e) {
      if (!alive.current) return;
      setError(e instanceof Error ? e.message : "Не удалось узнать состояние.");
      setState("error");
    }
  }, []);

  useEffect(() => {
    alive.current = true;
    void poll();
    return () => {
      alive.current = false;
      if (timer.current) clearTimeout(timer.current);
    };
  }, [poll]);

  const running = job?.status === "running";

  const toggle = (name: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(name)) next.delete(name);
      else next.add(name);
      return next;
    });
  };

  const selectAll = () => setSelected(new Set(REINDEX_COLLECTIONS.map((c) => c.name)));
  const selectNone = () => setSelected(new Set());

  const names = REINDEX_COLLECTIONS.filter((c) => selected.has(c.name)).map((c) => c.name);

  const run = useCallback(
    async (collections: string[]) => {
      setBusy(true);
      try {
        const started = await startReindex(collections);
        setJob(started);
        if (timer.current) clearTimeout(timer.current);
        timer.current = setTimeout(() => void poll(), POLL_MS);
      } catch (e) {
        // 409 означает, что работа уже идёт: показываем её, а не отказ.
        const message = e instanceof Error ? e.message : "Не удалось запустить.";
        toast(message, "error");
        void poll();
      } finally {
        setBusy(false);
      }
    },
    [poll, toast],
  );

  const onStart = () => {
    if (names.length === 0) return;
    void run(names);
  };

  /**
   * Пересоздание коллекций: удалить и завести заново по схеме. Документы при
   * этом пропадают все, поэтому спрашиваем подтверждение и сразу предлагаем
   * переиндексацию: коллекция без документов это пустой поиск на сайте.
   */
  const onRecreate = async () => {
    if (names.length === 0) return;
    const labels = names.map(collectionLabel).join(", ");
    const ok = await confirm({
      title: "Пересоздать коллекции?",
      message:
        `Будут удалены и заведены заново: ${labels}. ` +
        "Все документы в них пропадут, поиск по ним перестанет отвечать. " +
        "Дальше нужна переиндексация, она вернёт данные из базы.",
      confirmLabel: "Пересоздать",
      danger: true,
      icon: "delete_forever",
    });
    if (!ok) return;

    setBusy(true);
    try {
      const result = await setupCollections(names);
      if (result.total_errors > 0) {
        const broken = result.results.filter((r) => !r.success);
        toast(
          `Не удалось пересоздать: ${broken.map((r) => collectionLabel(r.collection)).join(", ")}`,
          "error",
        );
      } else {
        toast("Коллекции пересозданы. Теперь их надо наполнить.");
      }
    } catch (e) {
      toast(e instanceof Error ? e.message : "Не удалось пересоздать.", "error");
      setBusy(false);
      return;
    }
    setBusy(false);

    const startNow = await confirm({
      title: "Переиндексировать сейчас?",
      message: `Пересозданные коллекции пусты. Наполнить их из базы: ${labels}.`,
      confirmLabel: "Переиндексировать",
    });
    if (startNow) void run(names);
  };

  if (state === "loading") {
    return (
      <AdminPage title="Переиндексация Typesense">
        <AdminSkeleton rows={5} />
      </AdminPage>
    );
  }

  return (
    <AdminPage
      title="Переиндексация Typesense"
      description="Собирает поисковый индекс заново из базы. Нужна после того, как в схему добавили поле, или когда индекс разошёлся с базой."
    >
      {state === "error" ? (
        <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">
          {error}
        </div>
      ) : null}

      <JobSummary job={job} />

      <div className="flex flex-col gap-4 rounded-xl border border-neutral-border bg-white p-4 shadow-sm sm:p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-bold text-neutral-text">Что пересобрать</h2>
            <p className="mt-0.5 text-sm text-neutral-text-secondary">
              Коллекции идут по очереди, одна за другой.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={selectAll}
              className="h-10 rounded-lg border border-neutral-border px-3 text-sm font-medium text-neutral-text transition-colors hover:bg-gray-50 md:h-auto md:py-1.5"
            >
              Выбрать все
            </button>
            <button
              type="button"
              onClick={selectNone}
              disabled={selected.size === 0}
              className="h-10 rounded-lg border border-neutral-border px-3 text-sm font-medium text-neutral-text transition-colors hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-40 md:h-auto md:py-1.5"
            >
              Снять
            </button>
          </div>
        </div>

        <ul className="flex flex-col divide-y divide-neutral-border/70">
          {REINDEX_COLLECTIONS.map((collection) => (
            <CollectionRow
              key={collection.name}
              label={collection.label}
              hint={collection.hint}
              checked={selected.has(collection.name)}
              onToggle={() => toggle(collection.name)}
              progress={job?.collections.find((c) => c.collection === collection.name) ?? null}
            />
          ))}
        </ul>

        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            onClick={onStart}
            disabled={busy || running || selected.size === 0}
            className="inline-flex h-11 shrink-0 items-center justify-center gap-2 rounded-lg bg-primary px-5 text-sm font-bold text-white shadow-sm transition-colors hover:bg-primary/90 disabled:cursor-not-allowed disabled:opacity-40"
          >
            {running ? "Идёт переиндексация" : "Переиндексировать"}
          </button>
          <span className="text-sm text-neutral-text-secondary">
            {running
              ? "Дождитесь конца: вторая работа поверх этой не запустится."
              : `Выбрано: ${selected.size} из ${REINDEX_COLLECTIONS.length}`}
          </span>
        </div>
      </div>

      <div className="flex flex-col gap-3 rounded-xl border border-red-200 bg-white p-4 shadow-sm sm:p-5">
        <div>
          <h2 className="text-base font-bold text-neutral-text">Пересоздать коллекции</h2>
          <p className="mt-0.5 text-sm text-neutral-text-secondary">
            Удаляет коллекцию и заводит заново по схеме. Нужно, когда изменилось само устройство
            полей, а не их содержимое. Документы при этом пропадают все, и следом обязательна
            переиндексация.
          </p>
        </div>
        <div>
          <button
            type="button"
            onClick={() => void onRecreate()}
            disabled={busy || running || selected.size === 0}
            className="inline-flex h-11 items-center justify-center gap-2 rounded-lg border border-red-300 px-5 text-sm font-bold text-red-700 transition-colors hover:bg-red-50 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Пересоздать выбранные
          </button>
        </div>
      </div>
    </AdminPage>
  );
}

/** Шапка с итогом последней работы. До первого запуска её нет вовсе. */
function JobSummary({ job }: { job: ReindexJobStatus | null }) {
  if (!job || job.status === "idle") return null;

  const started = timeLabel(job.started_at);
  const finished = timeLabel(job.finished_at);

  if (job.status === "running") {
    return (
      <div className="rounded-xl border border-blue-200 bg-blue-50 px-4 py-3 text-sm text-blue-900">
        Переиндексация идёт с {started}
        {job.started_by ? `, запустил ${job.started_by}` : ""}.
      </div>
    );
  }

  if (job.status === "failed") {
    return (
      <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
        Работа сорвалась в {finished}. Подробности в строках ниже и в логах api-server.
      </div>
    );
  }

  const errors = job.total_errors;
  return (
    <div className="rounded-xl border border-green-200 bg-green-50 px-4 py-3 text-sm text-green-900">
      Готово в {finished}: {num(job.total_indexed)} документов
      {errors > 0 ? `, с ошибками: ${num(errors)}` : ", без ошибок"}.
    </div>
  );
}

/**
 * Строка коллекции: выбор и ход в одном месте.
 *
 * «Всего» приходит с сервера как `null`, пока выборка из базы не сделана. Ноль
 * здесь означал бы «индексировать нечего», поэтому до первого числа строка
 * говорит «считаем», а не «0 из 0».
 */
function CollectionRow({
  label,
  hint,
  checked,
  onToggle,
  progress,
}: {
  label: string;
  hint: string;
  checked: boolean;
  onToggle: () => void;
  progress: ReindexCollectionProgress | null;
}) {
  const percent =
    progress && progress.total !== null && progress.total > 0
      ? Math.min(100, Math.round((progress.done / progress.total) * 100))
      : null;

  return (
    <li className="py-3">
      <label className="flex cursor-pointer items-start gap-3">
        <input
          type="checkbox"
          checked={checked}
          onChange={onToggle}
          className="mt-0.5 size-4 shrink-0 rounded border-gray-300 text-primary focus:ring-primary"
        />
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
            <span className="text-sm font-bold text-neutral-text">{label}</span>
            {progress ? <ProgressText progress={progress} /> : null}
          </span>
          <span className="mt-0.5 block text-sm text-neutral-text-secondary">{hint}</span>
          {percent !== null && progress?.status === "running" ? (
            <span className="mt-2 block h-1 w-full overflow-hidden rounded-full bg-gray-100">
              <span
                className="block h-full rounded-full bg-primary transition-all"
                style={{ width: `${percent}%` }}
              />
            </span>
          ) : null}
        </span>
      </label>
    </li>
  );
}

function ProgressText({ progress }: { progress: ReindexCollectionProgress }) {
  if (progress.status === "pending") {
    return <span className="text-sm text-neutral-text-secondary">В очереди</span>;
  }
  if (progress.status === "failed") {
    return (
      <span className="text-sm font-medium text-red-700">
        {progress.error || "Ошибка"}
      </span>
    );
  }
  if (progress.status === "running") {
    return (
      <span className="text-sm text-neutral-text-secondary">
        {progress.total === null
          ? "Считаем, сколько всего"
          : `${num(progress.done)} из ${num(progress.total)}`}
      </span>
    );
  }
  return (
    <span className="text-sm font-medium text-green-700">
      Готово: {num(progress.indexed)}
      {progress.errors > 0 ? `, ошибок ${num(progress.errors)}` : ""}
    </span>
  );
}
