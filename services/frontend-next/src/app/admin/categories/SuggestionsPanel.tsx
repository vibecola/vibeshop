"use client";

import { useEffect, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { CategorySelect } from "@/components/admin/CategorySelect";
import { useToast } from "@/components/ui/Toast";
import { plural } from "@/lib/format";
import {
  CATEGORY_NAME_MAX,
  approveSuggestion,
  pathOf,
  rejectAndCreate,
  rejectSuggestion,
  type AdminCategory,
  type CategorySuggestion,
} from "@/lib/admin-categories";

import { NameHolderNotice } from "./NameHolderNotice";

/**
 * Предложенные компаниями категории и решение по каждой.
 *
 * Решений четыре, и они не равнозначны: одобрить (категория становится общей),
 * перенаправить товары в существующую, создать вместо неё новую, удалить.
 * Первые два раскрываются панелью прямо в карточке, потому что оба спрашивают
 * ровно одно и то же: куда.
 *
 * Две поправки против оригинала, обе про то, что́ обещает экран:
 *
 * * **У одобрения нет пункта «Корень каталога».** Сервер трогает `parent_id`,
 *   только когда он пришёл числом, а `null` означает «оставить как предложили».
 *   Старый экран показывал «Корень каталога» и подписывал «Будет создана в», то
 *   есть обещал переезд, которого не происходило. Верхний пункт теперь так и
 *   называется: оставить там, где предложили.
 * * **Перенаправление считает карточки товара, а не товары.** Сервер отвечает
 *   числом строк `productgroup`, и называть их товарами значило бы занизить
 *   счёт там, где у карточки несколько вариантов. У «создать новую» ответ
 *   считается иначе, по самим товарам, и там слово другое.
 */

type PanelKind = "approve" | "redirect";

type Props = {
  suggestions: CategorySuggestion[];
  categories: AdminCategory[];
  onShowProducts: (suggestion: CategorySuggestion) => void;
  onDelete: (suggestion: CategorySuggestion) => void;
  /** Данные изменились: дерево и список предложений надо перечитать. */
  onChanged: () => void;
};

export function SuggestionsPanel({
  suggestions,
  categories,
  onShowProducts,
  onDelete,
  onChanged,
}: Props) {
  const toast = useToast();
  const [openPanel, setOpenPanel] = useState<{ id: number; kind: PanelKind } | null>(null);
  const [creatingFor, setCreatingFor] = useState<CategorySuggestion | null>(null);

  return (
    <>
      <div className="flex flex-col gap-3">
        {suggestions.map((suggestion) => (
          <SuggestionCard
            key={suggestion.id}
            suggestion={suggestion}
            categories={categories}
            panel={openPanel?.id === suggestion.id ? openPanel.kind : null}
            onTogglePanel={(kind) =>
              setOpenPanel((prev) =>
                prev?.id === suggestion.id && prev.kind === kind
                  ? null
                  : { id: suggestion.id, kind },
              )
            }
            onShowProducts={() => onShowProducts(suggestion)}
            onCreateNew={() => setCreatingFor(suggestion)}
            onDelete={() => onDelete(suggestion)}
            onDone={(message) => {
              setOpenPanel(null);
              toast(message, "success");
              onChanged();
            }}
          />
        ))}
      </div>

      <CreateInsteadSheet
        open={creatingFor !== null}
        suggestion={creatingFor}
        categories={categories}
        suggestions={suggestions}
        onClose={() => setCreatingFor(null)}
        onDone={(message) => {
          setCreatingFor(null);
          toast(message, "success");
          onChanged();
        }}
      />
    </>
  );
}

function SuggestionCard({
  suggestion,
  categories,
  panel,
  onTogglePanel,
  onShowProducts,
  onCreateNew,
  onDelete,
  onDone,
}: {
  suggestion: CategorySuggestion;
  categories: AdminCategory[];
  panel: PanelKind | null;
  onTogglePanel: (kind: PanelKind) => void;
  onShowProducts: () => void;
  onCreateNew: () => void;
  onDelete: () => void;
  onDone: (message: string) => void;
}) {
  const suggestedIn = suggestion.parent_id === null ? null : pathOf(categories, suggestion.parent_id);
  const created = suggestion.created_at
    ? new Date(suggestion.created_at).toLocaleDateString("ru-RU")
    : "";

  return (
    <div className="overflow-hidden rounded-xl border border-amber-100 bg-white shadow-sm">
      <div className="flex flex-col gap-4 p-5 sm:flex-row sm:items-center">
        <div className="flex min-w-0 flex-1 items-center gap-3">
          <span className="flex size-10 shrink-0 items-center justify-center rounded-lg border border-amber-100 bg-amber-50">
            <span className="material-symbols-outlined text-[22px] text-amber-500">
              pending_actions
            </span>
          </span>
          <div className="min-w-0">
            <p className="line-clamp-2 break-words text-sm font-semibold text-neutral-text">
              {suggestion.name}
            </p>
            <div className="mt-0.5 flex flex-wrap items-center gap-2 text-xs text-neutral-text-secondary">
              {suggestedIn ? <span>в «{suggestedIn}»</span> : <span>в корне каталога</span>}
              <span className="text-gray-300">·</span>
              <span>{suggestion.company_name || "Компания неизвестна"}</span>
              {created ? (
                <>
                  <span className="text-gray-300">·</span>
                  <span>{created}</span>
                </>
              ) : null}
            </div>
          </div>
        </div>

        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={onShowProducts}
            className="flex items-center gap-1.5 rounded-lg border border-gray-200 bg-gray-50 px-3 py-1.5 text-xs font-medium text-gray-600 transition-colors hover:bg-gray-100"
          >
            <span className="material-symbols-outlined text-[14px]">inventory_2</span>
            Товары
          </button>
          <button
            type="button"
            aria-pressed={panel === "approve"}
            onClick={() => onTogglePanel("approve")}
            className={`flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium text-green-700 transition-colors ${
              panel === "approve"
                ? "border-green-300 bg-green-100"
                : "border-green-200 bg-green-50 hover:bg-green-100"
            }`}
          >
            <span className="material-symbols-outlined text-[14px]">check</span>
            Одобрить
          </button>
          <button
            type="button"
            aria-pressed={panel === "redirect"}
            onClick={() => onTogglePanel("redirect")}
            className={`flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium text-amber-700 transition-colors ${
              panel === "redirect"
                ? "border-amber-300 bg-amber-100"
                : "border-amber-200 bg-amber-50 hover:bg-amber-100"
            }`}
          >
            <span className="material-symbols-outlined text-[14px]">drive_file_move</span>
            Перенаправить
          </button>
          <button
            type="button"
            onClick={onCreateNew}
            className="flex items-center gap-1.5 rounded-lg border border-blue-200 bg-blue-50 px-3 py-1.5 text-xs font-medium text-blue-700 transition-colors hover:bg-blue-100"
          >
            <span className="material-symbols-outlined text-[14px]">create_new_folder</span>
            Создать новую
          </button>
          <button
            type="button"
            onClick={onDelete}
            className="flex items-center gap-1.5 rounded-lg border border-red-200 bg-red-50 px-3 py-1.5 text-xs font-medium text-red-600 transition-colors hover:bg-red-100"
          >
            <span className="material-symbols-outlined text-[14px]">delete</span>
            Удалить
          </button>
        </div>
      </div>

      {panel ? (
        <DecisionPanel
          key={panel}
          kind={panel}
          suggestion={suggestion}
          categories={categories}
          suggestedIn={suggestedIn}
          onCancel={() => onTogglePanel(panel)}
          onDone={onDone}
        />
      ) : null}
    </div>
  );
}

function DecisionPanel({
  kind,
  suggestion,
  categories,
  suggestedIn,
  onCancel,
  onDone,
}: {
  kind: PanelKind;
  suggestion: CategorySuggestion;
  categories: AdminCategory[];
  suggestedIn: string | null;
  onCancel: () => void;
  onDone: (message: string) => void;
}) {
  const [target, setTarget] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function run() {
    setBusy(true);
    setError("");
    try {
      if (kind === "approve") {
        await approveSuggestion(suggestion.id, target);
        onDone(`Категория «${suggestion.name}» одобрена`);
      } else {
        if (target === null) {
          setError("Выберите категорию, куда перенести товары.");
          return;
        }
        const moved = await rejectSuggestion(suggestion.id, target);
        onDone(
          moved > 0
            ? `Перенесли ${plural(moved, "карточку товара", "карточки товара", "карточек товара")}`
            : "Товаров в этой категории не было",
        );
      }
    } catch (caught: unknown) {
      setError(caught instanceof Error ? caught.message : "Не получилось.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-3 border-t border-gray-100 bg-gray-50/60 px-5 py-4">
      {kind === "approve" ? (
        <p className="text-sm text-neutral-text-secondary">
          Категория <strong className="text-neutral-text">«{suggestion.name}»</strong> станет
          общей. Её увидят все компании.
        </p>
      ) : (
        <p className="text-sm text-neutral-text-secondary">
          Товары из <strong className="text-neutral-text">«{suggestion.name}»</strong> переедут в
          выбранную категорию. Само предложение скроется из каталога.
        </p>
      )}

      <div className="max-w-md">
        <CategorySelect
          categories={categories}
          value={target}
          onChange={setTarget}
          verifiedOnly
          rootLabel={
            kind === "approve"
              ? `Оставить там, где предложили: ${suggestedIn ?? "корень каталога"}`
              : null
          }
          // У одобрения подписи снизу нет: верхний пункт списка и так говорит,
          // где категория останется, и вторая формулировка того же рядом
          // читалась бы как два разных обещания.
          targetHint={kind === "approve" ? undefined : "Товары уедут в"}
        />
      </div>

      {error ? (
        <p className="flex items-start gap-1.5 text-xs text-red-600">
          <span className="material-symbols-outlined shrink-0 text-sm">error</span>
          {error}
        </p>
      ) : null}

      <div className="flex items-center justify-end gap-2">
        <button
          type="button"
          onClick={onCancel}
          disabled={busy}
          className="rounded-lg border border-gray-200 bg-white px-4 py-2 text-sm font-medium text-gray-700 transition-colors hover:bg-gray-50 disabled:opacity-40"
        >
          Отмена
        </button>
        <button
          type="button"
          onClick={() => void run()}
          disabled={busy || (kind === "redirect" && target === null)}
          className={`flex items-center gap-1.5 rounded-lg px-4 py-2 text-sm font-bold text-white shadow-sm transition-colors disabled:opacity-40 ${
            kind === "approve"
              ? "bg-green-600 hover:bg-green-700"
              : "bg-amber-500 hover:bg-amber-600"
          }`}
        >
          <span className="material-symbols-outlined text-base">
            {kind === "approve" ? "check" : "drive_file_move"}
          </span>
          {kind === "approve" ? "Одобрить" : "Перенести товары"}
        </button>
      </div>
    </div>
  );
}

function CreateInsteadSheet({
  open,
  suggestion,
  categories,
  suggestions,
  onClose,
  onDone,
}: {
  open: boolean;
  suggestion: CategorySuggestion | null;
  categories: AdminCategory[];
  suggestions: CategorySuggestion[];
  onClose: () => void;
  onDone: (message: string) => void;
}) {
  const [name, setName] = useState("");
  const [parentId, setParentId] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [session, setSession] = useState(0);

  // Поля чистятся на открытии, а не на закрытии: шторка в этот момент ещё
  // уезжает вниз, и текст стёрся бы на глазах.
  useEffect(() => {
    if (!open) return;
    setName("");
    setParentId(null);
    setError("");
    setSession((n) => n + 1);
  }, [open, suggestion]);

  async function run() {
    if (!suggestion) return;
    const trimmed = name.trim();
    if (!trimmed) {
      setError("Введите название новой категории.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const moved = await rejectAndCreate(suggestion.id, { name: trimmed, parent_id: parentId });
      onDone(
        moved > 0
          ? `Категория «${trimmed}» создана, перенесли ${plural(moved, "товар", "товара", "товаров")}`
          : `Категория «${trimmed}» создана`,
      );
    } catch (caught: unknown) {
      setError(caught instanceof Error ? caught.message : "Не получилось.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      dismissible={!busy}
      title="Создать вместо предложенной"
      subtitle={suggestion ? `Взамен «${suggestion.name}»` : undefined}
      footer={
        <div className="flex gap-2.5">
          <button
            type="button"
            onClick={onClose}
            disabled={busy}
            className="h-12 flex-1 rounded-lg border border-[#d1d5db] bg-white text-[15px] font-bold text-gray-700 transition-colors hover:bg-gray-50 disabled:opacity-40"
          >
            Отмена
          </button>
          <button
            type="button"
            onClick={() => void run()}
            disabled={busy}
            className="h-12 flex-1 rounded-lg bg-primary text-[15px] font-bold text-white transition-colors hover:bg-primary-dark disabled:opacity-40"
          >
            {busy ? "Создаём" : "Создать и перенести"}
          </button>
        </div>
      }
    >
      <div className="flex flex-col gap-5">
        <p className="text-sm text-neutral-text-secondary">
          Будет создана новая категория. Все товары предложенной переедут в неё, а сама
          предложенная будет удалена.
        </p>

        <section className="flex flex-col gap-1.5">
          <label
            htmlFor="suggest-create-name"
            className="text-xs font-semibold uppercase tracking-wider text-neutral-text-secondary"
          >
            Название новой категории
          </label>
          <input
            id="suggest-create-name"
            type="text"
            value={name}
            maxLength={CATEGORY_NAME_MAX}
            autoFocus
            onChange={(event) => setName(event.target.value)}
            placeholder="Введите название"
            className="h-11 rounded-lg border-none bg-[#f0f2f4] px-4 text-sm text-gray-900 transition-colors placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary"
          />
          {/* Имя самой отклоняемой категории конфликтом не считается: ручка
              удаляет её до вставки новой, и переиспользовать имя можно. */}
          <NameHolderNotice
            name={name}
            categories={categories}
            suggestions={suggestions}
            ignoreIds={suggestion ? [suggestion.id] : []}
          />
        </section>

        <section className="flex flex-col gap-2">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-neutral-text-secondary">
            Размещение
          </h3>
          <CategorySelect
            key={session}
            categories={categories}
            value={parentId}
            onChange={setParentId}
            verifiedOnly
            targetHint="Будет создана в"
          />
        </section>

        {error ? (
          <p className="flex items-start gap-1.5 rounded-lg bg-red-50 px-3 py-2.5 text-sm text-red-600">
            <span className="material-symbols-outlined shrink-0 text-base">error</span>
            {error}
          </p>
        ) : null}
      </div>
    </BottomSheet>
  );
}
