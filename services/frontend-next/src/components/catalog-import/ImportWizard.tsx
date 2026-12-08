"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import {
  applyJob,
  archiveJob,
  cancelImages,
  cancelJob,
  canCancelJob,
  canDeleteQueued,
  clampProgress,
  collectIssues,
  deleteJob,
  fetchJob,
  extensionsLabel,
  formatNumber,
  importerPresentation,
  isCancelled,
  isFailed,
  isTerminal,
  isValidateReady,
  MAX_FILE_SIZE,
  normalizeJob,
  OFFICIAL_FORMAT,
  OFFICIAL_IMPORTER,
  pluralize,
  SELECTED_REFRESH_MS,
  statusLine,
  uploadForValidation,
  userErrorText,
  type ImageFailureRow,
  type ImportFormat,
  type ImportJob,
} from "@/lib/catalog-import";

import type { ImportScope } from "@/lib/catalog-import-scope";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { usePhone } from "@/components/cabinet/usePhone";
import { Icon } from "@/components/icons/Icon";

import {
  DraftsNote,
  draftsTotal,
  FinalizeSkippedNote,
  NoCategoryNote,
  PendingCategoryNote,
} from "./ImportNotes";
import { BtnPrimary, BtnSecondary, ImpactCard, MiniStat, ProgressBar } from "./ui";

// Кадры анимаций, подложка модалки и тонкий скроллбар. Подключены здесь, а
// не страницей: до NEC-544 их тянул админский экран задач, и когда он ушёл,
// мастер остался бы без подложки. Стили нужны компоненту, а не адресу.
import "@/app/catalog-import.css";

/**
 * Модальный мастер импорта — порт визарда из db-load.js.
 *
 * Состояние живёт внутри компонента, а не в общем состоянии страницы: мастер
 * открывается заново на каждый импорт, и родитель монтирует его со свежим
 * `key`. В оригинале ту же роль играла `resetWizardState()`, которую надо было
 * не забыть позвать в шести местах — забытый вызов оставлял в новом импорте
 * файл от предыдущего.
 *
 * Мастер умеет две вещи: вести новый импорт с нуля и продолжить уже идущий
 * (`initialJobId` — клик по карточке или строке истории). Второе не «просмотр»:
 * проверенный, но не применённый файл открывается ровно на том шаге, где его
 * оставили, вместе с кнопкой подтверждения.
 */

type Phase =
  | "loading"
  | "pick"
  | "upload"
  | "uploading"
  | "queued"
  | "validating"
  | "preview"
  | "applying"
  | "finalizing"
  | "images"
  | "done"
  | "failed"
  | "cancelled";

const TITLES: Record<Phase, string> = {
  loading: "Импорт",
  pick: "Новый импорт",
  upload: "Новый импорт",
  uploading: "Новый импорт",
  queued: "Импорт идёт",
  validating: "Импорт идёт",
  preview: "Подтверждение",
  applying: "Импорт идёт",
  finalizing: "Импорт идёт",
  images: "Импорт идёт",
  done: "Готово",
  failed: "Не удалось",
  cancelled: "Отменено",
};

const MACRO_STEPS: { label: string; match: Phase[] }[] = [
  { label: "Файл", match: ["pick", "upload", "uploading"] },
  { label: "Проверка", match: ["queued", "validating"] },
  { label: "Подтверждение", match: ["preview"] },
  { label: "Обновление", match: ["applying", "finalizing"] },
  { label: "Фото", match: ["images"] },
  { label: "Готово", match: ["done", "failed"] },
];

type Props = {
  scope: ImportScope;
  importers: ImportFormat[];
  /** Открыть уже существующую задачу вместо нового импорта. */
  initialJobId?: string | null;
  onClose: () => void;
  /** Свежий снимок задачи — родитель обновляет им списки, не дожидаясь опроса. */
  onJobUpdate: (job: ImportJob) => void;
  /** Списки нужно перечитать целиком: задача создана, снята или заархивирована. */
  onJobsChanged: () => void;
  onDownloadTemplate: () => void;
};

