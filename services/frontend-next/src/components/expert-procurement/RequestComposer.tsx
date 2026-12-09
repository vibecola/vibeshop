"use client";

import { useEffect, useRef, useState } from "react";

import { useAutoGrow } from "@/components/cabinet/useAutoGrow";
import { Icon } from "@/components/icons";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { plural, pluralWord } from "@/lib/format";
import { addRequests, parseText, type ProjectResponse } from "@/lib/procurement";
import {
  draftsFromParse,
  PARSE_TEXT_MAX,
  REQUEST_TEXT_MAX,
  requestInputs,
  requestsRefusal,
  uncategorized,
  type DraftRequest,
} from "@/lib/procurement-logic";

import { CategorySheet } from "./CategoryPicker";
import { CategoryChip, useRequestReview } from "./RequestBits";
import type { RunAction } from "./RequestSheets";

/**
 * «Добавить заявку» в проекте (AddRequest.dc.html, AddRequestResult.dc.html): текст как
 * удобно, хоть одним сообщением → нейросеть делит его на заявки по одной на товар →
 * дизайнер правит названия и категории → «Создать». Сохраняет только последняя кнопка.
 */

type Stage = "input" | "parsing" | "result";

export function RequestComposer({
  project,
  cityName,
  busy,
  run,
  onCancel,
  onCreated,
}: {
  project: ProjectResponse;
  cityName: string | null;
  busy: boolean;
  run: RunAction;
  onCancel: () => void;
  /** Заявки сохранены: id новых, чтобы экран показал их «только что добавленными». */
  onCreated: (ids: number[]) => void;
}) {
  const [stage, setStage] = useState<Stage>("input");
  const [text, setText] = useState("");
  const [drafts, setDrafts] = useState<DraftRequest[]>([]);
  const [recognized, setRecognized] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [pickKey, setPickKey] = useState<number | null>(null);
  const [pickOpen, setPickOpen] = useState(false);
  const nextKey = useRef(1);
  const ref = useAutoGrow(text, 240);
  const confirm = useConfirm();
  const review = useRequestReview(drafts, setDrafts, nextKey);

  useEffect(() => {
    if (stage === "input") ref.current?.focus();
  }, [stage, ref]);

  async function parse() {
    const source = text.trim();
    if (!source) return;
    setStage("parsing");
    setError(null);
    try {
      const result = await parseText(source);
      const fresh = draftsFromParse(result.requests, nextKey.current);
      nextKey.current += fresh.length;
      setDrafts(fresh);
      setRecognized(result.recognized);
      // Разбор и есть проверка: нетронутый список повторно не отправляем.
      if (result.recognized) review.remember(fresh);
      setStage("result");
    } catch (failure) {
      setError((failure as Error).message);
      setStage("input");
    }
  }

  function patch(key: number, change: Partial<DraftRequest>) {
    setDrafts((prev) => prev.map((draft) => (draft.key === key ? { ...draft, ...change } : draft)));
  }

  const sending = requestInputs(drafts);
  const refusal = requestsRefusal(drafts);

  async function create() {
    if (busy || review.checking || refusal) return;
    // Названия и категории правили: нейросеть проверит список ещё раз до отправки.
    if (!(await review.check())) return;
    const unknown = uncategorized(drafts);
    if (unknown.length > 0) {
      if (sending.length === 0) {
        setError("Выберите категорию: без неё заявку не увидит ни одна компания");
        return;
      }
      const skip = await confirm({
        title: `${plural(unknown.length, "заявка", "заявки", "заявок")} без категории`,
        message: `Без категории заявку не увидит ни одна компания: ${unknown
          .map((draft) => `«${draft.text.trim()}»`)
          .join(", ")}. Создать остальные или выбрать категории?`,
        confirmLabel: "Создать без них",
        cancelLabel: "Выбрать категории",
      });
      if (!skip) return;
    }
    setError(null);
    const before = new Set(project.requests.map((request) => request.id));
    let created: number[] = [];
    const ok = await run(async () => {
      const next = await addRequests(project.id, sending);
      created = next.requests.filter((request) => !before.has(request.id)).map((request) => request.id);
      return next;
    });
    if (ok) onCreated(created);
  }

  const picking = drafts.find((draft) => draft.key === pickKey) ?? null;
  const count = sending.length;

  return (
    <div className="flex flex-col gap-3 rounded-[14px] border border-[#CFDDFB] bg-[#F5F8FF] p-4 proc-rise sm:p-[18px]">
      <div className="flex items-center gap-2">
        <Icon name="star_shine" className="text-lg text-[#0B63E5]" />
        <label htmlFor="new-requests" className="text-[15px] font-semibold text-[#141821]">
          Что ещё нужно
        </label>
      </div>

      {stage === "input" ? (
        <>
          <textarea
            ref={ref}
            id="new-requests"
            rows={3}
            maxLength={PARSE_TEXT_MAX}
            value={text}
            onChange={(event) => setText(event.target.value)}
            placeholder="Например: угловой диван в гостиную, серый велюр, около 3 м. И кровать 160×200 с мягким изголовьем"
            className="w-full resize-none rounded-[10px] border border-[#D5D9E2] bg-white px-3.5 py-3 text-base leading-normal outline-none focus:border-[#0B63E5] focus:ring-2 focus:ring-[#0B63E5]/20 md:text-[15px]"
          />
          <p className="text-[13px] text-[#5E6577]">
            Пишите как удобно, хоть всё одним сообщением. Нейросеть разделит запрос на заявки по
            одной на товар и подберёт категории.
          </p>
          {error ? (
            <p role="alert" className="text-[13px] text-[#B42318]">
              {error}
            </p>
          ) : null}
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => void parse()}
              disabled={!text.trim() || busy}
              className="h-11 pointer-fine:h-10 rounded-[10px] bg-[#0B63E5] px-4 text-sm font-semibold text-white transition-colors disabled:bg-[#DCE6F5] disabled:text-[#5B6B85] md:hover:bg-[#0851BE]"
            >
              Разобрать на заявки
            </button>
            <button
              type="button"
              onClick={onCancel}
              className="h-11 pointer-fine:h-10 rounded-[10px] border border-[#D5D9E2] bg-white px-4 text-sm font-medium text-[#141821] transition-colors md:hover:bg-[#F4F5F8]"
            >
              Отмена
            </button>
          </div>
        </>
      ) : null}

      {stage === "parsing" ? (
        <>
          <p className="whitespace-pre-line rounded-[10px] border border-[#DCE3F2] bg-[#FBFCFF] px-3.5 py-3 text-[15px] leading-normal text-[#7A8193]">
            {text.trim()}
          </p>
          <p role="status" className="flex items-center gap-1 text-sm font-semibold text-[#0B3F94]">
            Нейросеть разбирает запрос
            <span className="inline-flex gap-0.5" aria-hidden>
              <span className="animate-pulse">.</span>
              <span className="animate-pulse [animation-delay:var(--duration-base)]">.</span>
              <span className="animate-pulse [animation-delay:calc(var(--duration-base)*2)]">.</span>
            </span>
          </p>
          <div aria-hidden className="grid gap-2.5 sm:grid-cols-2">
            {[0, 1].map((index) => (
              <div key={index} className="flex flex-col gap-2.5 rounded-xl border border-[#E1E6F2] bg-white p-3.5">
                <div className="h-3.5 w-3/5 animate-pulse rounded-md bg-[#E9EEF8]" />
                <div className="h-[22px] w-2/5 animate-pulse rounded-full bg-[#E9EEF8]" />
                <div className="h-3 w-4/5 animate-pulse rounded-md bg-[#E9EEF8]" />
              </div>
            ))}
          </div>
        </>
      ) : null}

      {stage === "result" ? (
        <>
          <p className="text-sm text-[#0B3F94]">
            {recognized ? (
              <>
                <b>
                  Получилось {plural(drafts.length, "заявка", "заявки", "заявок")}.
                </b>{" "}
                {drafts.length > 1
                  ? "Разные товары делают разные компании, поэтому мы разделили запрос."
                  : "Проверьте название и категорию."}
              </>
            ) : (
              <>
                <b>Не получилось разобрать автоматически.</b> Проверьте заявки и выберите категории.
              </>
            )}
          </p>
          {review.notice ? (
            <p role="status" className="text-[13px] text-[#8A5A00]">
              {review.notice}
            </p>
          ) : null}
          <ul className="m-0 grid list-none gap-2.5 p-0 [grid-template-columns:repeat(auto-fill,minmax(min(100%,260px),1fr))]">
            {drafts.map((draft, index) => (
              <DraftCard
                key={draft.key}
                index={index}
                draft={draft}
                cityName={cityName}
                disabled={busy || review.checking}
                onText={(value) => patch(draft.key, { text: value })}
                onCategory={() => {
                  setPickKey(draft.key);
                  setPickOpen(true);
                }}
                onRemove={() => setDrafts((prev) => prev.filter((item) => item.key !== draft.key))}
              />
            ))}
          </ul>
          {error || review.error || refusal ? (
            <p role="alert" className="text-[13px] text-[#B42318]">
              {error || review.error || refusal}
            </p>
          ) : null}
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void create()}
              disabled={busy || review.checking || refusal !== null}
              className="h-11 pointer-fine:h-10 rounded-[10px] bg-[#0B63E5] px-4 text-sm font-semibold text-white transition-colors disabled:bg-[#DCE6F5] disabled:text-[#5B6B85] md:hover:bg-[#0851BE]"
            >
              {review.checking
                ? "Проверяем…"
                : count > 0
                  ? `Создать ${plural(count, "заявку", "заявки", "заявок")}`
                  : "Создать"}
            </button>
            <button
              type="button"
              onClick={() => setStage("input")}
              disabled={busy || review.checking}
              className="h-11 pointer-fine:h-10 rounded-[10px] border border-[#D5D9E2] bg-white px-4 text-sm font-medium text-[#141821] transition-colors md:hover:bg-[#F4F5F8]"
            >
              Изменить текст
            </button>
            <span className="text-xs text-[#5E6577]">
              Название и категорию можно поправить: нейросеть проверит ещё раз
            </span>
          </div>
        </>
      ) : null}

      <CategorySheet
        open={pickOpen}
        onClose={() => setPickOpen(false)}
        busy={busy || review.checking}
        selectedId={picking?.categoryId ?? null}
        subtitle={picking?.text.trim() || undefined}
        onPick={(category) => {
          if (pickKey !== null) {
            patch(pickKey, {
              categoryId: category.id,
              categoryName: category.name,
              companiesCount: category.companies_count,
            });
          }
          setPickOpen(false);
        }}
      />
    </div>
  );
}

