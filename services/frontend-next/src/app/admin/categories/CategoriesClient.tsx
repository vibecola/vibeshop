"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import { AdminPage } from "@/components/admin/AdminPage";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import { num, plural } from "@/lib/format";
import {
  attachCategoryImage,
  buildCatalogText,
  childrenOf,
  createCategory,
  deleteCategory,
  deleteCategoryImage,
  descendantIds,
  fetchCategoryTree,
  fetchMerges,
  fetchMergesWithPendingFolders,
  fetchSuggestions,
  pathOf,
  reorderCategories,
  retryMergeImportMappings,
  revertMerge,
  subtreeCounter,
  updateCategory,
  type AdminCategory,
  type CategoryInput,
  type CategoryMerge,
  type CategorySuggestion,
} from "@/lib/admin-categories";
import { hiddenProducts } from "@/lib/admin-categories-logic";
import { CatalogOverviewSheet } from "@/components/admin/CatalogOverviewSheet";
import type { OverviewTarget } from "@/lib/admin-catalog-overview";

import { usePhone } from "@/components/cabinet/usePhone";

import { CategoryActionsSheet } from "./CategoryActionsSheet";
import { CategoryFormSheet, type ImageIntent } from "./CategoryFormSheet";
import { CategoryList } from "./CategoryList";
import { CategoryProductsSheet, type ProductsTarget } from "./CategoryProductsSheet";
import { CategoryTree, buildTreeRows, type DropPosition, type TreeRow } from "./CategoryTree";
import { MergesPanel } from "./MergesPanel";
import { SuggestionsPanel } from "./SuggestionsPanel";
import type { CategoryHandlers } from "./actions";
import { SEARCH_DEBOUNCE_MS } from "@/lib/search-debounce";

/**
 * Дерево категорий каталога — /admin/categories.
 *
 * Порт `admin_static/js/admin-categories.js` целиком: дерево с переносом,
 * правка узла, предложенные компаниями категории и товары ветки.
 *
 * Дерево грузится одним запросом и дальше живёт плоским списком: `GET
 * /api/categories` отдаёт вложенную структуру, а поиску, переносу и счёту
 * потомков нужен список. Разворачивается он один раз, при загрузке.
 *
 * После правки список чинится на месте, а не перечитывается: сервер отвечает на
 * `POST` и `PATCH` укороченной формой без `product_count`, `is_verified` и
 * картинки, и перечитывание ради трёх полей стоило бы полного дерева на каждое
 * сохранение. Недостающее берётся из того, что экран уже знает. Перенос,
 * наоборот, обходится без ответа вовсе: он меняет ровно те поля, которые
 * отправил.
 *
 * Отличия от оригинала перечислены в шапках соседних файлов. Здесь одно своё:
 * **удаление спрашивает про последствия числом.** Внешний ключ стоит с
 * `ON DELETE CASCADE`, то есть с категорией уезжают все вложенные, а триггер
 * `prevent_hard_delete_category` не даёт удалить ту, в которой лежат товары.
 * Оба факта известны экрану до нажатия, и вопрос называет их, а не сообщает
 * «это действие необратимо».
 */

type State = "loading" | "ready" | "error";
type Tab = "tree" | "suggestions" | "merges";


