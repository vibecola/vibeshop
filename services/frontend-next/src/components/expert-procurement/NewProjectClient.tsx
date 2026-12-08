"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { FieldError } from "@/components/cabinet/FieldError";
import { PageColumn } from "@/components/cabinet/PageColumn";
import { useAutoGrow } from "@/components/cabinet/useAutoGrow";
import { useUnsavedGuard } from "@/components/cabinet/useUnsavedGuard";
import { useWizardStepEnter, WizardPrimary } from "@/components/cabinet/WizardChrome";
import { Icon } from "@/components/icons";
import { DateField } from "@/components/ui/DateField";
import { FormSelect } from "@/components/ui/FormSelect";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { loadCities, type City } from "@/lib/cities";
import { money, plural } from "@/lib/format";
import {
  createProject,
  parseText,
  type UploadedFile,
} from "@/lib/procurement";
import {
  detailsBody,
  detailsSummary,
  draftsFromParse,
  emptyDraft,
  EMPTY_DETAILS,
  MAX_PROJECT_FILES,
  PARSE_TEXT_MAX,
  requestInputs,
  requestsRefusal,
  uncategorized,
  type DetailsForm,
  type DraftRequest,
} from "@/lib/procurement-logic";

import { CategorySheet } from "./CategoryPicker";
import { FileBoard } from "./FileBoard";
import { DraftRequests, useDraftSplit, useRequestReview } from "./RequestBits";
import { ParseProgress, SentScreen } from "./WizardMoments";
import { BTN_LINE, BTN_PRIMARY, INPUT, LABEL, ProcPill } from "./ui";
import { boardItems, reorderEntries, useUploads } from "./useUploads";

/**
 * Новый проект в два шага. На первом дизайнер пишет своими словами, что нужно, и
 * прикладывает фото; нейросеть делит текст на заявки с категориями. На втором он
 * видит разбор, правит его и отправляет компаниям одной кнопкой.
 *
 * До отправки на сервере нет ничего, кроме файлов в хранилище: проект создаётся
 * одним запросом вместе с заявками и файлами, брошенный мастер следов не оставляет.
 */

const EXAMPLES = [
  ["Свет для гостиной", "Люстра на четыре лампы над столом и красный торшер высотой до 160 см."],
  ["Два дивана", "Два дивана шириной до 210 см в бежевой ткани. До 90 000 ₽ за каждый."],
  ["Текстиль для спальни", "Шторы блэкаут молочного цвета, высота 290 см, и шерстяной ковёр 2 × 3 м."],
] as const;

function errorText(error: unknown): string {
  return (error as Error)?.message || "Не получилось. Попробуйте ещё раз.";
}