export function ImportWizard({
  scope,
  importers,
  initialJobId,
  onClose,
  onJobUpdate,
  onJobsChanged,
  onDownloadTemplate,
}: Props) {
  const toast = useToast();
  const confirm = useConfirm();
  const phone = usePhone();

  const [phase, setPhase] = useState<Phase>(() =>
    initialJobId ? "loading" : importers.length === 1 ? "upload" : "pick",
  );
  const [importer, setImporter] = useState<string>(
    () =>
      importers.find((item) => item.slug === OFFICIAL_IMPORTER)?.slug ??
      importers[0]?.slug ??
      OFFICIAL_IMPORTER,
  );
  /*
   * Выбранный формат целиком, а не один слаг.
   *
   * По нему строится `accept` у поля выбора файла, проверка расширения и
   * подпись под кнопкой. Раньше все три знали свой список, и он разошёлся с
   * сервером в обе стороны: обещал XLS и CSV, которых приёмка не принимает, и
   * не давал выбрать .txt, который принимает.
   */
  const format =
    importers.find((item) => item.slug === importer) ?? OFFICIAL_FORMAT;
  const acceptedExtensions = format.upload_extensions;

  const [file, setFile] = useState<File | null>(null);
  const [fileName, setFileName] = useState<string | null>(null);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [job, setJob] = useState<ImportJob | null>(null);
  const [validateJobId, setValidateJobId] = useState<string | null>(null);
  const [applyJobId, setApplyJobId] = useState<string | null>(null);
  const [deleteMissing, setDeleteMissing] = useState(false);
  const [errorText, setErrorText] = useState("");
  const [dragOver, setDragOver] = useState(false);

  const fileInputRef = useRef<HTMLInputElement>(null);
  const abortRef = useRef<AbortController | null>(null);
  const uploadTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  // Галочку «удалить отсутствующие» подставляем из ответа сервера один раз:
  // дальше ей распоряжается человек, и повторный опрос не вправе её вернуть.
  const deleteMissingSeeded = useRef(false);

  // Колбэки родителя держим в ref: они пересоздаются на каждый его рендер, а
  // родитель перерисовывается каждые несколько секунд по своему опросу. В
  // зависимостях эффекта это перезапускало бы интервал (и дёргало лишний
  // запрос) при каждом тике списков.
  const onJobUpdateRef = useRef(onJobUpdate);
  onJobUpdateRef.current = onJobUpdate;
  const onJobsChangedRef = useRef(onJobsChanged);
  onJobsChangedRef.current = onJobsChanged;

  // ── Переходы по снимку задачи ───────────────────────────────

  const phaseFromValidate = useCallback((fresh: ImportJob): Phase => {
    if (isFailed(fresh)) return "failed";
    if (isCancelled(fresh)) return "cancelled";
    if (isValidateReady(fresh)) return "preview";
    return fresh.queue_position ? "queued" : "validating";
  }, []);

  const phaseFromApply = useCallback((fresh: ImportJob): Phase => {
    if (isFailed(fresh)) return "failed";
    if (isCancelled(fresh)) return "cancelled";
    if (isTerminal(fresh)) return "done";
    const images = fresh.image_tasks;
    const imagesActive =
      !!images && Number(images.total ?? 0) > 0 && Number(images.remaining ?? 1) > 0;
    const productsDone =
      clampProgress(fresh.progress) >= 100 ||
      String(fresh.step ?? "").toLowerCase() === "downloading_images";
    if (imagesActive && productsDone) return "images";
    return String(fresh.step ?? "").toLowerCase() === "finalizing" ? "finalizing" : "applying";
  }, []);

  const absorb = useCallback(
    (fresh: ImportJob, mode: "validate" | "apply") => {
      setJob(fresh);
      onJobUpdateRef.current(fresh);
      const next = mode === "apply" ? phaseFromApply(fresh) : phaseFromValidate(fresh);
      if (next === "preview" && !deleteMissingSeeded.current) {
        deleteMissingSeeded.current = true;
        setDeleteMissing(fresh.delete_missing === true);
      }
      setPhase(next);
    },
    [phaseFromApply, phaseFromValidate],
  );

  // ── Открытие существующей задачи ────────────────────────────

  useEffect(() => {
    if (!initialJobId) return;
    let alive = true;
    void (async () => {
      try {
        let fresh = await fetchJob(initialJobId);
        // Проверенный файл, у которого уже запущено применение: показывать надо
        // ту задачу, которая на самом деле идёт, а не ту, по которой кликнули.
        if (fresh.phase === "validate" && fresh.apply_job_id) {
          fresh = await fetchJob(fresh.apply_job_id);
        }
        if (!alive) return;
        setFileName(fresh.source_filename ?? null);
        if (fresh.phase === "apply") {
          setApplyJobId(fresh.job_id);
          absorb(fresh, "apply");
        } else {
          setValidateJobId(fresh.job_id);
          absorb(fresh, "validate");
        }
      } catch (error) {
        if (!alive) return;
        setErrorText(userErrorText((error as Error).message));
        setPhase("failed");
      }
    })();
    return () => {
      alive = false;
    };
  }, [initialJobId, absorb]);

  // ── Опрос текущей задачи ────────────────────────────────────

  useEffect(() => {
    const jobId = applyJobId ?? validateJobId;
    if (!jobId) return;
    const mode: "validate" | "apply" = applyJobId ? "apply" : "validate";

    let alive = true;
    let timer: ReturnType<typeof setInterval> | null = null;
    const stop = () => {
      if (timer) clearInterval(timer);
      timer = null;
    };

    const tick = async () => {
      try {
        const fresh = await fetchJob(jobId);
        if (!alive) return;
        absorb(fresh, mode);
        const finished =
          mode === "apply"
            ? isTerminal(fresh) || isFailed(fresh)
            : isValidateReady(fresh) || isFailed(fresh) || isCancelled(fresh);
        if (finished) {
          stop();
          onJobsChangedRef.current();
        }
      } catch {
        // Разрыв связи опрос не прекращает: следующий тик может пройти, а
        // выброс человека из мастера из-за одного сбоя стоил бы ему шага.
      }
    };

    timer = setInterval(() => void tick(), SELECTED_REFRESH_MS);
    void tick();
    return () => {
      alive = false;
      stop();
    };
  }, [validateJobId, applyJobId, absorb]);

  // Таймеры и незавершённая загрузка умирают вместе с мастером.
  useEffect(
    () => () => {
      if (uploadTimerRef.current) clearInterval(uploadTimerRef.current);
      abortRef.current?.abort();
    },
    [],
  );

  // ── Загрузка файла ──────────────────────────────────────────

  const stopUploadSimulation = useCallback(() => {
    if (uploadTimerRef.current) clearInterval(uploadTimerRef.current);
    uploadTimerRef.current = null;
  }, []);

  const handleFile = useCallback(
    async (picked: File) => {
      const name = picked.name.toLowerCase();
      if (!acceptedExtensions.some((ext) => name.endsWith(ext))) {
        setErrorText(
          acceptedExtensions.length
            ? `Этот формат принимает только ${extensionsLabel(acceptedExtensions)}.`
            : "Этот формат приезжает по ссылке, файлом его загрузить нельзя.",
        );
        setPhase("failed");
        return;
      }
      if (picked.size > MAX_FILE_SIZE) {
        setErrorText("Файл превышает максимальный размер 50 МБ.");
        setPhase("failed");
        return;
      }

      setFile(picked);
      setFileName(picked.name);
      setUploadProgress(0);
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      setPhase("uploading");

      // Прогресс загрузки имитируется: fetch не сообщает, сколько байт ушло, а
      // неподвижная полоса на большом файле читается как зависание. Потолок 92%
      // — чтобы «100%» появлялось только по факту ответа сервера.
      stopUploadSimulation();
      uploadTimerRef.current = setInterval(() => {
        setUploadProgress((p) => {
          const inc = p < 30 ? 6 : p < 65 ? 3 : p < 85 ? 1 : 0.25;
          return Math.min(92, p + inc);
        });
      }, 180);

      try {
        const accepted = await uploadForValidation(
          scope,
          picked,
          importer,
          controller.signal,
        );
        stopUploadSimulation();
        setUploadProgress(100);
        setValidateJobId(accepted.job_id);
        absorb(accepted, "validate");
        onJobsChangedRef.current();
      } catch (error) {
        stopUploadSimulation();
        if ((error as Error).name === "AbortError") return;
        setErrorText(userErrorText((error as Error).message) || "Не удалось загрузить файл.");
        setPhase("failed");
      }
    },
    [absorb, acceptedExtensions, importer, scope, stopUploadSimulation],
  );

  // ── Действия ────────────────────────────────────────────────

  const startApply = useCallback(async () => {
    if (!validateJobId) return;
    try {
      const accepted = await applyJob(scope.companyId, validateJobId, deleteMissing);
      setApplyJobId(accepted.job_id);
      absorb(accepted, "apply");
      onJobsChangedRef.current();
    } catch (error) {
      setErrorText(
        userErrorText((error as Error).message) || "Не удалось начать обновление каталога.",
      );
      setPhase("failed");
    }
  }, [absorb, deleteMissing, scope, validateJobId]);

  const askCancelJob = useCallback(
    async (jobId: string) => {
      const running = !!job && job.job_id === jobId && job.phase === "apply";
      const confirmed = await confirm({
        title: running ? "Остановить обновление каталога?" : "Отменить импорт?",
        message: running
          ? "Текущее обновление каталога будет прервано. Уже записанные изменения останутся, остальные товары обновлены не будут."
          : "Проверенный файл не будет применён — каталог останется без изменений.",
        confirmLabel: running ? "Остановить" : "Отменить импорт",
        cancelLabel: "Назад",
        danger: true,
      });
      if (!confirmed) return;
      try {
        await cancelJob(jobId);
        toast("Импорт отменяется…", "info");
        onJobsChangedRef.current();
        onClose();
      } catch (error) {
        toast(
          userErrorText((error as Error).message) || "Не удалось отменить импорт.",
          "error",
        );
      }
    },
    [confirm, job, onClose, toast],
  );

  const runJobAction = useCallback(
    async (action: "delete" | "archive", jobId: string) => {
      try {
        if (action === "delete") await deleteJob(jobId);
        else await archiveJob(jobId);
        onJobsChangedRef.current();
        onClose();
      } catch (error) {
        toast(
          userErrorText((error as Error).message) || "Не удалось выполнить действие.",
          "error",
        );
      }
    },
    [onClose, toast],
  );

  const stopImages = useCallback(async () => {
    if (!applyJobId) return;
    try {
      const patch = await cancelImages(applyJobId);
      const merged = normalizeJob({ ...(job ?? {}), ...patch });
      setJob(merged);
      onJobUpdateRef.current(merged);
      setPhase("done");
      onJobsChangedRef.current();
    } catch (error) {
      toast(
        userErrorText((error as Error).message) || "Не удалось остановить загрузку фото.",
        "error",
      );
    }
  }, [applyJobId, job, toast]);

  /** «Попробовать снова» — новый импорт, не выходя из мастера. */
  const restart = useCallback(() => {
    abortRef.current?.abort();
    stopUploadSimulation();
    deleteMissingSeeded.current = false;
    setFile(null);
    setFileName(null);
    setUploadProgress(0);
    setJob(null);
    setValidateJobId(null);
    setApplyJobId(null);
    setDeleteMissing(false);
    setErrorText("");
    setPhase(importers.length === 1 ? "upload" : "pick");
  }, [importers.length, stopUploadSimulation]);

  const pickFile = () => fileInputRef.current?.click();

  // ── Разметка ────────────────────────────────────────────────

  const stepIndex = Math.max(
    0,
    MACRO_STEPS.findIndex((step) => step.match.includes(phase)),
  );
  const showSteps = phase !== "loading" && phase !== "cancelled";
  const subtitle = fileName && phase !== "pick" && phase !== "upload" ? fileName : null;

  return (
    <BottomSheet
      open
      onClose={onClose}
      title={TITLES[phase]}
      subtitle={subtitle ?? undefined}
      wide
    >
      <div className="-mx-4 -my-4 flex flex-col md:-mx-6 md:-my-5">
        {showSteps && phone ? (
          // Шесть шагов с подписями на 360px не стоят и прокручиваются вбок,
          // то есть половина их не видна и не читается. Одна строка отвечает на
          // тот же вопрос: где я и сколько осталось.
          <div className="border-b border-neutral-border bg-slate-50/60 px-4 py-2.5 text-[13px] font-bold text-neutral-text">
            Шаг {stepIndex + 1} из {MACRO_STEPS.length}:{" "}
            <span className="text-primary">{MACRO_STEPS[stepIndex]?.label}</span>
          </div>
        ) : null}

        {showSteps && !phone ? (
          <div className="flex items-center gap-1 overflow-x-auto border-b border-neutral-border bg-slate-50/60 px-6 py-3">
            {MACRO_STEPS.map((step, index) => {
              const done = index < stepIndex;
              const active = index === stepIndex;
              const circle = done
                ? "bg-emerald-500 text-white"
                : active
                  ? "bg-primary text-white"
                  : "bg-slate-200 text-slate-500";
              const label = active
                ? "text-primary"
                : done
                  ? "text-emerald-600"
                  : "text-neutral-text-secondary";
              return (
                <div key={step.label} className="flex shrink-0 items-center gap-2">
                  <div className="flex shrink-0 items-center gap-2">
                    <div
                      className={`flex size-6 items-center justify-center rounded-full text-xs font-bold ${circle}`}
                    >
                      {done ? (
                        <Icon name="check" className="text-base" />
                      ) : (
                        index + 1
                      )}
                    </div>
                    <span className={`text-xs font-bold ${label}`}>{step.label}</span>
                  </div>
                  {index < MACRO_STEPS.length - 1 ? (
                    <div
                      className={`h-px min-w-[16px] flex-1 ${done ? "bg-emerald-300" : "bg-slate-200"}`}
                    />
                  ) : null}
                </div>
              );
            })}
          </div>
        ) : null}

        <div>
          {phase === "loading" ? (
            <div className="px-6 py-16 text-center text-sm text-neutral-text-secondary">
              Загрузка…
            </div>
          ) : null}

          {phase === "pick" ? (
            <PickStep
              importers={importers}
              selected={importer}
              onSelect={setImporter}
              onNext={() => setPhase("upload")}
              onCancel={onClose}
              onDownloadTemplate={onDownloadTemplate}
            />
          ) : null}

          {phase === "upload" ? (
            <UploadStep
              format={format}
              canChangeFormat={importers.length > 1}
              fileName={file?.name ?? null}
              dragOver={dragOver}
              onDragOver={setDragOver}
              onPick={pickFile}
              onFile={(picked) => void handleFile(picked)}
              onBack={() => setPhase("pick")}
              onCancel={onClose}
              onDownloadTemplate={onDownloadTemplate}
            />
          ) : null}

          {phase === "uploading" ? (
            <div className="flex flex-col gap-5 p-6">
              <div>
                <h3 className="text-xl font-bold text-neutral-text">Загружаем файл…</h3>
                <p className="mt-1 text-sm text-neutral-text-secondary">
                  Подождите пару секунд.
                </p>
              </div>
              <div className="rounded-xl border border-primary/20 bg-primary/[0.03] p-4">
                <div className="mb-3 flex items-center gap-3">
                  <div className="flex size-11 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary">
                    <Icon name="upload_file" className="text-2xl" />
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-bold text-neutral-text">
                      {file?.name ?? "catalog.xlsx"}
                    </p>
                    <p className="text-xs text-neutral-text-secondary">
                      {Math.round(uploadProgress)}% загружено
                    </p>
                  </div>
                  <span className="text-sm font-bold tabular-nums text-primary">
                    {Math.round(uploadProgress)}%
                  </span>
                </div>
                <ProgressBar value={Math.round(uploadProgress)} />
              </div>
            </div>
          ) : null}

          {phase === "queued" ? (
            <div className="flex flex-col items-center gap-5 p-6 text-center">
              <div className="flex size-20 items-center justify-center rounded-2xl bg-amber-50 text-amber-600">
                <Icon name="hourglass_top" className="text-[38px]" />
              </div>
              <div>
                <h3 className="text-xl font-bold text-neutral-text">Загрузка в очереди</h3>
                <p className="mt-1 text-sm text-neutral-text-secondary">
                  {job?.queue_position ? `Сейчас ${job.queue_position}-я в очереди. ` : ""}
                  Обычно ждать приходится <b>1–2 минуты</b>.
                </p>
              </div>
              <div className="w-full max-w-sm">
                <ProgressBar value={0} indeterminate />
              </div>
              <p className="max-w-md text-xs text-neutral-text-secondary">
                Можно закрыть это окно и вернуться позже: загрузка не пропадёт. Она
                видна на экране импорта карточкой «Идёт сейчас».
              </p>
              <div className="flex flex-wrap items-center justify-center gap-2">
                <BtnSecondary label="Свернуть" icon="close" onClick={onClose} />
                {job && canDeleteQueued(job) && job.job_id ? (
                  <BtnSecondary
                    label="Отменить загрузку"
                    icon="delete"
                    tone="danger"
                    onClick={() => void runJobAction("delete", job.job_id)}
                  />
                ) : null}
              </div>
            </div>
          ) : null}

          {phase === "validating" ? (
            <div className="flex flex-col gap-5 p-6">
              <div>
                <h3 className="text-xl font-bold text-neutral-text">Проверяем файл</h3>
                <p className="mt-1 text-sm text-neutral-text-secondary">
                  Это безопасно — каталог пока не изменится.
                </p>
              </div>
              <div className="rounded-xl border border-primary/20 bg-primary/[0.03] p-5">
                <div className="mb-3 flex items-center justify-between">
                  <p className="text-sm font-bold text-neutral-text">
                    Читаем строки и проверяем товары
                  </p>
                  <p className="text-sm font-bold tabular-nums text-primary">
                    {clampProgress(job?.progress)}%
                  </p>
                </div>
                <ProgressBar
                  value={clampProgress(job?.progress)}
                  indeterminate={job?.progress == null}
                />
                <p className="mt-3 text-xs text-neutral-text-secondary">
                  {job ? statusLine(job) : ""}
                </p>
              </div>
              <p className="text-center text-xs text-neutral-text-secondary">
                Можно закрыть окно — проверка продолжится в фоне.
              </p>
            </div>
          ) : null}

          {phase === "preview" && job ? (
            <PreviewStep
              job={job}
              productsHref={scope.productsHref}
              mappingHref={scope.mappingHref}
              deleteMissing={deleteMissing}
              onDeleteMissing={setDeleteMissing}
              onApply={() => void startApply()}
              onCancelJob={() => void askCancelJob(job.job_id)}
              onCancel={onClose}
            />
          ) : null}

          {(phase === "applying" || phase === "finalizing") && job ? (
            <div className="flex flex-col gap-5 p-6">
              <div>
                <h3 className="text-xl font-bold text-neutral-text">Обновляем каталог…</h3>
                <p className="mt-1 text-sm text-neutral-text-secondary">
                  Можно не закрывать окно: мы покажем результат. Или закройте и следите
                  за прогрессом на экране импорта, карточкой «Идёт сейчас».
                </p>
              </div>
              <div className="rounded-xl border border-primary/20 bg-primary/[0.03] p-5">
                <div className="mb-3 flex items-center justify-between">
                  <p className="text-sm font-bold text-neutral-text">
                    {String(job.step ?? "").toLowerCase() === "cleaning_orphans"
                      ? "Завершаем — убираем лишние товары"
                      : "Записываем товары в каталог"}
                  </p>
                  <p className="text-sm font-bold tabular-nums text-primary">
                    {clampProgress(job.progress)}%
                  </p>
                </div>
                <ProgressBar value={clampProgress(job.progress)} />
                <p className="mt-3 text-xs text-neutral-text-secondary">{statusLine(job)}</p>
              </div>
              <div className="grid grid-cols-3 gap-3">
                <MiniStat label="Новых" value={job.stats?.created ?? 0} accent="emerald" />
                <MiniStat label="Обновлено" value={job.stats?.updated ?? 0} accent="primary" />
                <MiniStat
                  label="Ошибки"
                  value={job.stats?.errors ?? 0}
                  accent={(job.stats?.errors ?? 0) > 0 ? "rose" : "slate"}
                />
              </div>
              {canCancelJob(job) ? (
                <div className="flex justify-end pt-1">
                  <button
                    type="button"
                    onClick={() => void askCancelJob(job.job_id)}
                    className="inline-flex items-center gap-1.5 text-sm font-bold text-rose-600 transition-colors hover:text-rose-700"
                  >
                    <Icon name="cancel" className="text-lg" />
                    Отменить обновление
                  </button>
                </div>
              ) : null}
            </div>
          ) : null}

          {phase === "images" && job ? (
            <ImagesStep job={job} onStop={() => void stopImages()} onClose={onClose} />
          ) : null}

          {phase === "done" ? (
            <DoneStep
              job={job}
              productsHref={scope.productsHref}
              mappingHref={scope.mappingHref}
              onClose={onClose}
            />
          ) : null}

          {phase === "failed" ? (
            <div className="flex flex-col gap-5 p-6">
              <div className="flex items-start gap-4">
                <div className="flex size-16 shrink-0 items-center justify-center rounded-2xl bg-rose-50 text-rose-600">
                  <Icon name="error" className="text-4xl" />
                </div>
                <div>
                  <h3 className="text-2xl font-bold text-neutral-text">Не получилось загрузить</h3>
                  <p className="mt-1 text-sm text-neutral-text-secondary">
                    Каталог не изменился — можно спокойно поправить файл и попробовать снова.
                  </p>
                </div>
              </div>
              <div className="rounded-xl border border-rose-200 bg-rose-50/60 px-4 py-3 text-sm text-rose-900">
                {errorText ||
                  userErrorText(job?.error_text) ||
                  "Файл не получилось прочитать. Убедитесь, что это XLSX из нашего шаблона."}
              </div>
              <div className="flex flex-wrap justify-between gap-2">
                <div className="flex flex-wrap gap-2">
                  {job?.job_id && !job.archived_at ? (
                    <BtnSecondary
                      label="Скрыть из списка"
                      icon="inventory_2"
                      onClick={() => void runJobAction("archive", job.job_id)}
                    />
                  ) : null}
                </div>
                <div className="ml-auto flex flex-wrap gap-2">
                  <BtnSecondary label="Закрыть" onClick={onClose} />
                  <BtnPrimary label="Попробовать снова" icon="refresh" onClick={restart} />
                </div>
              </div>
            </div>
          ) : null}

          {phase === "cancelled" ? (
            <CancelledStep
              job={job}
              productsHref={scope.productsHref}
              onArchive={(jobId) => void runJobAction("archive", jobId)}
              onRestart={restart}
              onClose={onClose}
            />
          ) : null}
        </div>
      </div>

      <input
        ref={fileInputRef}
        type="file"
        /* Ровно то, что примет выбранный формат. Собственного списка здесь
           больше нет: он и был тем местом, где .txt пропал из диалога выбора,
           хотя перетаскиванием проходил насквозь. */
        accept={acceptedExtensions.join(",")}
        className="hidden"
        aria-hidden
        onChange={(event) => {
          const picked = event.target.files?.[0];
          if (picked) void handleFile(picked);
          event.target.value = "";
        }}
      />
    </BottomSheet>
  );
}

