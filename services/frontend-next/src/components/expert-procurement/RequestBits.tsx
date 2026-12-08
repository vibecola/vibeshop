"use client";

import { useEffect, useRef, useState } from "react";

import { useAutoGrow } from "@/components/cabinet/useAutoGrow";
import { Icon } from "@/components/icons";
import { plural } from "@/lib/format";
import { motionMs } from "@/lib/motion";
import { parseText, reviewRequests } from "@/lib/procurement";
import {
  reviewedDrafts,
  reviewFingerprint,
  REQUEST_TEXT_MAX,
  type DraftRequest,
} from "@/lib/procurement-logic";

import { INPUT } from "./ui";

/**
 * Чип категории заявки. `set` — категория есть; `pending` — её подбирает
 * нейросеть; `missing` — не подобрала, и без неё заявку не видит ни одна
 * компания, поэтому цвет предупреждения; `optional` — заявка ещё не отправлена,
 * категорию подберут после.
 */
export type ChipState = "set" | "pending" | "missing" | "optional";

const CHIP_TONE: Record<ChipState, string> = {
  set: "border border-[#E4E7EC] bg-[#F7F9FC] text-[#14171F]",
  pending: "border border-[#E4E7EC] bg-[#F7F9FC] text-[#4B5563]",
  missing: "border border-[#F0B429] bg-[#FFF4DC] font-bold text-[#8A5A00]",
  optional: "border border-dashed border-[#B9CCEB] bg-[#F3F7FE] text-[#0B63E5]",
};

export function CategoryChip({
  state,
  name,
  onClick,
  disabled = false,
  wrap = false,
}: {
  state: ChipState;
  name: string | null;
  /** Без обработчика чип только показывает категорию (закрытый проект). */
  onClick?: () => void;
  disabled?: boolean;
  /** Длинное название переносится, а не обрезается: в узкой колонке справа от текста. */
  wrap?: boolean;
}) {
  const label =
    state === "set"
      ? name
      : state === "pending"
        ? "Подбираем категорию…"
        : "Выбрать категорию";
  const pill = (
    <span
      className={`inline-flex min-w-0 max-w-full items-center gap-1.5 px-3 text-[13px] font-semibold ${wrap ? "min-h-8 rounded-[10px] py-1 text-left leading-tight" : "h-8 rounded-[10px]"} ${CHIP_TONE[state]}`}
    >
      {state === "pending" ? (
        <Icon
          name="progress_activity"
          className="shrink-0 animate-spin text-sm text-[#0B63E5]"
        />
      ) : null}
      {state === "missing" ? (
        <Icon name="warning" className="shrink-0 text-sm text-amber-500" />
      ) : null}
      <span className={wrap ? "min-w-0 break-words" : "truncate"}>{label}</span>
      {onClick ? (
        <Icon
          name="keyboard_arrow_down"
          className="-mr-1 shrink-0 text-base opacity-60"
        />
      ) : null}
    </span>
  );
  if (!onClick) return pill;
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-label={state === "set" ? `Категория: ${name}. Изменить` : undefined}
      className="inline-flex min-h-11 min-w-11 max-w-full items-center transition-opacity duration-fast disabled:opacity-50 pointer-coarse:min-h-11 pointer-coarse:min-w-11 pointer-fine:min-h-8 md:hover:opacity-80"
    >
      {pill}
    </button>
  );
}

/** Редактируемые заявки из разбора до отправки компаниям. */
export function DraftRequests({
  drafts,
  splitting,
  disabled = false,
  animateEnter = true,
  onText,
  onCommit,
  onReview,
  onCategory,
  onRemove,
}: {
  drafts: DraftRequest[];
  /** Строки, чей текст сейчас разбирается (`useDraftSplit`). */
  splitting: ReadonlySet<number>;
  disabled?: boolean;
  animateEnter?: boolean;
  onText: (key: number, text: string) => void;
  /** Ушли из поля: изменённую строку пора проверить нейросетью. */
  onCommit: (draft: DraftRequest) => void;
  onReview?: (draft: DraftRequest) => void;
  onCategory: (key: number) => void;
  onRemove: (key: number) => void;
}) {
  // Заявки, с которыми список открылся. Всё, что появилось позже (разбор отделил товар от
  // соседней строки, заявку добавили), получает кольцо `attention-ring`, как `.card-new` в
  // макете: новое место надо показать, иначе оно теряется среди соседей.
  const initial = useRef<Set<number> | null>(null);
  initial.current ??= new Set(drafts.map((draft) => draft.key));
  return (
    <div>
      <ul className="m-0 flex list-none flex-col gap-3 p-0">
        {drafts.map((draft, index) => (
          <DraftRow
            key={draft.key}
            draft={draft}
            fresh={!initial.current?.has(draft.key)}
            number={index + 1}
            splitting={splitting.has(draft.key)}
            disabled={disabled}
            animateEnter={animateEnter}
            onText={(text) => onText(draft.key, text)}
            onCommit={() => onCommit(draft)}
            onReview={onReview ? () => onReview(draft) : undefined}
            onCategory={() => onCategory(draft.key)}
            onRemove={() => onRemove(draft.key)}
          />
        ))}
      </ul>
    </div>
  );
}

