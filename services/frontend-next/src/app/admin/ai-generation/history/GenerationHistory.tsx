"use client";

import { useEffect, useRef, useState } from "react";

import { Lightbox } from "@/components/expert-projects/editor/Lightbox";
import { FormSelect } from "@/components/ui/FormSelect";
import { errorText } from "@/lib/admin-ai-generation";
import { apiFetch } from "@/lib/auth-client";

const API = "/api/admin/photo-generation/jobs";
const TYPES = { redesign: "Переделка", tryon: "Примерка", text: "По тексту" } as const;
const STATUSES = {
  pending: "В очереди",
  processing: "В работе",
  completed: "Завершена",
  failed: "Ошибка",
} as const;

const STATUS_STYLES = {
  pending: "bg-slate-100 text-slate-700",
  processing: "bg-sky-50 text-sky-800",
  completed: "bg-emerald-50 text-emerald-800",
  failed: "bg-red-50 text-red-800",
};

type Job = {
  id: string;
  generation_type: keyof typeof TYPES;
  status: keyof typeof STATUSES;
  created_at: string;
  thumbnail_url: string | null;
};
type Page = { items: Job[]; next_before_id: string | null };
type Input = { role: "source" | "markup" | "reference"; url: string };
type TryonProduct = {
  product_id: number;
  name: string | null;
  image_url: string | null;
  input_index: number | null;
};
type Detail = Job & {
  mode: "interior" | "architecture" | null;
  prompt: string | null;
  prompt_submitted: boolean;
  model: string | null;
  inputs: Input[];
  inputs_complete: boolean;
  tryon_products?: TryonProduct[];
  result_url: string | null;
  result_deleted: boolean;
  error: string | null;
};

const dateFormat = new Intl.DateTimeFormat("ru-RU", {
  dateStyle: "medium",
  timeStyle: "short",
});
const actionClass =
  "rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm font-medium text-neutral-text hover:bg-gray-50 disabled:opacity-40";

function useHistoryData<T>(path: string, fallback: string) {
  const [attempt, setAttempt] = useState(0);
  const key = JSON.stringify([path, attempt]);
  const [state, setState] = useState<{ key: string; data?: T; error?: string }>();

  useEffect(() => {
    const controller = new AbortController();
    async function load(url: string) {
      try {
        const res = await apiFetch(url, { signal: controller.signal });
        if (!res?.ok) throw new Error(await errorText(res, fallback));
        const data = (await res.json()) as T;
        if (!controller.signal.aborted) setState({ key, data });
      } catch (error) {
        if (!controller.signal.aborted) {
          setState({ key, error: error instanceof Error ? error.message : fallback });
        }
      }
    }
    void load(path);
    return () => controller.abort();
  }, [path, key, fallback]);

  return {
    data: state?.key === key ? state.data : undefined,
    error: state?.key === key ? state.error : undefined,
    retry: () => setAttempt((value) => value + 1),
  };
}