// ─────────────────────────────────────────────────────────────
// Шаги
// ─────────────────────────────────────────────────────────────

function TemplateHint({ onDownload }: { onDownload: () => void }) {
  return (
    <div className="flex items-start gap-3 rounded-lg border border-neutral-border bg-slate-50 px-4 py-3">
      <Icon name="lightbulb" className="shrink-0 text-[22px] text-primary" />
      <div className="min-w-0 flex-1 text-sm text-neutral-text">
        <p className="font-bold">Ещё не скачали шаблон?</p>
        <p className="mt-0.5 text-neutral-text-secondary">
          Возьмите готовый XLSX-файл и заполните товарами компании.
        </p>
      </div>
      <button
        type="button"
        onClick={onDownload}
        className="ml-auto inline-flex shrink-0 items-center gap-1.5 text-sm font-bold text-primary hover:text-primary-dark"
      >
        <Icon name="download" className="text-lg" />
        Скачать шаблон
      </button>
    </div>
  );
}

function PickStep({
  importers,
  selected,
  onSelect,
  onNext,
  onCancel,
  onDownloadTemplate,
}: {
  importers: ImportFormat[];
  selected: string;
  onSelect: (slug: string) => void;
  onNext: () => void;
  onCancel: () => void;
  onDownloadTemplate: () => void;
}) {
  return (
    <div className="flex flex-col gap-5 p-6">
      <div>
        <h3 className="text-xl font-bold text-neutral-text">С чего начнём?</h3>
        <p className="mt-1 text-sm text-neutral-text-secondary">
          Выберите, в каком формате файл с товарами.
        </p>
      </div>
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        {importers.map((item) => {
          const slug = item.slug;
          const meta = importerPresentation(item);
          const active = selected === slug;
          const accentBg =
            meta.accent === "emerald"
              ? "bg-emerald-50 text-emerald-600"
              : "bg-primary/10 text-primary";
          return (
            <button
              key={slug}
              type="button"
              onClick={() => onSelect(slug)}
              className={`rounded-xl border-2 p-4 text-left transition-all ${
                active
                  ? "border-primary bg-primary/[0.03] shadow-sm"
                  : "border-neutral-border bg-white hover:border-slate-300"
              }`}
            >
              <div className="flex items-start gap-3">
                <div
                  className={`flex size-10 shrink-0 items-center justify-center rounded-lg ${accentBg}`}
                >
                  <Icon name={meta.icon} className="text-[22px]" />
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <p className="text-base font-bold text-neutral-text">{meta.title}</p>
                    {meta.recommended ? (
                      <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-emerald-700">
                        Рекомендуем
                      </span>
                    ) : null}
                  </div>
                  <p className="mt-0.5 text-xs text-neutral-text-secondary">{meta.subtitle}</p>
                  <p className="mt-2 text-sm leading-relaxed text-neutral-text">
                    {meta.description}
                  </p>
                </div>
                <div
                  className={`flex size-5 shrink-0 items-center justify-center rounded-full border-2 ${
                    active ? "border-primary bg-primary" : "border-slate-300"
                  }`}
                >
                  {active ? (
                    <Icon name="check" className="text-[14px] text-white" />
                  ) : null}
                </div>
              </div>
            </button>
          );
        })}
      </div>
      {selected === OFFICIAL_IMPORTER ? <TemplateHint onDownload={onDownloadTemplate} /> : null}
      <div className="flex justify-end gap-2 pt-2">
        <BtnSecondary label="Отмена" onClick={onCancel} />
        <BtnPrimary label="Дальше" icon="arrow_forward" disabled={!selected} onClick={onNext} />
      </div>
    </div>
  );
}