function DraftRow({
  draft,
  number,
  splitting,
  disabled,
  animateEnter = true,
  fresh = false,
  onText,
  onCommit,
  onReview,
  onCategory,
  onRemove,
}: {
  draft: DraftRequest;
  /** Заявка появилась уже после открытия списка: подсветить кольцом. */
  fresh?: boolean;
  number: number;
  splitting: boolean;
  disabled: boolean;
  animateEnter?: boolean;
  onText: (text: string) => void;
  onCommit: () => void;
  onReview?: () => void;
  onCategory: () => void;
  onRemove: () => void;
}) {
  // Без потолка: заявка короче 500 знаков, и видно её должно быть целиком.
  const ref = useAutoGrow(draft.text);
  const [entered, setEntered] = useState(!animateEnter);

  useEffect(() => {
    if (!animateEnter) {
      setEntered(true);
      return;
    }
    const timer = window.setTimeout(
      () => setEntered(true),
      Math.min(number - 1, 5) * 45,
    );
    return () => window.clearTimeout(timer);
  }, [animateEnter, number]);

  // Кольцо живёт, пока идут два его прохода, и снимается, чтобы рамка не осталась синей.
  const [ringing, setRinging] = useState(fresh);
  useEffect(() => {
    if (!ringing) return;
    const timer = window.setTimeout(() => setRinging(false), motionMs("drift") * 5);
    return () => window.clearTimeout(timer);
  }, [ringing]);

  const missing =
    draft.categoryId === null && draft.text.trim() !== "" && !splitting;
  const audience = splitting
    ? null
    : missing
      ? "Категория не определена"
      : draft.categoryId === null || draft.companiesCount === null
        ? null
        : draft.companiesCount > 0
          ? `${draft.companiesCount % 10 === 1 && draft.companiesCount % 100 !== 11 ? "Увидит" : "Увидят"} ${plural(draft.companiesCount, "компания", "компании", "компаний")}`
          : "Пока нет компаний";


  return (
    <li
      className={`min-w-0 rounded-[20px] border p-4 shadow-[0_1px_2px_rgba(16,24,40,0.04)] transition-[opacity,transform,border-color,background-color] duration-slow ease-settle sm:px-5 sm:py-[18px] ${
        entered
          ? "translate-y-0 opacity-100"
          : "opacity-0 motion-safe:translate-y-2.5"
      } ${ringing ? "attention-ring" : ""} ${
        splitting
          ? "border-[#b8d4f4] bg-[#f5f9ff]"
          : missing
            ? "border-[#F0B429] bg-[#FFFDF8]"
            : "border-[#E4E7EC] bg-white"
      }`}
    >
      <div className="mb-2.5 flex items-start justify-between gap-2">
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
          <CategoryChip
            state={
              splitting
                ? "pending"
                : missing
                  ? "missing"
                  : draft.categoryId === null
                    ? "optional"
                    : "set"
            }
            name={draft.categoryName}
            onClick={onCategory}
            disabled={disabled}
            wrap
          />
          {audience && (
            <span
              className={`inline-flex max-w-full items-center gap-1 text-xs font-semibold ${
                missing ? "text-[#8A5A00]" : "text-[#17733A]"
              }`}
            >
              {!missing && <Icon name="group" className="shrink-0 text-sm" />}
              {audience}
            </span>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-1">
          {onReview && (
            <button
              type="button"
              onClick={onReview}
              disabled={disabled || !draft.text.trim()}
              aria-label="Разбить на отдельные заявки"
              title="Разбить на отдельные заявки"
              className="inline-flex min-h-9 items-center gap-1 rounded-[10px] px-2.5 text-xs font-semibold text-[#374151] transition-colors hover:bg-[#F1F3F6] hover:text-[#14171F] disabled:opacity-50 pointer-coarse:min-h-11 pointer-coarse:min-w-11"
            >
              <Icon name="unfold_more" className="text-base" />
              <span className="max-sm:sr-only">Разделить</span>
            </button>
          )}
          <button
            type="button"
            onClick={onRemove}
            disabled={disabled}
            aria-label={`Убрать заявку ${number}`}
            className="-mr-1 flex size-9 shrink-0 items-center justify-center rounded-[10px] text-[#4B5563] transition-colors hover:bg-[#FDECEB] hover:text-[#B42318] disabled:opacity-50 pointer-coarse:size-11"
          >
            <Icon name="close" className="text-lg" />
          </button>
        </div>
      </div>

      <textarea
        ref={ref}
        rows={1}
        maxLength={REQUEST_TEXT_MAX}
        value={draft.text}
        disabled={disabled}
        onChange={(event) => onText(event.target.value)}
        onBlur={onCommit}
        aria-label={`Заявка ${number}`}
        placeholder="Например, бра у кровати"
        className={`${INPUT} min-h-[46px] min-w-0 resize-none overflow-hidden !rounded-[14px] !border-[#DCE3EE] !bg-[#FBFCFE] text-[15px] font-semibold leading-normal focus:!border-[#0B63E5] focus:!bg-white`}
      />

      {splitting ? (
        <div className="mt-2 flex items-center gap-1.5 text-xs font-bold text-[#0B63E5]">
          <Icon
            name="progress_activity"
            className="text-sm motion-safe:animate-spin"
          />
          <span role="status">Проверяем изменения…</span>
        </div>
      ) : null}
    </li>
  );
}

/**
 * При уходе из поля проверяем изменённый текст заявки нейросетью: если дизайнер
 * дописал туда второй товар (например, «угловой диван торшер»), разбор разделит
 * строку на отдельные заявки со своими категориями. Неизменённый текст повторно
 * не отправляется.
 */
export function useDraftSplit(
  update: (change: (prev: DraftRequest[]) => DraftRequest[]) => void,
  nextKey: { current: number },
  onVerified?: (next: DraftRequest[]) => void,
) {
  const [error, setError] = useState<string | null>(null);
  const running = useRef(new Set<number>());
  const tried = useRef(new Map<number, string>());
  const [splitting, setSplitting] = useState<ReadonlySet<number>>(
    () => new Set(),
  );

  /** Разбор уже видел эти строки: повторно их не разбираем, пока текст не изменится. */
  function remember(drafts: DraftRequest[]) {
    for (const draft of drafts) tried.current.set(draft.key, draft.text.trim());
  }

  async function commit(draft: DraftRequest, force = false) {
    const text = draft.text.trim();
    if (
      running.current.has(draft.key) ||
      !text ||
      (!force && tried.current.get(draft.key) === text)
    )
      return;
    setError(null);
    running.current.add(draft.key);
    tried.current.set(draft.key, text);
    setSplitting((prev) => new Set(prev).add(draft.key));
    try {
      const result = await parseText(text);
      if (!result.recognized || result.requests.length === 0)
        throw new Error("Не удалось разобрать заявку. Попробуйте ещё раз");
      const parsed = reviewedDrafts(result.requests, [draft], nextKey.current);
      const fresh =
        parsed.length === 1 ? [{ ...parsed[0], key: draft.key }] : parsed;
      if (parsed.length > 1) {
        nextKey.current += parsed.length;
      }
      remember(fresh);
      // Пока шёл разбор, строку могли переписать ещё раз: тогда не затираем новый ввод.
      update((prev) => {
        const next = prev.flatMap((item) =>
          item.key === draft.key && item.text.trim() === text ? fresh : [item],
        );
        onVerified?.(next);
        return next;
      });
    } catch {
      tried.current.delete(draft.key);
      setError("Не удалось проверить заявку. Попробуйте ещё раз");
    } finally {
      running.current.delete(draft.key);
      setSplitting((prev) => {
        const next = new Set(prev);
        next.delete(draft.key);
        return next;
      });
    }
  }

  return { splitting, commit, remember, error };
}


/** Проверяем весь список перед отправкой; изменения сначала показываем дизайнеру. */
export function useRequestReview(
  drafts: DraftRequest[],
  update: (drafts: DraftRequest[]) => void,
  nextKey: { current: number },
  onRemember?: (drafts: DraftRequest[]) => void,
) {
  const [checking, setChecking] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const verified = useRef<string | null>(null);
  const inFlight = useRef(false);

  function remember(items: DraftRequest[]) {
    verified.current = reviewFingerprint(items);
  }

  async function check(): Promise<boolean> {
    if (inFlight.current) return false;
    const fingerprint = reviewFingerprint(drafts);
    if (fingerprint === verified.current) return true;
    inFlight.current = true;
    setChecking(true);
    setError(null);
    setNotice(null);
    try {
      const result = await reviewRequests(drafts.filter((d) => d.text.trim()).map((d) => ({
        text: d.text.trim(), category_id: d.categoryId,
        category_source: d.categoryId === d.aiCategoryId ? "ai" : "designer",
      })));
      const fresh = reviewedDrafts(result.requests, drafts, nextKey.current);
      nextKey.current += fresh.length;
      const nextFingerprint = reviewFingerprint(fresh);
      verified.current = nextFingerprint;
      onRemember?.(fresh);
      if (nextFingerprint !== fingerprint) {
        update(fresh);
        setNotice("Список уточнён. Проверьте заявки и категории перед отправкой.");
        return false;
      }
      return true;
    } catch (failure) {
      setError((failure as Error).message || "Не удалось проверить список. Попробуйте ещё раз");
      return false;
    } finally {
      inFlight.current = false;
      setChecking(false);
    }
  }
  return { check, checking, notice, error, remember };
}