export function GenerationHistory() {
  const [search, setSearch] = useState("");
  const [id, setId] = useState("");
  const [generationType, setGenerationType] = useState("");
  const [status, setStatus] = useState("");
  const [cursors, setCursors] = useState<string[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const detailRef = useRef<HTMLElement>(null);
  const cursor = cursors.at(-1);
  const params = new URLSearchParams();
  if (id) params.set("id", id);
  if (generationType) params.set("generation_type", generationType);
  if (status) params.set("status", status);
  if (cursor) params.set("before_id", cursor);
  const list = useHistoryData<Page>(params.size ? `${API}?${params}` : API, "Не удалось загрузить историю");
  const normalizedSearch = search.trim().replace(/^#\s*/, "");
  const invalidSearch = normalizedSearch !== "" && (
    !/^[1-9][0-9]{0,18}$/.test(normalizedSearch) || BigInt(normalizedSearch) > 9223372036854775807n
  );

  useEffect(() => {
    if (selectedId !== null && window.matchMedia("(max-width: 1023px)").matches) {
      detailRef.current?.focus();
    }
  }, [selectedId]);

  function resetPage() {
    setCursors([]);
    setSelectedId(null);
  }

  return (
    <div className="grid min-w-0 gap-4 lg:min-h-0 lg:flex-1 lg:grid-cols-[minmax(17rem,21rem)_minmax(0,1fr)]">
      <section
        aria-label="Список генераций"
        className={`min-w-0 flex-col rounded-2xl border border-gray-200 bg-white lg:min-h-0 lg:flex ${selectedId === null ? "flex" : "hidden"}`}
      >
        <div className="shrink-0 space-y-2 border-b border-gray-100 p-3">
          <form
            className="flex items-start gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              if (!invalidSearch) {
                setId(normalizedSearch);
                resetPage();
              }
            }}
          >
            <input
              aria-label="Номер генерации"
              aria-invalid={invalidSearch}
              type="search"
              inputMode="numeric"
              placeholder="Номер генерации"
              className="min-w-0 flex-1 rounded-lg border-gray-300 text-sm"
              value={search}
              onChange={(event) => {
                const value = event.target.value;
                setSearch(value);
                if (!value && id) {
                  setId("");
                  resetPage();
                }
              }}
            />
            <button type="submit" className={actionClass} disabled={invalidSearch}>Найти</button>
          </form>
          {invalidSearch && <p className="text-sm text-red-700">Введите номер генерации.</p>}
          <div className="grid grid-cols-2 gap-2">
            <FormSelect
              ariaLabel="Тип генерации"
              value={generationType}
              options={[{ value: "", title: "Все типы" }, ...Object.entries(TYPES).map(([value, title]) => ({ value, title }))]}
              onChange={(value) => { setGenerationType(value); resetPage(); }}
            />
            <FormSelect
              ariaLabel="Статус генерации"
              value={status}
              options={[{ value: "", title: "Все статусы" }, ...Object.entries(STATUSES).map(([value, title]) => ({ value, title }))]}
              onChange={(value) => { setStatus(value); resetPage(); }}
            />
          </div>
        </div>

        <div key={params.toString()} className="min-h-24 flex-1 lg:min-h-0 lg:overflow-y-auto lg:overscroll-contain" aria-busy={!list.data && !list.error}>
          {list.error ? (
            <LoadError error={list.error} retry={list.retry} />
          ) : !list.data ? (
            <p className="p-4 text-sm text-neutral-text-secondary" role="status">Загружаем историю…</p>
          ) : list.data.items.length === 0 ? (
            <p className="p-4 text-sm text-neutral-text-secondary">Генерации не найдены</p>
          ) : (
            <ul className="divide-y divide-gray-100">
              {list.data.items.map((job) => (
                <li key={job.id}>
                  <button
                    type="button"
                    aria-current={job.id === selectedId ? "true" : undefined}
                    className={`flex w-full items-center gap-3 px-3 py-3 text-left hover:bg-gray-50 ${job.id === selectedId ? "bg-sky-50/60" : ""}`}
                    onClick={() => setSelectedId(job.id)}
                  >
                    <div className="grid size-12 shrink-0 place-items-center overflow-hidden rounded-lg bg-gray-100" aria-hidden="true">
                      {job.thumbnail_url && <Preview src={job.thumbnail_url} className="size-full object-cover" />}
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="text-sm font-semibold text-neutral-text">#{job.id} · {TYPES[job.generation_type]}</p>
                      <time dateTime={job.created_at} className="text-xs text-neutral-text-secondary">
                        {dateFormat.format(new Date(job.created_at))}
                      </time>
                    </div>
                    <Status job={job} />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
        {(cursor !== undefined || list.data?.next_before_id != null) && (
          <nav aria-label="Страницы истории" className="flex shrink-0 justify-between gap-2 border-t border-gray-100 p-3">
            <button type="button" className={actionClass} disabled={cursor === undefined} onClick={() => {
              setSelectedId(null);
              setCursors((values) => values.slice(0, -1));
            }}>Назад</button>
            <button type="button" className={actionClass} disabled={list.data?.next_before_id == null} onClick={() => {
              const next = list.data?.next_before_id;
              if (next != null) {
                setSelectedId(null);
                setCursors((values) => [...values, next]);
              }
            }}>Далее</button>
          </nav>
        )}
      </section>

      <section
        ref={detailRef}
        tabIndex={-1}
        aria-label="Карточка генерации"
        className={`min-w-0 rounded-2xl border border-gray-200 bg-white lg:block lg:min-h-0 lg:overflow-y-auto lg:overscroll-contain ${selectedId === null ? "hidden" : ""}`}
      >
        {selectedId === null ? (
          <p className="p-6 text-sm text-neutral-text-secondary">Выберите генерацию из списка</p>
        ) : (
          <>
            <div className="border-b border-gray-100 p-3 lg:hidden">
              <button type="button" className={actionClass} onClick={() => setSelectedId(null)}>К списку</button>
            </div>
            <JobDetailLoader key={selectedId} jobId={selectedId} />
          </>
        )}
      </section>
    </div>
  );
}

function Status({ job }: { job: Job }) {
  return <span className={`rounded-md px-2 py-1 text-xs font-medium ${STATUS_STYLES[job.status]}`}>{STATUSES[job.status]}</span>;
}

function LoadError({ error, retry }: { error: string; retry: () => void }) {
  return (
    <div className="space-y-2 p-4">
      <p className="text-sm text-red-700" role="alert">{error}</p>
      <button type="button" className={actionClass} onClick={retry}>Повторить</button>
    </div>
  );
}

function JobDetailLoader({ jobId }: { jobId: string }) {
  const { data, error, retry } = useHistoryData<Detail>(
    `${API}/${jobId}`, "Не удалось загрузить генерацию",
  );
  if (error) return <LoadError error={error} retry={retry} />;
  if (data) return <JobDetail job={data} />;
  return <p className="p-6 text-sm text-neutral-text-secondary" role="status">Загружаем генерацию…</p>;
}

function JobDetail({ job }: { job: Detail }) {
  const [openImage, setOpenImage] = useState<number | null>(null);
  const [copyStatus, setCopyStatus] = useState("");
  const source = job.inputs.find((image) => image.role === "source");
  const inputImages = job.inputs.map((input) => input.url);
  const products = job.tryon_products ?? [];
  const productInputs = new Set(products.map((product) => product.input_index));
  const otherInputs = job.inputs.flatMap((input, index) =>
    input.role === "source" || productInputs.has(index) ? [] : [{ ...input, index }],
  );
  const catalogImages = products.flatMap((product) =>
    product.input_index === null && product.image_url ? [product.image_url] : [],
  );
  const images = [...inputImages, ...(job.result_url ? [job.result_url] : []), ...new Set(catalogImages)];

  async function copyPrompt() {
    if (!job.prompt) return;
    try {
      await navigator.clipboard.writeText(job.prompt);
      setCopyStatus("Промпт скопирован");
    } catch {
      setCopyStatus("Не удалось скопировать. Текст можно выделить вручную.");
    }
  }

  return (
    <article className="max-w-5xl space-y-6 p-4 sm:p-6">
      <header className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-xl font-bold text-neutral-text">Генерация #{job.id}</h2>
          <Status job={job} />
        </div>
        <div className="flex flex-wrap gap-x-3 gap-y-1 text-sm text-neutral-text-secondary">
          <span>{TYPES[job.generation_type]}{job.mode ? ` · ${job.mode === "interior" ? "Интерьер" : "Архитектура"}` : ""}</span>
          <time dateTime={job.created_at}>{dateFormat.format(new Date(job.created_at))}</time>
          <span>{job.model ?? "Модель не записана"}</span>
        </div>
        {job.error && <p className="text-sm text-red-700">{job.error}</p>}
      </header>

      {job.result_deleted ? (
        <p className="rounded-xl bg-gray-50 p-4 text-sm text-neutral-text-secondary">Результат удалён пользователем</p>
      ) : (
        <>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <PhotoTile
              label="Исходное фото"
              openLabel="Открыть исходное фото"
              url={source?.url}
              empty={job.generation_type === "text" ? "Без исходного фото" : "Исходное фото недоступно"}
              onOpen={() => source && setOpenImage(job.inputs.indexOf(source))}
            />
            <PhotoTile label="Результат" openLabel="Открыть результат" url={job.result_url} empty="Результат недоступен" onOpen={() => setOpenImage(inputImages.length)} />
          </div>
          {products.length > 0 && (
            <section aria-labelledby="tryon-products-heading" className="space-y-3">
              <h3 id="tryon-products-heading" className="font-semibold">Товары в примерке</h3>
              {catalogImages.length > 0 && (
                <p className="text-sm text-neutral-text-secondary">Фото из каталога</p>
              )}
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                {products.map((product, index) => {
                  const label = `Рамка ${index + 1} · ${product.name ?? `Товар #${product.product_id}`}`;
                  return (
                    <PhotoTile
                      key={index}
                      label={label}
                      url={product.image_url}
                      empty="Фото недоступно"
                      onOpen={() => {
                        if (product.image_url) {
                          setOpenImage(product.input_index ?? images.indexOf(product.image_url));
                        }
                      }}
                    />
                  );
                })}
              </div>
            </section>
          )}
          {otherInputs.length > 0 && (
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
              {otherInputs.map((input) => {
                const label = input.role === "markup" ? "Фото с разметкой" : `Референс в запросе №${input.index + 1}`;
                return <PhotoTile key={input.index} label={label} url={input.url} onOpen={() => setOpenImage(input.index)} />;
              })}
            </div>
          )}
          {!job.inputs_complete && (
            <p className="text-sm text-neutral-text-secondary">Точный список изображений для этой задачи не записан.</p>
          )}
        </>
      )}

      <section className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-semibold">{job.prompt_submitted ? "Промпт модели" : "Подготовленный промпт"}</h3>
          {job.prompt && <button type="button" className={actionClass} onClick={copyPrompt}>Копировать промпт</button>}
        </div>
        {copyStatus && <p role="status" className="text-sm text-neutral-text-secondary">{copyStatus}</p>}
        {job.prompt ? (
          <pre className="whitespace-pre-wrap wrap-anywhere rounded-xl bg-gray-50 p-4 font-mono text-sm leading-6">{job.prompt}</pre>
        ) : <p className="text-sm text-neutral-text-secondary">Промпт не записан</p>}
        {job.prompt && !job.prompt_submitted && (
          <p className="text-sm text-neutral-text-secondary">Отправка провайдеру не подтверждена.</p>
        )}
      </section>
      <Lightbox state={openImage === null ? null : { images, index: openImage }} onIndexChange={setOpenImage} onClose={() => setOpenImage(null)} />
    </article>
  );
}

function PhotoTile({ label, openLabel, url, empty, onOpen }: {
  label: string;
  openLabel?: string;
  url?: string | null;
  empty?: string;
  onOpen: () => void;
}) {
  return (
    <figure className="min-w-0 space-y-1.5">
      <figcaption className="text-sm font-medium text-neutral-text">{label}</figcaption>
      {url ? (
        <button type="button" aria-label={openLabel ?? `Открыть: ${label}`} className="grid aspect-[4/3] w-full cursor-zoom-in place-items-center overflow-hidden rounded-xl bg-gray-100" onClick={onOpen}>
          <Preview key={url} src={url} className="size-full object-contain" fallback="Фото недоступно" />
        </button>
      ) : <div className="grid aspect-[4/3] place-items-center rounded-xl bg-gray-100 p-3 text-center text-sm text-neutral-text-secondary">{empty}</div>}
    </figure>
  );
}

function Preview({ src, className, fallback }: { src: string; className: string; fallback?: string }) {
  const [failed, setFailed] = useState(false);
  if (failed) return fallback ? <span className="text-sm text-neutral-text-secondary">{fallback}</span> : null;
  return <img alt="" src={src} className={className} loading="lazy" decoding="async" referrerPolicy="no-referrer" onError={() => setFailed(true)} />;
}