function UploadStep({
  format,
  canChangeFormat,
  fileName,
  dragOver,
  onDragOver,
  onPick,
  onFile,
  onBack,
  onCancel,
  onDownloadTemplate,
}: {
  format: ImportFormat;
  canChangeFormat: boolean;
  fileName: string | null;
  dragOver: boolean;
  onDragOver: (value: boolean) => void;
  onPick: () => void;
  onFile: (file: File) => void;
  onBack: () => void;
  onCancel: () => void;
  onDownloadTemplate: () => void;
}) {
  const meta = importerPresentation(format);
  // Формат, который приезжает только по ссылке (YML, 1С, выгрузки магазинов).
  // Диалог выбора файла для него открывать нечем: сервер отклонит любое
  // расширение. Показываем, куда идти, вместо мёртвой кнопки.
  const uploadable = format.upload_extensions.length > 0;
  return (
    <div className="flex flex-col gap-5 p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-xl font-bold text-neutral-text">
            {uploadable ? "Загрузите файл с товарами" : "Этот формат приезжает по ссылке"}
          </h3>
          <p className="mt-1 text-sm text-neutral-text-secondary">
            Формат: <b className="text-neutral-text">{meta.title}</b>
          </p>
        </div>
        {canChangeFormat ? (
          <button
            type="button"
            onClick={onBack}
            className="inline-flex items-center gap-1.5 text-sm font-bold text-primary hover:text-primary-dark"
          >
            <Icon name="arrow_back" className="text-lg" />
            Сменить формат
          </button>
        ) : null}
      </div>

      {uploadable ? (
        <div
          onClick={onPick}
          onDragEnter={(event) => {
            event.preventDefault();
            onDragOver(true);
          }}
          onDragOver={(event) => {
            event.preventDefault();
            onDragOver(true);
          }}
          onDragLeave={() => onDragOver(false)}
          onDrop={(event) => {
            event.preventDefault();
            onDragOver(false);
            const dropped = event.dataTransfer.files?.[0];
            if (dropped) onFile(dropped);
          }}
          className={`group relative flex min-h-[260px] cursor-pointer flex-col items-center justify-center gap-4 rounded-xl border-2 border-dashed px-5 py-8 text-center transition-all ${
            dragOver
              ? "border-primary bg-primary/5"
              : "border-slate-300 bg-slate-50/70 hover:border-primary/60 hover:bg-primary/[0.03]"
          }`}
        >
          <div className="flex size-16 items-center justify-center rounded-2xl bg-primary/10 text-primary transition-transform group-hover:scale-105">
            <Icon name="cloud_upload" className="text-[32px]" />
          </div>
          <div className="pointer-events-none">
            <p className="text-base font-bold text-neutral-text">Перетащите файл сюда</p>
            <p className="mt-3 inline-flex items-center justify-center rounded-lg bg-primary px-4 py-2 text-sm font-bold text-white shadow-sm group-hover:bg-primary-dark">
              Выбрать файл
            </p>
            <p className="mt-3 text-sm text-neutral-text-secondary">{meta.formats}</p>
          </div>
          {fileName ? (
            <div className="absolute bottom-3 left-1/2 flex -translate-x-1/2 items-center gap-2 rounded-lg border border-neutral-border bg-white px-3 py-1.5 text-xs shadow-sm">
              <Icon name="description" className="text-base text-primary" />
              <span className="font-bold text-neutral-text">{fileName}</span>
            </div>
          ) : null}
        </div>
      ) : (
        <div className="flex items-start gap-3 rounded-xl border border-neutral-border bg-slate-50/70 px-4 py-4">
          <Icon name="link" className="shrink-0 text-xl text-primary" />
          <div className="text-sm text-neutral-text-secondary">
            <p className="font-bold text-neutral-text">{meta.title} загружается ссылкой</p>
            <p className="mt-1">
              Файлом этот формат мы не принимаем. Закройте окно и добавьте источник:
              товары будут обновляться сами.
            </p>
          </div>
        </div>
      )}

      {uploadable && !canChangeFormat && format.slug === OFFICIAL_IMPORTER ? (
        <TemplateHint onDownload={onDownloadTemplate} />
      ) : null}

      {uploadable ? (
        <div className="flex items-start gap-3 rounded-lg border border-amber-200 bg-amber-50/60 px-4 py-3">
          <Icon name="info" className="shrink-0 text-xl text-amber-600" />
          <div className="text-sm text-amber-900">
            <p className="font-bold">Что произойдёт дальше</p>
            <p className="mt-0.5">
              После загрузки мы прочитаем файл и покажем, что изменится в каталоге.{" "}
              <b>Ничего не обновится</b>, пока вы не подтвердите.
            </p>
          </div>
        </div>
      ) : null}

      <div className="flex justify-between gap-2 pt-2">
        {canChangeFormat ? (
          <BtnSecondary label="Назад" onClick={onBack} />
        ) : (
          <BtnSecondary label="Отмена" onClick={onCancel} />
        )}
        {uploadable ? (
          <BtnPrimary label="Выбрать файл" icon="upload_file" onClick={onPick} />
        ) : null}
      </div>
    </div>
  );
}