export function NewProjectClient({
  profilePhone,
  profileCityId = "",
}: {
  /** Телефон из профиля: им поле «Ваш телефон» заполнено заранее. */
  profilePhone: string;
  /** Первый город из профиля специалиста: подставляется в поле «Город поставки» по умолчанию. */
  profileCityId?: string;
}) {
  const [step, setStep] = useState(1);
  const entered = useWizardStepEnter(step);

  const [text, setText] = useState("");
  // Текст, по которому сделан разбор: вернулись назад и ничего не меняли — правки
  // второго шага остаются, новый запрос не нужен.
  const [parsedText, setParsedText] = useState<string | null>(null);
  const [recognized, setRecognized] = useState(true);
  const [drafts, setDrafts] = useState<DraftRequest[]>([]);
  const [removed, setRemoved] = useState<{ draft: DraftRequest; index: number } | null>(null);
  const [title, setTitle] = useState("");
  const titleTouched = useRef(false);
  const nextKey = useRef(1);

  const uploads = useUploads({ limit: MAX_PROJECT_FILES, where: "в проекте" });
  const [details, setDetails] = useState<DetailsForm>(() => ({
    ...EMPTY_DETAILS,
    cityId: profileCityId,
  }));
  const [cities, setCities] = useState<City[]>([]);
  const [myPhone, setMyPhone] = useState(profilePhone);

  const [pickKey, setPickKey] = useState<number | null>(null);
  const [pickOpen, setPickOpen] = useState(false);
  const submitting = useRef(false);
  const submitKey = useRef<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [finished, setFinished] = useState(false);
  // Ответ разбора, который сейчас показывается по одной заявке (`ParseProgress`).
  const [revealing, setRevealing] = useState<DraftRequest[] | null>(null);
  // Проект создан: вместо мгновенного ухода — экран «Заявки отправлены».
  const [sentProject, setSentProject] = useState<{ id: number; reach: number | null } | null>(null);
  const confirm = useConfirm();
  const split = useDraftSplit(
    (change) => setDrafts(change),
    nextKey,
    (items) => review.remember(items),
  );
  const review = useRequestReview(drafts, setDrafts, nextKey, (items) =>
    split.remember(items),
  );
  const textRef = useAutoGrow(text, 360);

  useEffect(() => {
    void loadCities().then(setCities);
  }, []);

  // Ошибка стоит под формой и на длинном списке оказывается за краем экрана.
  const errorRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (error)
      errorRef.current?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [error]);

  const guard = useUnsavedGuard(
    !finished &&
      (text.trim().length > 0 ||
        uploads.entries.length > 0 ||
        drafts.length > 0),
  );

  function go(next: number) {
    setError(null);
    setStep(next);
    document.querySelector("main")?.scrollTo(0, 0);
  }

  async function parse() {
    const source = text.trim();
    if (!source) return;
    if (source === parsedText && drafts.length > 0) return go(2);
    setBusy(true);
    setError(null);
    let revealed = false;
    try {
      const result = await parseText(source);
      const fresh = draftsFromParse(result.requests, nextKey.current);
      setDrafts(fresh);
      setRemoved(null);
      // Разбор уже видел эти строки; не понятую при недоступной нейросети можно разобрать ещё раз.
      if (result.recognized) {
        split.remember(fresh);
        review.remember(fresh);
      }
      nextKey.current += result.requests.length;
      setRecognized(result.recognized);
      if (!titleTouched.current) setTitle(result.title);
      setParsedText(source);
      // Заявки загораются по одной (`ParseProgress`), переход к проверке — после показа.
      setRevealing(fresh);
      revealed = true;
    } catch (failure) {
      setError(errorText(failure));
    } finally {
      if (!revealed) setBusy(false);
    }
  }

  function finishReveal() {
    setRevealing(null);
    setBusy(false);
    go(2);
  }

  function patchDraft(key: number, patch: Partial<DraftRequest>) {
    setDrafts((prev) =>
      prev.map((draft) => (draft.key === key ? { ...draft, ...patch } : draft)),
    );
  }

  async function send() {
    if (submitting.current || finished || split.splitting.size) return;
    submitting.current = true;
    setBusy(true);
    try {
      if (!(await review.check())) return;
      if (uploads.failed) {
        setError("Не все файлы загрузились: повторите или уберите их");
        return;
      }
      const unknown = uncategorized(drafts);
      if (unknown.length > 0) {
        setError("Выберите категорию для каждой заявки");
        return;
      }
      setError(null);
      const optional = detailsBody(details);
      submitKey.current ??= crypto.randomUUID?.() ?? Array.from(
        crypto.getRandomValues(new Uint8Array(16)),
        (byte) => byte.toString(16).padStart(2, "0"),
      ).join("");
      const project = await createProject({
        idempotency_key: submitKey.current,
        title: title.trim() || undefined,
        source_text: parsedText || undefined,
        requests: requestInputs(drafts),
        files: uploads.entries.flatMap((entry): UploadedFile[] =>
          entry.uploaded ? [entry.uploaded] : [],
        ),
        contact_mode: "designer",
        designer_phone: myPhone.trim(),
        city_id: optional.city_id,
        budget_kopecks: optional.budget_kopecks,
        client_note: optional.client_note,
        deadline: optional.deadline,
      });
      setFinished(true);
      setSentProject({ id: project.id, reach: project.companies_count ?? null });
      document.querySelector("main")?.scrollTo(0, 0);
    } catch (failure) {
      setError(errorText(failure));
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }

  const refusal =
    requestsRefusal(drafts) ??
    (uncategorized(drafts).length ? "Выберите категорию для каждой заявки" : null) ??
    (details.cityId ? null : "Выберите город: заявки увидят компании, которые доставляют туда или по всей России") ??
    (myPhone.trim() ? null : "Укажите телефон: по нему вам позвонит компания, которую вы выберете");
  const ready = step === 1 ? text.trim().length > 0 : refusal === null;
  const picking = drafts.find((draft) => draft.key === pickKey) ?? null;
  const cityOptions = [
    { value: "", title: "Выберите город", empty: true },
    ...cities.map((city) => ({ value: String(city.id), title: city.name })),
  ];

  const stepOne = step === 1;
  const disabled = busy || review.checking || uploads.busy || split.splitting.size > 0;
  const categorizedCount = drafts.filter((draft) => draft.categoryId !== null).length;
  const optionalSummary = detailsSummary(
    details,
    null,
    money,
    new Date().getFullYear(),
  );

  return (
    <>
      <PageColumn width="wide" className="min-w-0">
        <div className="flex items-center justify-between gap-3">
          <ol
            aria-label="Этапы создания проекта"
            className="m-0 flex min-w-0 list-none items-center gap-2.5 p-0 text-xs font-bold sm:text-sm"
          >
            <li
              aria-current={stepOne ? "step" : undefined}
              className="flex items-center gap-2"
            >
              <span
                className={`flex size-6 items-center justify-center rounded-full text-xs font-extrabold transition-colors duration-base ease-out ${
                  stepOne
                    ? "bg-[#0B63E5] text-white"
                    : "bg-[#22A04B] text-white"
                }`}
              >
                {stepOne ? "1" : <Icon name="check" className="text-sm" />}
              </span>
              <span
                className={
                  stepOne ? "text-[#14171F]" : "text-[#4B5563]"
                }
              >
                Описание
              </span>
            </li>
            <li aria-hidden className="h-0.5 w-8 rounded-full bg-[#DCE3EE] sm:w-14">
              <div
                className={`h-full rounded-full bg-[#0B63E5] transition-transform duration-slow ease-settle origin-left ${
                  stepOne ? "scale-x-0" : "scale-x-100"
                }`}
              />
            </li>
            <li
              aria-current={!stepOne ? "step" : undefined}
              className="flex items-center gap-2"
            >
              <span
                className={`flex size-6 items-center justify-center rounded-full text-xs font-extrabold transition-colors duration-base ease-out ${
                  !stepOne
                    ? "bg-[#0B63E5] text-white"
                    : "bg-[#E2E6ED] text-[#4B5563]"
                }`}
              >
                2
              </span>
              <span
                className={
                  !stepOne ? "text-[#14171F]" : "text-[#4B5563]"
                }
              >
                Проверка и отправка
              </span>
            </li>
          </ol>
          <Link
            prefetch={false}
            href="/expert/procurement"
            className="flex min-h-11 shrink-0 items-center rounded-lg px-2 text-sm font-semibold text-[#4B5563] transition-colors hover:text-[#14171F]"
          >
            Отмена
          </Link>
        </div>

        <div
          key={step}
          className={`flex min-w-0 flex-col gap-4 transition-[opacity,transform] duration-slow ease-settle md:gap-5 ${
            entered
              ? "translate-y-0 opacity-100"
              : "opacity-0 motion-safe:translate-y-2"
          }`}
        >
          {sentProject !== null ? (
            <SentScreen
              drafts={drafts}
              reach={sentProject.reach}
              onOpen={() => guard.leave(`/expert/procurement/${sentProject.id}`)}
              // Мастер с чистого листа: перезагрузка проще и честнее, чем сбрасывать
              // два десятка состояний, загрузки и проверки по одному.
              onAgain={() => window.location.assign("/expert/procurement/new")}
            />
          ) : stepOne ? (
            busy ? (
              <ParseProgress source={text.trim()} result={revealing} onDone={finishReveal} />
            ) : (
              <div className="grid min-w-0 items-start gap-5 lg:grid-cols-[minmax(0,1fr)_360px]">
                <section
                  aria-labelledby="brief-heading"
                  className="min-w-0 overflow-hidden rounded-[24px] border border-[#E4E7EC] bg-white shadow-[0_1px_2px_rgba(16,24,40,0.04),0_12px_32px_rgba(16,24,40,0.06)]"
                >
                  <div className="bg-[radial-gradient(120%_140%_at_0%_0%,#EAF2FE_0%,#FFFFFF_60%)] px-5 pb-4 pt-6 sm:px-8 sm:pb-5 sm:pt-8">
                    <h1
                      id="brief-heading"
                      className="text-[28px] font-extrabold leading-[1.1] tracking-[-0.02em] text-[#14171F] sm:text-[36px]"
                    >
                      Что нужно подобрать?
                    </h1>
                    <p className="mt-2 max-w-[580px] text-[15px] leading-relaxed text-[#374151]">
                      Опишите своими словами всё, что ищете для проекта. Мы сами разобьём список на отдельные заявки и подберём категории каталога.
                    </p>
                  </div>

                  <div className="flex flex-col gap-3.5 px-5 pb-6 sm:px-8 sm:pb-7">
                    <label htmlFor="np-brief" className="sr-only">
                      Описание подбора
                    </label>
                    <textarea
                      id="np-brief"
                      ref={textRef}
                      rows={5}
                      maxLength={PARSE_TEXT_MAX}
                      value={text}
                      onChange={(event) => setText(event.target.value)}
                      onKeyDown={(event) => {
                        if (
                          (event.metaKey || event.ctrlKey) &&
                          event.key === "Enter" &&
                          ready &&
                          !disabled
                        ) {
                          event.preventDefault();
                          void parse();
                        }
                      }}
                      aria-label="Что нужно подобрать"
                      placeholder="Например: люстра на 4 лампы над столом из матовой латуни, красный торшер в гостиную высотой до 160 см и два бежевых кресла. Срок до 10 декабря, Казань."
                      className="block min-h-[168px] w-full min-w-0 resize-none rounded-[16px] border border-[#DCE3EE] bg-[#FBFCFE] px-4 py-3.5 text-base leading-[1.55] text-[#14171F] transition-colors duration-fast placeholder:text-[#8A94A3] focus:border-[#0B63E5] focus:bg-white focus:outline-none focus:ring-4 focus:ring-[#0B63E5]/12 sm:text-[17px]"
                    />

                    <div className="flex flex-wrap items-center gap-2">
                      <span className="mr-1 text-xs font-semibold text-[#4B5563]">
                        Попробуйте пример:
                      </span>
                      <div
                        aria-label="Примеры описания"
                        className="flex flex-wrap gap-1.5"
                      >
                        {EXAMPLES.map(([label, example]) => (
                          <button
                            type="button"
                            key={label}
                            onClick={() => {
                              setText(example);
                              textRef.current?.focus();
                            }}
                            className="min-h-9 rounded-[18px] border border-[#D3E3FA] bg-[#F3F8FF] px-3.5 text-[13px] font-semibold text-[#0B4FB8] transition-[scale,background-color] duration-fast ease-out hover:border-[#A9C9F5] hover:bg-[#E3EEFD] active:scale-[0.97] pointer-coarse:min-h-11"
                          >
                            {label}
                          </button>
                        ))}
                      </div>
                    </div>

                    <div className="mt-1 flex flex-wrap items-center justify-between gap-4 border-t border-[#EDF0F3] pt-3.5">
                      <span className="text-xs tabular-nums text-[#4B5563]">
                        {text.trim().length > 0
                          ? `${text.length} / ${PARSE_TEXT_MAX} · Ctrl + Enter`
                          : `${text.length} / ${PARSE_TEXT_MAX}`}
                      </span>

                      <button
                        type="button"
                        onClick={() => void parse()}
                        disabled={!ready || disabled}
                        className="ml-auto inline-flex h-[52px] min-w-0 items-center justify-center gap-2.5 rounded-[14px] bg-[#0B63E5] px-[22px] text-[15px] font-bold text-white shadow-[0_8px_20px_rgba(11,99,229,0.28)] transition-[scale,background-color] duration-fast ease-out hover:bg-[#0851BE] active:scale-[0.97] disabled:bg-[#DCE6F5] disabled:text-[#5B6B85] disabled:shadow-none max-sm:w-full"
                      >
                        <Icon
                          name={
                            uploads.busy ? "progress_activity" : "star_shine"
                          }
                          className={`text-base ${
                            uploads.busy ? "motion-safe:animate-spin" : ""
                          }`}
                        />
                        <span>
                          {uploads.busy
                            ? "Загружаем файлы…"
                            : "Разобрать описание"}
                        </span>
                        <Icon name="arrow_forward" className="text-base" />
                      </button>
                    </div>
                  </div>
                </section>

                <div className="flex min-w-0 flex-col gap-4">
                  <div className="flex flex-col gap-3.5 rounded-[20px] border border-[#E4E7EC] bg-white p-5">
                    <h2 className="text-[15px] font-bold text-[#14171F]">
                      Как это работает
                    </h2>
                    <div className="flex items-start gap-3">
                      <span className="flex size-7 shrink-0 items-center justify-center rounded-[9px] bg-[#EAF2FE] text-[13px] font-extrabold text-[#0B63E5]">
                        1
                      </span>
                      <div className="min-w-0 text-[13px] leading-snug text-[#374151]">
                        <b className="mb-0.5 block font-bold text-[#14171F]">
                          Пишете список в одном поле
                        </b>
                        Люстры, диваны, шторы, размеры и бюджет — всё подряд.
                      </div>
                    </div>
                    <div className="flex items-start gap-3">
                      <span className="flex size-7 shrink-0 items-center justify-center rounded-[9px] bg-[#EAF2FE] text-[13px] font-extrabold text-[#0B63E5]">
                        2
                      </span>
                      <div className="min-w-0 text-[13px] leading-snug text-[#374151]">
                        <b className="mb-0.5 block font-bold text-[#14171F]">
                          Проверяете заявки и категории
                        </b>
                        Каждая позиция уходит только профильным поставщикам.
                      </div>
                    </div>
                    <div className="flex items-start gap-3">
                      <span className="flex size-7 shrink-0 items-center justify-center rounded-[9px] bg-[#EAF2FE] text-[13px] font-extrabold text-[#0B63E5]">
                        3
                      </span>
                      <div className="min-w-0 text-[13px] leading-snug text-[#374151]">
                        <b className="mb-0.5 block font-bold text-[#14171F]">
                          Сравниваете предложения
                        </b>
                        Ваш телефон скрыт, пока вы сами не выберете компанию.
                      </div>
                    </div>
                  </div>

                  <section
                    className="min-w-0 rounded-[20px] border border-[#E4E7EC] bg-white p-4 sm:p-5"
                    aria-labelledby="brief-files"
                  >
                    <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
                      <h2 id="brief-files" className="text-[15px] font-bold text-[#14171F]">
                        Материалы проекта <Optional />
                      </h2>
                      <span className="text-xs text-[#4B5563]">
                        {uploads.entries.length} из {MAX_PROJECT_FILES}
                      </span>
                    </div>
                    <FileBoard
                      items={boardItems(uploads.entries)}
                      sortableKeys={uploads.entries.map((entry) => entry.key)}
                      onReorder={(keys) =>
                        uploads.setEntries((prev) => reorderEntries(prev, keys))
                      }
                      onAdd={uploads.add}
                      onRemove={uploads.remove}
                      onRetry={uploads.retry}
                      full={uploads.full}
                      error={uploads.error}
                      emptyTitle="Добавить фото или PDF"
                      emptyHint="Планировка, референсы, визуализации"
                    />
                    {uploads.entries.length > 0 && (
                      <p
                        role="status"
                        className="mt-2 text-sm text-[#4B5563]"
                      >
                        Загружено{" "}
                        {
                          uploads.entries.filter((item) => item.state === "done")
                            .length
                        }{" "}
                        из {uploads.entries.length}
                      </p>
                    )}
                  </section>
                </div>
              </div>
            )
          ) : (
            <div className="flex min-w-0 flex-col gap-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2.5">
                    <h1 className="text-[26px] font-extrabold leading-tight tracking-[-0.02em] text-[#14171F] sm:text-[32px]">
                      Проверьте заявки
                    </h1>
                    <ProcPill tone={recognized ? "blue" : "amber"}>
                      {plural(drafts.length, "заявка", "заявки", "заявок")}
                      {categorizedCount > 0 ? " · категории подобраны" : ""}
                    </ProcPill>
                  </div>
                  <p className="mt-1 text-sm text-[#374151]">
                    Мы выделили {plural(drafts.length, "заявку", "заявки", "заявок")}. Каждую увидят только компании из её категории.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => go(1)}
                  disabled={disabled}
                  className={BTN_LINE}
                >
                  <Icon name="arrow_back" className="text-base" />
                  Назад к тексту
                </button>
              </div>

              <div className="grid min-w-0 items-start gap-5 lg:grid-cols-[minmax(0,1fr)_360px]">
                <section
                  aria-labelledby="brief-requests"
                  className="flex min-w-0 flex-col gap-3"
                >
                  <h2 id="brief-requests" className="sr-only">
                    Заявки для компаний
                  </h2>

                  <div className="flex items-start gap-3 rounded-[16px] border border-[#D3E3FA] bg-[#EEF5FE] px-4 py-3.5 text-[13px] leading-snug text-[#1E3A5F]">
                    <span className="mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-lg bg-[#0B63E5] text-white">
                      <Icon name="star_shine" className="text-sm" />
                    </span>
                    <div className="min-w-0">
                      <b className="font-bold text-[#0B4FB8]">
                        Одна заявка — один тип товара.
                      </b>{" "}
                      Если в карточке осталось два разных предмета, нажмите «Разделить» — нейросеть разобьёт её на отдельные заявки.
                    </div>
                  </div>

                  {!recognized && (
                    <p className="rounded-[14px] border border-[#F0B429] bg-[#FFF4DC] px-4 py-3 text-sm font-medium text-[#7A4F01]">
                      Автоматический разбор недоступен. Проверьте текст и выберите категории вручную.
                    </p>
                  )}

                  {removed && (
                    <div
                      role="status"
                      className="flex items-center justify-between gap-3 rounded-[14px] bg-[#1F2430] px-4 py-2.5 text-[13px] text-white"
                    >
                      <span>Заявка убрана</span>
                      <button
                        type="button"
                        className="min-h-9 rounded-lg px-2 font-bold text-[#7FB3FF] hover:underline pointer-coarse:min-h-11"
                        disabled={disabled}
                        onClick={() => {
                          setDrafts((prev) => [
                            ...prev.slice(0, removed.index),
                            removed.draft,
                            ...prev.slice(removed.index),
                          ]);
                          setRemoved(null);
                        }}
                      >
                        Вернуть
                      </button>
                    </div>
                  )}

                  <DraftRequests
                    drafts={drafts}
                    splitting={split.splitting}
                    onCommit={(draft) => void split.commit(draft)}
                    onReview={(draft) => void split.commit(draft, true)}
                    disabled={disabled}
                    onText={(key, value) => patchDraft(key, { text: value })}
                    onCategory={(key) => {
                      setPickKey(key);
                      setPickOpen(true);
                    }}
                    onRemove={async (key) => {
                      const index = drafts.findIndex(
                        (draft) => draft.key === key,
                      );
                      if (index < 0) return;
                      if (
                        await confirm({
                          title: "Убрать заявку?",
                          message: drafts[index].text || "Пустая заявка",
                          confirmLabel: "Убрать",
                          cancelLabel: "Оставить",
                        })
                      ) {
                        setRemoved({ draft: drafts[index], index });
                        setDrafts((prev) =>
                          prev.filter((draft) => draft.key !== key),
                        );
                      }
                    }}
                  />

                  <button
                    type="button"
                    disabled={disabled}
                    onClick={() => {
                      const request = emptyDraft(nextKey.current++);
                      setDrafts((prev) => [...prev, request]);
                    }}
                    className="flex h-14 w-full items-center gap-2.5 rounded-[18px] border border-dashed border-[#B9CCEB] bg-[#F3F7FE] px-5 text-sm font-bold text-[#0B63E5] transition-colors hover:bg-[#E7F0FD] disabled:opacity-50"
                  >
                    <Icon name="add" className="text-lg" />
                    Добавить заявку
                  </button>

                  {review.notice && (
                    <p role="status" className="text-sm text-amber-800">
                      {review.notice}
                    </p>
                  )}
                  {(review.error || split.error) && (
                    <FieldError>{review.error || split.error}</FieldError>
                  )}

                  <div className="sticky bottom-[var(--nav-bar-space)] z-20 flex flex-wrap items-center justify-between gap-4 rounded-[20px] bg-[#14171F]/95 p-3.5 text-white shadow-[0_16px_40px_rgba(16,24,40,0.24)] backdrop-blur-md sm:pl-[22px] md:bottom-4">
                    <div className="min-w-0 flex-1">
                      <p className="text-[15px] font-bold text-white">
                        {refusal
                          ? "Заполните перед отправкой"
                          : `Готово к отправке: ${plural(drafts.length, "заявка", "заявки", "заявок")}`}
                      </p>
                      <p
                        role={refusal ? "status" : undefined}
                        className={`mt-0.5 text-[13px] leading-snug ${
                          refusal
                            ? "font-semibold text-[#FFD27D]"
                            : "text-[#C9D1DE]"
                        }`}
                      >
                        {refusal ??
                          "Компании из выбранных категорий сразу увидят заявки и начнут присылать предложения."}
                      </p>
                    </div>
                    <div className="w-full sm:w-auto sm:min-w-[230px]">
                      <WizardPrimary
                        onClick={() => void send()}
                        disabled={!ready || disabled}
                        busy={busy || review.checking}
                        label={
                          uploads.busy
                            ? "Загружаем файлы…"
                            : busy || review.checking
                              ? "Отправляем…"
                              : "Отправить компаниям"
                        }
                        icon="send"
                      />
                    </div>
                  </div>
                </section>

                <section
                  aria-labelledby="np-details"
                  className="min-w-0 space-y-4 rounded-[20px] border border-[#E4E7EC] bg-white p-4 shadow-[0_1px_2px_rgba(16,24,40,0.04)] sm:p-5"
                >
                  <h2
                    id="np-details"
                    className="text-base font-bold text-[#14171F]"
                  >
                    Детали проекта
                  </h2>
                  <div>
                    <label htmlFor="np-title" className={LABEL}>
                      Название проекта
                    </label>
                    <input
                      id="np-title"
                      maxLength={120}
                      value={title}
                      onChange={(event) => {
                        titleTouched.current = true;
                        setTitle(event.target.value);
                      }}
                      className={INPUT}
                    />
                  </div>
                  <div>
                    <span className={LABEL}>Город поставки</span>
                    <FormSelect
                      tone="filled"
                      className="min-h-11 max-md:text-base"
                      ariaLabel="Город поставки"
                      searchable
                      searchPlaceholder="Найти город"
                      value={details.cityId}
                      options={cityOptions}
                      onChange={(cityId) =>
                        setDetails((prev) => ({ ...prev, cityId }))
                      }
                    />
                    <p className="mt-1.5 text-xs leading-relaxed text-[#4B5563]">
                      Уведомления получат компании, которые доставляют в этот город или по всей России.
                    </p>
                  </div>
                  <div>
                    <label htmlFor="np-phone" className={LABEL}>
                      Ваш телефон
                    </label>
                    <input
                      id="np-phone"
                      type="tel"
                      autoComplete="tel"
                      maxLength={32}
                      value={myPhone}
                      onChange={(event) => setMyPhone(event.target.value)}
                      placeholder="+7"
                      className={INPUT}
                    />
                    <p className="mt-1.5 flex items-start gap-1.5 text-xs leading-relaxed text-[#4B5563]">
                      <Icon name="lock" className="mt-0.5 shrink-0 text-sm" />
                      Скрыт от компаний, пока вы не выберете их предложение.
                    </p>
                  </div>

                  <details className="group rounded-[14px] border border-[#EDF0F3] bg-[#F7F9FC]">
                    <summary className="flex min-h-11 cursor-pointer list-none items-center justify-between gap-2 px-3.5 py-2.5 text-left">
                      <div className="min-w-0">
                        <span className="block text-[13px] font-bold text-[#14171F]">
                          Срок, бюджет и заметка{" "}
                          <Optional />
                        </span>
                        {optionalSummary ? (
                          <span className="mt-0.5 block truncate text-xs text-[#0B4FB8]">
                            {optionalSummary}
                          </span>
                        ) : null}
                      </div>
                      <Icon
                        name="keyboard_arrow_down"
                        className="shrink-0 text-lg text-[#4B5563] transition-transform duration-fast group-open:rotate-180"
                      />
                    </summary>
                    <div className="space-y-3.5 border-t border-[#EDF0F3] px-3.5 pb-3.5 pt-3">
                      <div>
                        <label htmlFor="np-deadline" className={LABEL}>
                          Нужно к
                        </label>
                        <DateField
                          id="np-deadline"
                          tone="filled"
                          className="min-h-11 max-md:text-base"
                          clearable
                          value={details.deadline}
                          onChange={(deadline) =>
                            setDetails((prev) => ({ ...prev, deadline }))
                          }
                        />
                      </div>
                      <div>
                        <label htmlFor="np-budget" className={LABEL}>
                          Бюджет, ₽
                        </label>
                        <input
                          id="np-budget"
                          inputMode="numeric"
                          value={details.budget}
                          onChange={(event) =>
                            setDetails((prev) => ({
                              ...prev,
                              budget: event.target.value.replace(
                                /[^0-9 ]/g,
                                "",
                              ),
                            }))
                          }
                          className={INPUT}
                        />
                      </div>
                      <div>
                        <label htmlFor="np-note" className={LABEL}>
                          Заметка для себя
                        </label>
                        <textarea
                          id="np-note"
                          maxLength={500}
                          rows={2}
                          value={details.note}
                          onChange={(event) =>
                            setDetails((prev) => ({
                              ...prev,
                              note: event.target.value,
                            }))
                          }
                          className={INPUT}
                        />
                      </div>
                    </div>
                  </details>
                </section>
              </div>
            </div>
          )}
        </div>

        {error && (
          <div ref={errorRef}>
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 p-3">
              <FieldError>{error}</FieldError>
              {stepOne && (
                <button
                  type="button"
                  onClick={() => void parse()}
                  className={BTN_PRIMARY}
                >
                  Повторить разбор
                </button>
              )}
            </div>
          </div>
        )}
      </PageColumn>

      <CategorySheet
        open={pickOpen}
        onClose={() => setPickOpen(false)}
        selectedId={picking?.categoryId ?? null}
        subtitle={picking?.text.trim() || undefined}
        onPick={(category) => {
          if (pickKey !== null) {
            patchDraft(pickKey, {
              categoryId: category.id,
              categoryName: category.name,
              companiesCount: category.companies_count,
            });
          }
          setPickOpen(false);
        }}
      />
    </>
  );
}

function Optional() {
  return (
    <span className="ml-1 text-xs font-normal text-neutral-text-secondary">
      необязательно
    </span>
  );
}