export function CategoriesClient() {
  const toast = useToast();
  const confirm = useConfirm();

  const [categories, setCategories] = useState<AdminCategory[]>([]);
  const [state, setState] = useState<State>("loading");
  const [tab, setTab] = useState<Tab>("tree");
  const [searchText, setSearchText] = useState("");
  const [query, setQuery] = useState("");
  const [expanded, setExpanded] = useState<Set<number>>(new Set());

  const [suggestions, setSuggestions] = useState<CategorySuggestion[] | null>(null);
  // Объединённые грузятся по открытию вкладки, а не вместе с деревом: строк
  // обычно единицы, и на первый экран они не влияют.
  const [merges, setMerges] = useState<CategoryMerge[] | null>(null);
  // Откаты, после которых папки поставщиков остались на цели: отдельный срез,
  // потому что сами объединения уже откачены и в списке активных их нет.
  const [pendingFolders, setPendingFolders] = useState<CategoryMerge[]>([]);
  const [resolving, setResolving] = useState<number | null>(null);
  const [mergesFailed, setMergesFailed] = useState(false);
  const [suggestionsFailed, setSuggestionsFailed] = useState(false);

  const [form, setForm] = useState<{ editing: AdminCategory | null; parentId: number | null } | null>(
    null,
  );
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState("");
  const [productsFor, setProductsFor] = useState<ProductsTarget | null>(null);
  const [overviewFor, setOverviewFor] = useState<OverviewTarget | null>(null);
  const [actionsFor, setActionsFor] = useState<AdminCategory | null>(null);
  // Дерево и список — разное дерево разметки, а не стили: медиазапросом
  // перенос действий в шторку не сделать.
  const phone = usePhone();

  const loadTree = useCallback(async (keepExpanded: boolean) => {
    setState("loading");
    try {
      const list = await fetchCategoryTree();
      setCategories(list);
      setState("ready");
      // Корни раскрыты сразу: свёрнутое дерево из одних разделов не отвечает
      // ни на один вопрос, ради которого сюда заходят.
      if (!keepExpanded) {
        setExpanded(new Set(list.filter((c) => c.parent_id === null).map((c) => c.id)));
      }
    } catch {
      setState("error");
    }
  }, []);

  const loadSuggestions = useCallback(async () => {
    try {
      setSuggestions(await fetchSuggestions());
      setSuggestionsFailed(false);
    } catch {
      setSuggestionsFailed(true);
    }
  }, []);

  const loadMerges = useCallback(async () => {
    // Два запроса независимо: срез с застрявшими папками — дополнение, и его
    // отказ не должен уносить с экрана сами объединения вместе с кнопками
    // отката. Поэтому каждый со своим catch, а не одним Promise.all.
    const active = fetchMerges().then(
      (rows) => {
        setMerges(rows);
        setMergesFailed(false);
      },
      () => setMergesFailed(true),
    );
    const pending = fetchMergesWithPendingFolders().then(
      (rows) => setPendingFolders(rows),
      // Уже показанные строки остаются: обнулить их на временном сбое значило
      // бы сказать «всё в порядке» там, где папки по-прежнему застряли.
      () => undefined,
    );
    await Promise.all([active, pending]);
  }, []);

  async function resolveFolders(merge: CategoryMerge) {
    // Второе нажатие ушло бы на уже закрытую строку и получило 400 поверх
    // удачного первого.
    if (resolving !== null) return;
    setResolving(merge.id);
    try {
      // Что сделал сервер, знает сервер: он решает по записанному исходу, а
      // строка на экране к этому моменту может быть уже неактуальной.
      const outcome = await retryMergeImportMappings(merge.id);
      // Строку убираем сами, не дожидаясь перечитывания: его отказ оставил бы
      // закрытую строку на экране, и следующий клик по ней принёс бы 400.
      setPendingFolders((rows) => rows.filter((row) => row.id !== merge.id));
      await loadMerges();
      toast(
        outcome === "restored"
          ? "Папки вернулись на прежнюю категорию"
          : "Отметили, что с папками разобрались",
      );
    } catch (caught: unknown) {
      toast(
        caught instanceof Error ? caught.message : "Не удалось вернуть папки",
        "error",
      );
    } finally {
      setResolving(null);
    }
  }

  useEffect(() => {
    void loadTree(false);
    void loadSuggestions();
  }, [loadTree, loadSuggestions]);

  useEffect(() => {
    const timer = setTimeout(() => setQuery(searchText), SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [searchText]);

  const countProducts = useMemo(() => subtreeCounter(categories), [categories]);
  // Второй счётчик: живые товары ветки. Витринный отвечает на вопрос «что видит
  // покупатель», этот — «что держит категорию при удалении».
  const countLive = useMemo(
    () => subtreeCounter(categories, "live_product_count"),
    [categories],
  );
  const rootCount = categories.filter((c) => c.parent_id === null).length;
  const rows = useMemo(
    () => buildTreeRows(categories, query, expanded),
    [categories, query, expanded],
  );

  function toggle(id: number) {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function expandTo(id: number) {
    setExpanded((prev) => new Set(prev).add(id));
  }

  // ─── Правка ───────────────────────────────────────────────────

  async function submitForm(input: CategoryInput, image: ImageIntent) {
    if (!form) return;
    const editing = form.editing;
    setSaving(true);
    setFormError("");
    try {
      const saved = editing
        ? await updateCategory(editing.id, input)
        : await createCategory(input);

      let imageUrl = editing?.image_url ?? null;
      let thumbnailUrl = editing?.thumbnail_url ?? null;
      if (image.kind === "replace") {
        // Файл уже в бакете: он уехал при выборе, здесь только привязка.
        await attachCategoryImage(saved.id, image.image);
        imageUrl = image.image.image_url;
        thumbnailUrl = image.image.thumbnail_url;
      } else if (image.kind === "remove" && editing) {
        await deleteCategoryImage(editing.id);
        imageUrl = null;
        thumbnailUrl = null;
      }

      // Ответ короче узла дерева: `product_count`, `is_verified` и картинку
      // сервер в нём не присылает. Берём их из того, что уже знаем, иначе
      // счётчик товаров у только что переименованной категории обнулился бы.
      const merged: AdminCategory = {
        ...saved,
        image_url: imageUrl,
        thumbnail_url: thumbnailUrl,
        is_verified: editing?.is_verified ?? true,
        product_count: editing?.product_count ?? 0,
        live_product_count: editing?.live_product_count ?? 0,
      };

      setCategories((prev) =>
        editing
          ? prev.map((category) => (category.id === editing.id ? merged : category))
          : [...prev, merged],
      );
      if (merged.parent_id !== null) expandTo(merged.parent_id);
      setForm(null);
      toast(editing ? "Категория обновлена" : "Категория создана");
    } catch (caught: unknown) {
      setFormError(caught instanceof Error ? caught.message : "Не удалось сохранить.");
    } finally {
      setSaving(false);
    }
  }

  /**
   * Откат объединения: категория возвращается в каталог вместе с товарами.
   *
   * Отказ показывается текстом сервера. 409 здесь означает, что имя источника
   * заняли, пока объединение жило, и сервер называет держателя. Своя
   * формулировка на этом месте была бы догадкой.
   */
  async function revertOne(merge: CategoryMerge) {
    const name = merge.source_name || `id ${merge.source_id}`;
    const ok = await confirm({
      title: `Вернуть «${name}» в каталог?`,
      message:
        merge.products_moved > 0
          ? `${plural(merge.products_moved, "карточка вернётся", "карточки вернутся", "карточек вернётся")} обратно из «${merge.target_name || `id ${merge.target_id}`}».`
          : "Товаров в ней не было. Вернётся только сама категория.",
      confirmLabel: "Вернуть",
    });
    if (!ok) return;

    try {
      const mappings = await revertMerge(merge.id);
      await loadMerges();
      void loadTree(true);
      // Сам откат прошёл, а папки остались на цели. Причины две: импортёр не
      // ответил на обратный вызов (`failed`) или сервер не знает, какие папки
      // двигало это объединение (`unknown`). Следствие одно, и промолчать
      // нельзя: ближайший импорт уведёт товары обратно.
      if (mappings === "failed" || mappings === "unknown") {
        toast(
          "Категория вернулась, но папки поставщиков остались на прежней. Перенацельте их вручную.",
          "error",
        );
      } else {
        toast("Категория вернулась в каталог");
      }
    } catch (caught: unknown) {
      toast(
        caught instanceof Error ? caught.message : "Не удалось откатить объединение",
        "error",
      );
    }
  }

  async function removeCategory(category: { id: number; name: string }) {
    const children = descendantIds(categories, category.id).length;
    // Считаем живые товары, а не витринные: удаление держат именно они. Раньше
    // здесь стояло витринное число, и вопрос обещал пустоту там, где сервер
    // отказывал.
    const live = countLive(category.id);
    const hidden = hiddenProducts(countProducts(category.id), live);
    const lines = [
      children > 0
        ? `Вместе с ней удалятся ${plural(children, "вложенная категория", "вложенные категории", "вложенных категорий")}.`
        : "",
      live === 0
        ? "Живых товаров в ветке нет."
        : hidden > 0
          ? `В ветке лежит ${plural(live, "товар", "товара", "товаров")}, из них ${num(hidden)} вне витрины. Пока они там, сервер откажет.`
          : `В ветке лежит ${plural(live, "товар", "товара", "товаров")}. Пока они там, сервер откажет.`,
    ].filter(Boolean);

    const ok = await confirm({
      title: `Удалить «${category.name}»?`,
      message: lines.join(" "),
      confirmLabel: "Удалить",
      danger: true,
    });
    if (!ok) return;

    try {
      await deleteCategory(category.id);
      const gone = new Set([category.id, ...descendantIds(categories, category.id)]);
      setCategories((prev) => prev.filter((c) => !gone.has(c.id)));
      setSuggestions((prev) => prev?.filter((s) => s.id !== category.id) ?? prev);
      setForm(null);
      toast("Категория удалена");
    } catch (caught: unknown) {
      toast(caught instanceof Error ? caught.message : "Не удалось удалить категорию", "error");
    }
  }

  // ─── Перенос ──────────────────────────────────────────────────

  async function move(dragged: AdminCategory, target: AdminCategory, position: DropPosition) {
    const newParentId = position === "inside" ? target.id : target.parent_id;
    const parentChanged = newParentId !== dragged.parent_id;

    try {
      let next = categories;
      if (parentChanged) {
        await updateCategory(dragged.id, { parent_id: newParentId });
        next = next.map((c) => (c.id === dragged.id ? { ...c, parent_id: newParentId } : c));
      }

      const moved = next.find((c) => c.id === dragged.id);
      if (!moved) return;
      const siblings = childrenOf(next, newParentId).filter((c) => c.id !== dragged.id);

      let ordered: AdminCategory[];
      if (position === "inside") {
        ordered = [...siblings, moved];
      } else {
        const at = siblings.findIndex((c) => c.id === target.id);
        const insertAt = position === "after" ? at + 1 : at;
        ordered = [...siblings.slice(0, insertAt), moved, ...siblings.slice(insertAt)];
      }

      const updates = ordered
        .map((category, index) => ({ id: category.id, sort_order: index }))
        .filter((update) => next.find((c) => c.id === update.id)?.sort_order !== update.sort_order);

      if (updates.length > 0) {
        await reorderCategories(updates);
        const bySort = new Map(updates.map((u) => [u.id, u.sort_order]));
        next = next.map((c) =>
          bySort.has(c.id) ? { ...c, sort_order: bySort.get(c.id) as number } : c,
        );
      }

      setCategories(next);
      if (parentChanged && newParentId !== null) expandTo(newParentId);
      toast(
        parentChanged
          ? `«${dragged.name}» теперь в «${newParentId === null ? "корне каталога" : pathOf(next, newParentId)}»`
          : "Порядок обновлён",
      );
    } catch (caught: unknown) {
      toast(
        caught instanceof Error ? caught.message : "Не удалось переместить категорию",
        "error",
      );
      // Половина переноса могла долететь: родитель сменился, а порядок нет.
      // Перечитываем, чтобы экран не остался с придуманным деревом.
      void loadTree(true);
    }
  }

  // ─── Каталог текстом ──────────────────────────────────────────

  async function copyCatalog() {
    if (categories.length === 0) {
      toast("Категории ещё не загрузились", "error");
      return;
    }
    try {
      await navigator.clipboard.writeText(buildCatalogText(categories));
      toast("Каталог скопирован");
    } catch {
      // Буфер обмена закрыт для страницы (нет разрешения, старый браузер).
      // Молчать нельзя: человек нажал и ничего не увидел.
      toast("Браузер не дал доступ к буферу обмена", "error");
    }
  }

  const suggestionCount = suggestions?.length ?? 0;

  const handlers: CategoryHandlers = {
    onOverview: (category) => setOverviewFor({ categoryId: category.id, name: category.name }),
    onShowProducts: (category) => setProductsFor({ id: category.id, name: category.name }),
    onAddChild: (parent) => {
      setFormError("");
      setForm({ editing: null, parentId: parent.id });
      expandTo(parent.id);
    },
    onEdit: (category) => {
      setFormError("");
      setForm({ editing: category, parentId: null });
    },
    onDelete: (category) => void removeCategory(category),
  };

  return (
    <AdminPage
      title="Категории"
      description="Дерево каталога: порядок, вложенность и предложения компаний"
      actions={
        // На телефоне «Скопировать» — значок рядом с главной кнопкой: две
        // подписи в строку не помещались, и «Добавить категорию» уезжала за
        // край экрана.
        <div className="flex max-w-full flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void copyCatalog()}
            aria-label="Скопировать каталог"
            title="Скопировать каталог"
            className="flex size-11 shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-lg border border-gray-200 bg-white text-sm font-medium text-gray-700 shadow-sm transition-colors hover:bg-gray-50 sm:h-10 sm:w-auto sm:px-4"
          >
            <span className="material-symbols-outlined text-xl">content_copy</span>
            <span className="hidden sm:inline">Скопировать каталог</span>
          </button>
          <button
            type="button"
            onClick={() => {
              setFormError("");
              setForm({ editing: null, parentId: null });
            }}
            className="flex h-11 flex-1 items-center justify-center gap-2 whitespace-nowrap rounded-lg bg-primary px-5 text-sm font-bold text-white shadow-sm transition-colors hover:bg-primary-dark sm:h-10 sm:flex-none"
          >
            <span className="material-symbols-outlined text-xl">add</span>
            Добавить категорию
          </button>
        </div>
      }
    >
      <div className="rounded-xl border border-gray-100 bg-white p-4 shadow-sm">
        <div className="flex flex-col items-start gap-3 sm:flex-row sm:flex-wrap sm:items-center">
          <div className="relative w-full sm:max-w-xs">
            <span className="material-symbols-outlined pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-xl text-gray-400">
              search
            </span>
            <input
              type="text"
              value={searchText}
              onChange={(event) => setSearchText(event.target.value)}
              placeholder="Поиск по названию..."
              aria-label="Поиск по названию"
              className="block w-full rounded-lg border-none bg-[#f0f2f4] py-2.5 pl-10 pr-3 text-sm text-gray-900 transition-colors placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary"
            />
          </div>

          {/* Три вкладки делят ширину по длине подписей; на телефоне значок
              над короткой подписью, иначе «Объединённые» уезжали за край. */}
          <div className="flex w-full max-w-full gap-1 rounded-lg bg-[#f0f2f4] p-1 sm:w-auto sm:items-center sm:overflow-x-auto">
            <button
              type="button"
              aria-pressed={tab === "tree"}
              onClick={() => setTab("tree")}
              className={`relative flex flex-auto flex-col items-center justify-center gap-0.5 rounded-lg px-1.5 py-1.5 text-xs transition-colors sm:flex-none sm:flex-row sm:gap-1.5 sm:px-3 sm:text-sm ${
                tab === "tree"
                  ? "bg-primary/10 font-semibold text-primary"
                  : "font-medium text-gray-600 hover:text-gray-900"
              }`}
            >
              <span className="material-symbols-outlined text-base">account_tree</span>
              <span className="sm:hidden">Дерево</span>
              <span className="hidden sm:inline">Дерево категорий</span>
            </button>
            <button
              type="button"
              aria-pressed={tab === "suggestions"}
              onClick={() => {
                setTab("suggestions");
                void loadSuggestions();
              }}
              className={`relative flex flex-auto flex-col items-center justify-center gap-0.5 rounded-lg px-1.5 py-1.5 text-xs transition-colors sm:flex-none sm:flex-row sm:gap-1.5 sm:px-3 sm:text-sm ${
                tab === "suggestions"
                  ? "bg-primary/10 font-semibold text-primary"
                  : "font-medium text-gray-600 hover:text-gray-900"
              }`}
            >
              <span className="material-symbols-outlined text-base">pending_actions</span>
              Предложенные
              {suggestionCount > 0 ? (
                <span className="absolute right-1 top-1 flex h-5 min-w-5 items-center justify-center rounded-full bg-amber-500 px-1.5 text-xs font-bold text-white sm:static">
                  {suggestionCount}
                </span>
              ) : null}
            </button>
            <button
              type="button"
              aria-pressed={tab === "merges"}
              onClick={() => {
                setTab("merges");
                void loadMerges();
              }}
              className={`relative flex flex-auto flex-col items-center justify-center gap-0.5 rounded-lg px-1.5 py-1.5 text-xs transition-colors sm:flex-none sm:flex-row sm:gap-1.5 sm:px-3 sm:text-sm ${
                tab === "merges"
                  ? "bg-primary/10 font-semibold text-primary"
                  : "font-medium text-gray-600 hover:text-gray-900"
              }`}
            >
              <span className="material-symbols-outlined text-base">history</span>
              {/* «Объединённые» на телефоне не помещались рядом с двумя
                  другими; вкладка и есть история объединений. */}
              <span className="sm:hidden">История</span>
              <span className="hidden sm:inline">Объединённые</span>
            </button>
          </div>
        </div>
      </div>

      {tab === "tree" ? (
        <TreeView
          state={state}
          categories={categories}
          rows={rows}
          query={query}
          rootCount={rootCount}
          expanded={expanded}
          onToggle={toggle}
          onExpandAll={() =>
            setExpanded(
              new Set(
                categories
                  .filter((c) => categories.some((child) => child.parent_id === c.id))
                  .map((c) => c.id),
              ),
            )
          }
          onCollapseAll={() => setExpanded(new Set())}
          onResetSearch={() => setSearchText("")}
          onRetry={() => void loadTree(true)}
          onAdd={() => {
            setFormError("");
            setForm({ editing: null, parentId: null });
          }}
          handlers={handlers}
          onMove={(dragged, target, position) => void move(dragged, target, position)}
          phone={phone}
          onMore={(category) => setActionsFor(category)}
        />
      ) : tab === "suggestions" ? (
        <SuggestionsView
          suggestions={suggestions}
          failed={suggestionsFailed}
          categories={categories}
          onRetry={() => void loadSuggestions()}
          onShowProducts={(suggestion) =>
            setProductsFor({ id: suggestion.id, name: suggestion.name })
          }
          onDelete={(suggestion) => void removeCategory(suggestion)}
          onChanged={() => {
            void loadTree(true);
            void loadSuggestions();
          }}
        />
      ) : (
        <MergesPanel
          merges={merges}
          pendingFolders={pendingFolders}
          onResolveFolders={(merge) => void resolveFolders(merge)}
          resolving={resolving}
          failed={mergesFailed}
          onRetry={() => void loadMerges()}
          onRevert={(merge) => void revertOne(merge)}
        />
      )}

      <CategoryFormSheet
        open={form !== null}
        categories={categories}
        suggestions={suggestions ?? []}
        editing={form?.editing ?? null}
        defaultParentId={form?.parentId ?? null}
        saving={saving}
        error={formError}
        onClose={() => {
          if (!saving) setForm(null);
        }}
        onSubmit={(input, image) => void submitForm(input, image)}
        onDelete={() => {
          if (form?.editing) void removeCategory(form.editing);
        }}
      />

      <CategoryActionsSheet
        category={actionsFor}
        categories={categories}
        handlers={handlers}
        onClose={() => setActionsFor(null)}
      />

      <CatalogOverviewSheet
        target={overviewFor}
        onClose={() => setOverviewFor(null)}
        onShowProducts={(target) => setProductsFor(target)}
      />

      <CategoryProductsSheet
        open={productsFor !== null}
        category={productsFor}
        onClose={() => setProductsFor(null)}
      />
    </AdminPage>
  );
}

function TreeView({
  state,
  categories,
  rows,
  query,
  rootCount,
  expanded,
  onToggle,
  onExpandAll,
  onCollapseAll,
  onResetSearch,
  onRetry,
  onAdd,
  handlers,
  onMove,
  phone,
  onMore,
}: {
  state: State;
  categories: AdminCategory[];
  rows: TreeRow[];
  query: string;
  rootCount: number;
  expanded: Set<number>;
  onToggle: (id: number) => void;
  onExpandAll: () => void;
  onCollapseAll: () => void;
  onResetSearch: () => void;
  onRetry: () => void;
  onAdd: () => void;
  handlers: CategoryHandlers;
  onMove: (dragged: AdminCategory, target: AdminCategory, position: DropPosition) => void;
  phone: boolean;
  onMore: (category: AdminCategory) => void;
}) {
  if (state === "loading") {
    return (
      <div className="overflow-hidden rounded-xl border border-gray-100 bg-white shadow-sm">
        {Array.from({ length: 6 }, (_, index) => (
          <div
            key={index}
            className={`flex animate-pulse items-center gap-3 px-4 py-3 ${
              index > 0 ? "border-t border-gray-50" : ""
            }`}
          >
            <div className="size-5 shrink-0 rounded bg-gray-200" />
            <div className="size-7 shrink-0 rounded-md bg-gray-200" />
            <div className="h-3.5 rounded bg-gray-200" style={{ width: `${45 - index * 4}%` }} />
          </div>
        ))}
      </div>
    );
  }

  if (state === "error") {
    return (
      <div className="flex flex-col items-center justify-center gap-4 rounded-xl border border-gray-100 bg-white py-16 text-center shadow-sm">
        <span className="material-symbols-outlined text-5xl text-red-400">error_outline</span>
        <div className="flex flex-col gap-1">
          <p className="font-semibold text-neutral-text">Не удалось загрузить категории</p>
          <p className="text-sm text-neutral-text-secondary">
            Проверьте соединение и попробуйте снова.
          </p>
        </div>
        <button
          type="button"
          onClick={onRetry}
          className="flex items-center gap-2 text-sm font-semibold text-primary transition-colors hover:text-primary-dark"
        >
          <span className="material-symbols-outlined text-lg">refresh</span>
          Повторить
        </button>
      </div>
    );
  }

  if (categories.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center gap-5 rounded-xl border border-gray-100 bg-white py-20 text-center shadow-sm">
        <span className="flex size-24 items-center justify-center rounded-2xl bg-[#f0f2f4]">
          <span className="material-symbols-outlined text-[52px] text-gray-300">category</span>
        </span>
        <div className="flex flex-col gap-2">
          <p className="text-xl font-bold text-neutral-text">Категорий пока нет</p>
          <p className="max-w-sm text-sm text-neutral-text-secondary">
            Добавьте первую категорию, чтобы она появилась в каталоге.
          </p>
        </div>
        <button
          type="button"
          onClick={onAdd}
          className="flex h-10 items-center gap-2 rounded-lg bg-primary px-6 text-sm font-bold text-white shadow-sm transition-colors hover:bg-primary-dark"
        >
          <span className="material-symbols-outlined text-xl">add</span>
          Добавить категорию
        </button>
      </div>
    );
  }

  const subCount = categories.length - rootCount;

  return (
    <div className="overflow-hidden rounded-xl border border-gray-100 bg-white shadow-sm">
      <div className="flex flex-wrap items-center gap-3 border-b border-gray-100 px-4 py-3">
        <p className="whitespace-nowrap text-xs text-neutral-text-secondary">
          {num(rootCount)} корневых · {num(subCount)} подкатегорий
        </p>
        <p className="hidden items-center gap-1 text-xs text-gray-400 md:flex">
          <span className="material-symbols-outlined text-[14px]">drag_indicator</span>
          Тяните за ручку: выше или ниже это порядок, на категорию это вложенность
        </p>
        {phone ? null : (
          <div className="ml-auto flex shrink-0 items-center gap-3">
            <button
              type="button"
              onClick={onExpandAll}
              className="flex items-center gap-1 text-xs font-semibold text-primary transition-colors hover:text-primary-dark"
            >
              <span className="material-symbols-outlined text-base">unfold_more</span>
              Развернуть все
            </button>
            <button
              type="button"
              onClick={onCollapseAll}
              className="flex items-center gap-1 text-xs font-medium text-gray-500 transition-colors hover:text-gray-900"
            >
              <span className="material-symbols-outlined text-base">unfold_less</span>
              Свернуть все
            </button>
          </div>
        )}
      </div>

      {rows.length === 0 ? (
        <div className="flex flex-col items-center justify-center gap-4 py-16 text-center">
          <span className="material-symbols-outlined text-[52px] text-gray-300">search_off</span>
          <div className="flex flex-col gap-1">
            <p className="font-semibold text-neutral-text">Ничего не найдено</p>
            <p className="text-sm text-neutral-text-secondary">
              Попробуйте изменить поисковый запрос.
            </p>
          </div>
          <button
            type="button"
            onClick={onResetSearch}
            className="text-sm font-semibold text-primary transition-colors hover:text-primary-dark"
          >
            Сбросить поиск
          </button>
        </div>
      ) : phone ? (
        <CategoryList
          categories={categories}
          query={query}
          handlers={handlers}
          onMore={onMore}
          onMove={onMove}
        />
      ) : (
        <CategoryTree
          categories={categories}
          rows={rows}
          query={query}
          expanded={expanded}
          onToggle={onToggle}
          handlers={handlers}
          onMove={onMove}
        />
      )}
    </div>
  );
}

function SuggestionsView({
  suggestions,
  failed,
  categories,
  onRetry,
  onShowProducts,
  onDelete,
  onChanged,
}: {
  suggestions: CategorySuggestion[] | null;
  failed: boolean;
  categories: AdminCategory[];
  onRetry: () => void;
  onShowProducts: (suggestion: CategorySuggestion) => void;
  onDelete: (suggestion: CategorySuggestion) => void;
  onChanged: () => void;
}) {
  if (failed) {
    return (
      <div className="flex flex-col items-center justify-center gap-4 rounded-xl border border-gray-100 bg-white py-16 text-center shadow-sm">
        <span className="material-symbols-outlined text-5xl text-red-400">error_outline</span>
        <div className="flex flex-col gap-1">
          <p className="font-semibold text-neutral-text">Не удалось загрузить предложения</p>
          <p className="text-sm text-neutral-text-secondary">
            Это не значит, что их нет. Попробуйте ещё раз.
          </p>
        </div>
        <button
          type="button"
          onClick={onRetry}
          className="flex items-center gap-2 text-sm font-semibold text-primary transition-colors hover:text-primary-dark"
        >
          <span className="material-symbols-outlined text-lg">refresh</span>
          Повторить
        </button>
      </div>
    );
  }

  if (suggestions === null) {
    return (
      <div className="flex flex-col gap-3">
        {Array.from({ length: 3 }, (_, index) => (
          <div
            key={index}
            className="flex animate-pulse items-center gap-4 rounded-xl border border-gray-100 bg-white p-5 shadow-sm"
          >
            <div className="size-10 shrink-0 rounded-lg bg-gray-200" />
            <div className="flex-1 space-y-2">
              <div className="h-4 w-1/3 rounded bg-gray-200" />
              <div className="h-3 w-1/4 rounded bg-gray-200" />
            </div>
          </div>
        ))}
      </div>
    );
  }

  if (suggestions.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center gap-4 rounded-xl border border-gray-100 bg-white py-16 text-center shadow-sm">
        <span className="flex size-20 items-center justify-center rounded-2xl bg-green-50">
          <span className="material-symbols-outlined text-[44px] text-green-300">check_circle</span>
        </span>
        <div className="flex flex-col gap-1">
          <p className="font-semibold text-neutral-text">Нет предложенных категорий</p>
          <p className="text-sm text-neutral-text-secondary">Все предложения обработаны.</p>
        </div>
      </div>
    );
  }

  return (
    <SuggestionsPanel
      suggestions={suggestions}
      categories={categories}
      onShowProducts={onShowProducts}
      onDelete={onDelete}
      onChanged={onChanged}
    />
  );
}