function PreviewStep({
  job,
  productsHref,
  mappingHref,
  deleteMissing,
  onDeleteMissing,
  onApply,
  onCancelJob,
  onCancel,
}: {
  job: ImportJob;
  productsHref: string;
  mappingHref: string;
  deleteMissing: boolean;
  onDeleteMissing: (value: boolean) => void;
  onApply: () => void;
  onCancelJob: () => void;
  onCancel: () => void;
}) {
  const stats = job.stats;
  const created = stats?.created ?? 0;
  const updated = stats?.updated ?? 0;
  const toDelete = stats?.deleted ?? stats?.toDelete ?? null;
  const issues = collectIssues(stats);
  const visible = issues.slice(0, 30);
  const hidden = issues.length - visible.length;

  return (
    <div className="flex flex-col gap-5 p-6">
      <div>
        <h3 className="text-xl font-bold text-neutral-text">Готово к обновлению</h3>
        <p className="mt-1 text-sm text-neutral-text-secondary">
          {stats?.parsedRows != null ? (
            <>
              Мы прочитали <b>{formatNumber(stats.parsedRows)}</b>{" "}
              {pluralize(stats.parsedRows, ["товар", "товара", "товаров"])} в файле.{" "}
            </>
          ) : null}
          Вот что изменится в каталоге, если применить:
        </p>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <ImpactCard
          icon="add_circle"
          tone="emerald"
          label="Появятся"
          value={created}
          subtitle={pluralize(created, ["новый товар", "новых товара", "новых товаров"])}
        />
        {/* До записи сервер не знает, поменяется ли товар: здесь все, что уже
            есть в каталоге. Подпись «обновятся» обещала правку и тем, у кого
            в файле всё то же самое. */}
        <ImpactCard
          icon="autorenew"
          tone="primary"
          label="Уже в каталоге"
          value={updated}
          subtitle={`${pluralize(updated, ["товар", "товара", "товаров"])} — обновим, если изменились`}
        />
        {/* «Удалятся» без галочки — это ноль по факту, а не «неизвестно»: сервер
            ничего удалять не будет. А с галочкой прочерк означает ровно то, что
            число кандидатов не посчитано, и подставлять туда 0 нельзя. */}
        <ImpactCard
          icon="delete"
          tone={deleteMissing ? "rose" : "slate"}
          label="Удалятся"
          value={deleteMissing ? (toDelete ?? "—") : 0}
          subtitle={
            deleteMissing
              ? toDelete != null
                ? pluralize(toDelete, ["товар", "товара", "товаров"])
                : "отсутствующие"
              : "не выбрано"
          }
          dim={!deleteMissing}
        />
      </div>

      <label
        className={`flex cursor-pointer items-start gap-3 rounded-xl border-2 px-4 py-3 transition-all ${
          deleteMissing ? "border-rose-200 bg-rose-50/40" : "border-neutral-border bg-white"
        }`}
      >
        <input
          type="checkbox"
          checked={deleteMissing}
          onChange={(event) => onDeleteMissing(event.target.checked)}
          className="mt-0.5 size-5 rounded border-rose-300 text-rose-600 focus:ring-rose-500/30"
        />
        <div className="min-w-0">
          <p className="text-sm font-bold text-neutral-text">
            Удалить товары, которых нет в файле
          </p>
          <p className="mt-0.5 text-xs leading-relaxed text-neutral-text-secondary">
            Если включено — товары из каталога компании, которых нет в файле, будут удалены.
            Если выключено — старые товары останутся как есть.
          </p>
        </div>
      </label>

      {/* «Появятся 0» над выгрузкой, где все товары прочитаны, читался как
          пустой файл. Они не пропали — ждут полки, и сказать это надо здесь,
          до подтверждения. */}
      {stats?.noCategory ? <NoCategoryNote count={stats.noCategory} before /> : null}
      {stats?.pendingCategory ? (
        <PendingCategoryNote
          count={stats.pendingCategory}
          before
          mappingHref={mappingHref}
          productsHref={productsHref}
        />
      ) : null}
      {stats?.drafts && draftsTotal(stats.drafts) > 0 ? (
        <DraftsNote
          drafts={stats.drafts}
          before
          templateColumns={job.importer_slug === OFFICIAL_IMPORTER}
          productsHref={productsHref}
        />
      ) : null}

      {issues.length ? (
        <div className="overflow-hidden rounded-xl border border-neutral-border bg-slate-50/50">
          <div className="flex items-center gap-3 border-b border-neutral-border bg-white px-4 py-3">
            <Icon name="report" className="text-xl text-amber-600" />
            <p className="text-sm font-bold text-neutral-text">Замечания: {issues.length}</p>
            <span className="ml-auto text-xs text-neutral-text-secondary">
              Не помешает обновлению — проблемные строки будут пропущены.
            </span>
          </div>
          <div className="custom-scrollbar max-h-44 divide-y divide-slate-200 overflow-y-auto">
            {visible.map((issue, index) => (
              <div key={`${issue.title}-${index}`} className="px-4 py-2.5">
                <p className="break-words text-sm font-bold text-neutral-text">{issue.title}</p>
                {issue.lines.map((line, lineIndex) => (
                  <p
                    key={lineIndex}
                    className="mt-0.5 break-words text-xs text-neutral-text-secondary"
                  >
                    {line}
                  </p>
                ))}
              </div>
            ))}
            {hidden > 0 ? (
              <div className="px-4 py-2.5 text-xs font-bold text-neutral-text-secondary">
                Ещё {formatNumber(hidden)} замечаний не показано.
              </div>
            ) : null}
          </div>
        </div>
      ) : null}

      {/* Проверка могла пройти месяцы назад, а файл под ней исчезнуть: том
          пересоздали, каталог загрузок завели заново. Кнопка «Подтвердить»
          отвечала бы на это отказом уже после нажатия. Обещать действие,
          которое не может получиться, хуже, чем сказать прямо. */}
      {job.file_available === false ? (
        <div className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50 p-4">
          <Icon name="warning" className="mt-0.5 shrink-0 text-xl text-amber-600" />
          <div className="min-w-0">
            <p className="text-sm font-bold text-neutral-text">Файл не найден</p>
            <p className="mt-0.5 text-[13px] text-neutral-text-secondary">
              Числа выше остались от проверки, а сам файл у нас больше не хранится.
              Подтверждать нечего: загрузите его заново.
            </p>
          </div>
        </div>
      ) : null}

      <div className="flex flex-wrap justify-between gap-2 pt-1">
        <BtnSecondary
          label={job.file_available === false ? "Закрыть" : "Отменить импорт"}
          icon={job.file_available === false ? undefined : job.job_id ? "cancel" : undefined}
          tone={job.file_available === false ? undefined : "danger"}
          onClick={
            job.file_available === false
              ? onCancel
              : job.job_id
                ? onCancelJob
                : onCancel
          }
        />
        {job.file_available === false ? null : (
          <BtnPrimary
            label="Подтвердить и обновить каталог"
            icon="check_circle"
            onClick={onApply}
          />
        )}
      </div>
    </div>
  );
}