function DraftCard({
  index,
  draft,
  cityName,
  disabled,
  onText,
  onCategory,
  onRemove,
}: {
  index: number;
  draft: DraftRequest;
  cityName: string | null;
  disabled: boolean;
  onText: (value: string) => void;
  onCategory: () => void;
  onRemove: () => void;
}) {
  const ref = useAutoGrow(draft.text, 160);
  const companies = draft.companiesCount;
  return (
    <li
      className="flex flex-col gap-2.5 rounded-xl border border-[#DCE3F2] bg-white p-3.5 proc-rise"
      style={{ animationDelay: `calc(var(--duration-fast) * ${index})` }}
    >
      <div className="flex items-start gap-2">
        <span className="mt-0.5 flex size-[22px] shrink-0 items-center justify-center rounded-full bg-[#EAF2FE] text-xs font-bold text-[#0B3F94]">
          {index + 1}
        </span>
        <textarea
          ref={ref}
          rows={1}
          aria-label={`Заявка ${index + 1}`}
          maxLength={REQUEST_TEXT_MAX}
          value={draft.text}
          disabled={disabled}
          onChange={(event) => onText(event.target.value)}
          className="min-w-0 flex-1 resize-none border-0 border-b border-dashed border-[#C9D0DD] bg-transparent px-0 py-0.5 text-[15px] font-semibold leading-snug text-[#141821] outline-none focus:border-[#0B63E5] focus:ring-0 max-md:text-base"
        />
        <button
          type="button"
          onClick={onRemove}
          disabled={disabled}
          aria-label={`Убрать заявку ${index + 1}`}
          className="-my-1.5 -mr-1.5 flex size-10 shrink-0 items-center justify-center rounded-md pointer-fine:m-0 pointer-fine:size-7 text-[#7A8193] transition-colors md:hover:bg-[#F1F3F6]"
        >
          <Icon name="close" className="text-sm" />
        </button>
      </div>
      <div className="flex flex-wrap items-center gap-1.5">
        <CategoryChip
          state={draft.categoryId === null ? "missing" : "set"}
          name={draft.categoryName}
          onClick={onCategory}
          disabled={disabled}
          wrap
        />
        {draft.categoryId !== null && companies !== null ? (
          companies > 0 ? (
            <span className="rounded-full bg-[#E5F5EA] px-2 py-1 text-xs text-[#17663A]">
              {companies} {pluralWord(companies, "компания", "компании", "компаний")}
              {cityName ? ` в городе ${cityName}` : ""}
            </span>
          ) : (
            <span className="rounded-full bg-[#FFF3E6] px-2 py-1 text-xs text-[#8A3A08]">
              Компаний пока нет
            </span>
          )
        ) : null}
      </div>
    </li>
  );
}