function ImagesStep({
  job,
  onStop,
  onClose,
}: {
  job: ImportJob;
  onStop: () => void;
  onClose: () => void;
}) {
  const images = job.image_tasks ?? {};
  const total = Number(images.total ?? 0);
  const uploaded = Number(images.uploaded ?? 0);
  const pct = total > 0 ? Math.round((uploaded / total) * 100) : 0;
  const remaining = Number(images.remaining ?? total - uploaded) || 0;
  const failed = Number(images.failed ?? 0);

  return (
    <div className="flex flex-col gap-5 p-6">
      <div className="flex items-start gap-4">
        <div className="flex size-14 shrink-0 items-center justify-center rounded-2xl bg-violet-50 text-violet-600">
          <Icon name="image" className="text-[30px]" />
        </div>
        <div>
          <h3 className="text-xl font-bold text-neutral-text">
            Каталог обновлён — теперь подгружаем фото
          </h3>
          <p className="mt-1 text-sm text-neutral-text-secondary">
            Товары уже записаны в каталог. Фото подтягиваются в фоне — окно можно закрыть.
          </p>
        </div>
      </div>
      <div className="rounded-xl border border-violet-200 bg-violet-50/40 p-5">
        <div className="mb-3 flex items-center justify-between gap-3">
          <p className="text-base font-bold text-violet-900">
            Загружено {formatNumber(uploaded)} из {formatNumber(total)}
          </p>
          <p className="text-2xl font-bold tabular-nums text-violet-900">{pct}%</p>
        </div>
        <ProgressBar value={pct} tone="violet" />
        <div className="mt-4 grid grid-cols-3 gap-3">
          <MiniStat label="Готово" value={uploaded} accent="emerald" />
          <MiniStat label="Осталось" value={remaining} accent="slate" />
          <MiniStat label="Не загрузилось" value={failed} accent="rose" />
        </div>
      </div>
      <div className="flex flex-wrap justify-between gap-2">
        <button
          type="button"
          onClick={onStop}
          className="inline-flex items-center gap-2 text-sm font-bold text-rose-600 hover:text-rose-700"
        >
          <Icon name="stop_circle" className="text-lg" />
          Остановить загрузку фото
        </button>
        <BtnPrimary label="Свернуть — следить в разделе" icon="check" onClick={onClose} />
      </div>
    </div>
  );
}

function DoneStep({
  job,
  productsHref,
  mappingHref,
  onClose,
}: {
  job: ImportJob | null;
  productsHref: string;
  mappingHref: string;
  onClose: () => void;
}) {
  const stats = job?.stats;
  const images = job?.image_tasks ?? {};
  const rowErrors = (stats?.errors ?? 0) > 0;
  const imagesFailed = Number(images.failed ?? 0);
  const imagesTotal = Number(images.total ?? 0);
  // Упавшие фото — тоже замечание: без этого экран писал «Всё прошло гладко»
  // над счётчиком «Фото 0/3», и понять, что с фото беда, было не из чего.
  const warnings = rowErrors || imagesFailed > 0;
  const pending = stats?.pendingCategory ?? 0;
  const drafts = draftsTotal(stats?.drafts);
  const created = stats?.created ?? 0;
  // Сколько существующих поменялось. У импорта до поля `changed` — как раньше.
  const changed = stats?.changed ?? stats?.updated ?? 0;
  const deleted = stats?.deleted ?? 0;
  // Товары записаны, но покупатели их не увидят: черновики и товары без
  // категории. Не ошибка, но и не «всё прошло гладко» — именно так экран
  // хвалил файл, из которого на витрину не вышло ничего.
  const hidden =
    pending > 0 ||
    drafts > 0 ||
    (stats?.noCategory ?? 0) > 0 ||
    Boolean(stats?.finalizeSkippedReason);
  // Ничего не записано только потому, что товары ждут полки: «Каталог
  // обновлён!» с салютом над нулями здесь была бы неправда.
  const onlyPending = pending > 0 && !created && !stats?.updated && !warnings;
  const onlyDeleted = deleted > 0 && !created && !(stats?.updated ?? 0);
  const nothingChanged = !created && !changed && !deleted;
  const tone = warnings ? "warn" : onlyPending || hidden ? "info" : "ok";
  return (
    <div className="flex flex-col gap-5 p-6">
      <div className="flex items-start gap-4">
        <div
          className={`flex size-16 shrink-0 items-center justify-center rounded-2xl ${
            tone === "info"
              ? "bg-sky-50 text-primary"
              : tone === "warn"
                ? "bg-amber-50 text-amber-600"
                : "bg-emerald-50 text-emerald-600"
          }`}
        >
          {onlyPending ? (
            <Icon name="category" className="text-4xl" />
          ) : tone === "ok" ? (
            <Icon name="check_circle" className="text-4xl" />
          ) : tone === "info" ? (
            <Icon name="info" className="text-4xl" />
          ) : (
            <Icon name="task_alt" className="text-4xl" />
          )}
        </div>
        <div>
          <h3 className="text-2xl font-bold text-neutral-text">
            {onlyPending
              ? "Товары в каталоге, ждут категории"
              : rowErrors
                ? "Каталог обновлён, но есть замечания"
                : warnings
                  ? "Каталог обновлён, но не все фото загрузились"
                  : onlyDeleted && hidden
                    ? "Лишние товары удалены, но не всё записалось"
                    : hidden
                      ? "Каталог обновлён, но не всё видно покупателям"
                      : nothingChanged
                        ? "Изменений нет"
                        : "Каталог обновлён!"}
          </h3>
          <p className="mt-1 text-sm text-neutral-text-secondary">
            {onlyPending
              ? "Выгрузка прочитана без ошибок. Товары записаны, покупатели увидят их после выбора категории."
              : rowErrors
                ? "Несколько строк не удалось обработать — проверьте замечания в подробностях."
                : warnings
                  ? `${formatNumber(imagesFailed)} фото из ${formatNumber(imagesTotal)} не ${pluralize(imagesFailed, ["загрузилось", "загрузились", "загрузились"])}. Товары записаны, причины ниже.`
                  : onlyDeleted && hidden
                    ? "Товары, которых нет в файле, удалены. Почему строки из файла не попали в каталог — ниже."
                    : hidden
                      ? "Выгрузка прочитана без ошибок, товары записаны. Что мешает показать их покупателям — ниже."
                      : nothingChanged
                        ? "Выгрузка прочитана без ошибок, а каталог уже совпадает с ней."
                        : created > 0
                          ? "Всё прошло гладко. Новые товары уже в каталоге компании."
                          : "Всё прошло гладко. Изменения уже в каталоге компании."}
          </p>
        </div>
      </div>
      {imagesFailed > 0 ? (
        <ImageFailuresNote failed={imagesFailed} rows={job?.image_failures ?? []} />
      ) : null}
      {stats?.finalizeSkippedReason ? (
        <FinalizeSkippedNote
          reason={stats.finalizeSkippedReason}
          blindSources={stats.finalizeBlindSources}
        />
      ) : null}
      {stats?.drafts && drafts > 0 ? (
        <DraftsNote
          drafts={stats.drafts}
          before={false}
          templateColumns={job?.importer_slug === OFFICIAL_IMPORTER}
          productsHref={productsHref}
        />
      ) : null}
      {stats?.noCategory ? <NoCategoryNote count={stats.noCategory} before={false} /> : null}
      {pending > 0 ? (
        <PendingCategoryNote
          count={pending}
          before={false}
          mappingHref={mappingHref}
          productsHref={productsHref}
        />
      ) : null}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
        <MiniStat label="Новых" value={created} accent="emerald" />
        <MiniStat label="Изменено" value={changed} accent="primary" />
        {/* Прочерк здесь честный: сервер не прислал число удалённых. */}
        <MiniStat
          label="Удалено"
          value={stats?.deleted ?? "—"}
          accent={(stats?.deleted ?? 0) > 0 ? "rose" : "slate"}
        />
        <MiniStat
          label="Ошибки"
          value={stats?.errors ?? 0}
          accent={(stats?.errors ?? 0) > 0 ? "rose" : "slate"}
        />
        <MiniStat
          label="Фото"
          value={`${formatNumber(images.uploaded ?? 0)}/${formatNumber(images.total ?? 0)}`}
          accent={imagesFailed > 0 ? "rose" : "primary"}
        />
      </div>
      <div className="flex flex-wrap justify-end gap-2 pt-2">
        <BtnSecondary label="К списку импортов" icon="list" onClick={onClose} />
        <a
          href={productsHref}
          className="inline-flex h-10 items-center justify-center gap-2 rounded-lg bg-primary px-4 text-sm font-bold text-white shadow-sm transition-all hover:bg-primary-dark active:scale-[0.98]"
        >
          <Icon name="storefront" className="text-xl" />
          К товарам компании
        </a>
      </div>
    </div>
  );
}

/**
 * Почему фото не загрузились.
 *
 * Причины приходят от сервера уже словами (`image_failures`), с примерами
 * ссылок — по ним компания найдёт строки у себя в выгрузке. Ответ старого
 * сервера причин не несёт, тогда остаётся одна строка с числом.
 */
function ImageFailuresNote({
  failed,
  rows,
}: {
  failed: number;
  rows: ImageFailureRow[];
}) {
  return (
    <div className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50 p-3.5">
      <Icon name="no_photography" className="mt-0.5 shrink-0 text-xl text-amber-600" />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-bold text-neutral-text">
          {formatNumber(failed)} фото не{" "}
          {pluralize(failed, ["загрузилось", "загрузились", "загрузились"])}
        </p>
        {rows.length > 0 ? (
          <ul className="mt-1.5 flex flex-col gap-2">
            {rows.map((row) => (
              <li key={row.code} className="text-[13px] text-neutral-text-secondary">
                <span className="font-bold text-neutral-text">{formatNumber(row.count)}</span>
                {" — "}
                {row.reason}
                {row.samples.length > 0 ? (
                  <span className="mt-0.5 block truncate text-xs">
                    Например: {row.samples.join(", ")}
                  </span>
                ) : null}
              </li>
            ))}
          </ul>
        ) : null}
        <p className="mt-2 text-[13px] text-neutral-text-secondary">
          Товар, у которого не загрузилось ни одного фото, остаётся черновиком.
          Исправьте ссылки и загрузите файл ещё раз или добавьте фото в карточке
          товара.
        </p>
      </div>
    </div>
  );
}

function CancelledStep({
  job,
  productsHref,
  onArchive,
  onRestart,
  onClose,
}: {
  job: ImportJob | null;
  productsHref: string;
  onArchive: (jobId: string) => void;
  onRestart: () => void;
  onClose: () => void;
}) {
  // Отмена на этапе применения: часть товаров могла записаться, и обещать
  // «каталог не изменился» здесь было бы неправдой. На проверке — не могла.
  const partial = String(job?.phase ?? "").toLowerCase() === "apply";
  const stats = job?.stats;
  const canArchive = !!job?.job_id && !job.archived_at;

  return (
    <div className="flex flex-col gap-5 p-6">
      <div className="flex items-start gap-4">
        {partial ? (
          <>
            <div className="flex size-16 shrink-0 items-center justify-center rounded-2xl bg-amber-50 text-amber-600">
              <Icon name="running_with_errors" className="text-4xl" />
            </div>
            <div>
              <h3 className="text-2xl font-bold text-neutral-text">Обновление прервано</h3>
              <p className="mt-1 text-sm text-neutral-text-secondary">
                Часть товаров уже могла обновиться — каталог в промежуточном состоянии.
                Проверьте товары или загрузите полный каталог заново.
              </p>
            </div>
          </>
        ) : (
          <>
            <div className="flex size-16 shrink-0 items-center justify-center rounded-2xl bg-slate-100 text-slate-500">
              <Icon name="cancel" className="text-4xl" />
            </div>
            <div>
              <h3 className="text-2xl font-bold text-neutral-text">Импорт отменён</h3>
              <p className="mt-1 text-sm text-neutral-text-secondary">
                Каталог не изменился — файл проверялся, но не применялся.
              </p>
            </div>
          </>
        )}
      </div>

      {partial ? (
        <div className="rounded-xl border border-amber-200 bg-amber-50/50 px-4 py-3">
          <p className="mb-2 text-xs font-bold uppercase tracking-wide text-amber-800">
            Успели примениться до отмены
          </p>
          <div className="grid grid-cols-3 gap-3">
            <MiniStat label="Новых" value={stats?.created ?? 0} accent="emerald" />
            <MiniStat label="Обновлено" value={stats?.updated ?? 0} accent="primary" />
            <MiniStat
              label="Удалено"
              value={stats?.deleted ?? "—"}
              accent={(stats?.deleted ?? 0) > 0 ? "rose" : "slate"}
            />
          </div>
        </div>
      ) : null}

      <div className="flex flex-wrap justify-between gap-2">
        <div className="flex flex-wrap gap-2">
          {canArchive && job ? (
            <BtnSecondary
              label="Скрыть из списка"
              icon="inventory_2"
              onClick={() => onArchive(job.job_id)}
            />
          ) : null}
        </div>
        <div className="ml-auto flex flex-wrap gap-2">
          <BtnSecondary label="Закрыть" onClick={onClose} />
          {partial ? (
            <a
              href={productsHref}
              className="inline-flex h-10 items-center justify-center gap-2 rounded-lg bg-primary px-4 text-sm font-bold text-white shadow-sm transition-all hover:bg-primary-dark active:scale-[0.98]"
            >
              <Icon name="storefront" className="text-xl" />
              К товарам компании
            </a>
          ) : (
            <BtnPrimary label="Загрузить заново" icon="refresh" onClick={onRestart} />
          )}
        </div>
      </div>
    </div>
  );
}
