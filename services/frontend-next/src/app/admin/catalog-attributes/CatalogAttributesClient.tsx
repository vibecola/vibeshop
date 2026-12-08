"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import { AdminPage } from "@/components/admin/AdminPage";
import { CategoryCard } from "@/components/catalog-attributes/CategoryCard";
import { CategoryTree } from "@/components/catalog-attributes/CategoryTree";
import { Icon } from "@/components/icons";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { usePhone } from "@/components/cabinet/usePhone";
import { useUnsavedGuard } from "@/components/cabinet/useUnsavedGuard";
import { useToast } from "@/components/ui/Toast";
import { num, pluralWord } from "@/lib/format";
import {
  changeAttributeType,
  createAttribute,
  createColorValue,
  createPaletteColor,
  fetchCatalogTree,
  fetchColorPalette,
  FILTER_TYPE_BY_KIND,
  markValueCanonical,
  saveCategoryAttributes,
  type CatalogCategoryNode,
  type CatalogTree,
  type CategoryAttributeNode,
  type ColorPaletteEntry,
  type ColorValueInput,
  type DictionaryAttribute,
  type KindChoice,
} from "@/lib/catalog-attributes";
import { categoriesByAttribute, indexById, readiness } from "@/lib/catalog-attributes-logic";

/**
 * Характеристики категорий — /admin/catalog-attributes.
 *
 * Экран отвечает на один вопрос: какие характеристики нужны товарам каждой
 * категории для хорошего поиска и какого они типа. Значения у товаров
 * подберёт нейронка (NEC-430), отсюда ей нужен только этот список. Исключение
 * — цвет: hex знает человек, и значения цвета вписывают в выборе типа.
 *
 * Дерево и весь справочник — один запрос: узлов больше двухсот, а подбор ищет
 * по справочнику на экране, а не запросом на каждую букву.
 *
 * Правки набора копятся по категориям в `drafts` и не теряются при переходе по
 * дереву; уход со страницы спрашивает `useUnsavedGuard`. «Несохранено» — сравнение
 * снимков, а не флаг: флаг разошёлся бы с правдой, когда правку отменили руками.
 *
 * Тип характеристики — не часть набора, а её свойство на весь каталог. Он
 * уходит на сервер сразу, с вопросом, если характеристика стоит где-то ещё.
 */

type State = "loading" | "ready" | "error";

/** Набор в том виде, в каком его сравнивают и отправляют. */
function normalize(attributes: CategoryAttributeNode[]): string {
  return JSON.stringify(attributes.map((a, i) => [a.attribute_id, i]));
}

function bindingFrom(attribute: DictionaryAttribute): CategoryAttributeNode {
  return {
    attribute_id: attribute.id,
    name: attribute.name,
    value_type: attribute.value_type,
    kind: attribute.kind,
    unit: attribute.unit,
    filter_type: FILTER_TYPE_BY_KIND[attribute.kind],
    is_required: true,
    sort_order: 0,
    values_total: 0,
    values_canonical: 0,
    values_pending: 0,
    filled_count: 0,
  };
}

/**
 * Текст вопроса перед сменой типа или единицы: одна формула на оба случая,
 * иначе вторая копия разошлась бы с первой на следующей правке склонений.
 */
function changeConsequenceMessage(unitOnly: boolean, categories: number, products: number): string {
  const where = [
    categories > 0
      ? `в ${num(categories)} ${pluralWord(categories, "категории", "категориях", "категориях")}`
      : null,
    products > 0 ? `у ${num(products)} ${pluralWord(products, "товара", "товаров", "товаров")}` : null,
  ]
    .filter(Boolean)
    .join(" и ");
  const subject = unitOnly ? "Единица" : "Тип";
  const oldValuesNote = unitOnly ? "" : " Старые значения останутся, пока их не перепишет нейронка.";
  return `${subject} сменится везде: ${where}.${oldValuesNote}`;
}

export function CatalogAttributesClient() {
  const toast = useToast();
  const confirm = useConfirm();

  const [nodes, setNodes] = useState<CatalogCategoryNode[]>([]);
  const [dictionary, setDictionary] = useState<DictionaryAttribute[]>([]);
  const [state, setState] = useState<State>("loading");
  const [error, setError] = useState("");
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [drafts, setDrafts] = useState<Map<number, CategoryAttributeNode[]>>(new Map());
  const [saving, setSaving] = useState(false);
  /** Базовые цвета: общий справочник, один на весь каталог. */
  const [palette, setPalette] = useState<ColorPaletteEntry[]>([]);

  /**
   * На телефоне карточка не стоит под деревом, а открывается поверх него по
   * тапу: под двумястами узлами до неё было не долистать, и тап по категории
   * ничего заметного не делал. Выбор остаётся тем же `selectedId` — черновики
   * и точка «не сохранено» в дереве от экрана не зависят, — а флаг говорит
   * только, что карточка сейчас показана. «Назад» её закрывает без вопроса:
   * правки лежат в `drafts` и никуда не деваются, а уход со страницы, как и
   * прежде, спрашивает `useUnsavedGuard`. В историю браузера шаг не пишется
   * нарочно: «Назад» с несохранённым тогда ловила бы защита и спрашивала о
   * потере, которой нет.
   */
  const phone = usePhone();
  const [cardOpen, setCardOpen] = useState(false);

  const index = useMemo(() => indexById(nodes), [nodes]);
  const dictionaryById = useMemo(
    () => new Map(dictionary.map((attribute) => [attribute.id, attribute])),
    [dictionary],
  );
  const usage = useMemo(() => categoriesByAttribute(nodes), [nodes]);
  const selected = selectedId === null ? null : (index.get(selectedId) ?? null);

  const apply = useCallback((tree: CatalogTree) => {
    setNodes(tree.categories);
    setDictionary(tree.dictionary);
    setSelectedId((current) =>
      current !== null && tree.categories.some((n) => n.id === current)
        ? current
        : (tree.categories.find((n) => n.is_leaf && n.product_count > 0)?.id ??
          tree.categories[0]?.id ??
          null),
    );
  }, []);

  const load = useCallback(async () => {
    setState("loading");
    try {
      const [tree, colors] = await Promise.all([fetchCatalogTree(), fetchColorPalette()]);
      apply(tree);
      setPalette(colors);
      setState("ready");
    } catch (caught: unknown) {
      setError(caught instanceof Error ? caught.message : "Не удалось загрузить данные.");
      setState("error");
    }
  }, [apply]);

  /** Перечитать без заглушки загрузки: экран уже стоит, и мигать ему незачем. */
  const refresh = useCallback(async () => apply(await fetchCatalogTree()), [apply]);

  useEffect(() => {
    void load();
  }, [load]);

  const draftFor = (node: CatalogCategoryNode) => drafts.get(node.id) ?? node.attributes;

  const dirtyIds = useMemo(() => {
    const ids = new Set<number>();
    drafts.forEach((draft, id) => {
      const node = index.get(id);
      if (node && normalize(draft) !== normalize(node.attributes)) ids.add(id);
    });
    return ids;
  }, [drafts, index]);

  // По отличию от сохранённого, а не по наличию черновика: отменённая
  // руками правка черновик оставляет, а спрашивать о ней не о чем.
  useUnsavedGuard(dirtyIds.size > 0);

  const change = (node: CatalogCategoryNode, next: CategoryAttributeNode[]) => {
    setDrafts((prev) => {
      const copy = new Map(prev);
      if (normalize(next) === normalize(node.attributes)) copy.delete(node.id);
      else copy.set(node.id, next);
      return copy;
    });
  };

  /** Дописать в набор. Через функцию: после `await` замкнутый `drafts` устарел бы. */
  const append = (node: CatalogCategoryNode, binding: CategoryAttributeNode) => {
    setDrafts((prev) => {
      const base = prev.get(node.id) ?? node.attributes;
      const copy = new Map(prev);
      copy.set(node.id, [...base, { ...binding, sort_order: base.length }]);
      return copy;
    });
  };

  const reset = (node: CatalogCategoryNode) => {
    setDrafts((prev) => {
      const copy = new Map(prev);
      copy.delete(node.id);
      return copy;
    });
  };

  const save = async (node: CatalogCategoryNode) => {
    const draft = draftFor(node);
    setSaving(true);
    try {
      await saveCategoryAttributes(
        node.id,
        draft.map((a, i) => ({ attribute_id: a.attribute_id, is_required: true, sort_order: i })),
      );
      reset(node);
      toast("Сохранено");
      try {
        await refresh();
      } catch {
        toast("Сохранено, но экран не обновился. Обновите страницу.", "error");
      }
    } catch (caught: unknown) {
      toast(caught instanceof Error ? caught.message : "Не удалось сохранить.", "error");
    } finally {
      setSaving(false);
    }
  };

  /**
   * Значения цвета, вписанные руками в выборе типа.
   *
   * Каждое сразу входит в список для нейронки: выгрузка `/internal/catalog-spec`
   * отдаёт только отмеченные значения, и без отметки вписанный цвет до неё не
   * дошёл бы. Упавшее значение называем по имени: молчание про него выглядело
   * бы как «сохранилось».
   */
  const sendColorValues = async (attributeId: number, values: ColorValueInput[] | undefined) => {
    for (const value of values ?? []) {
      try {
        const created = await createColorValue(attributeId, value);
        await markValueCanonical(created.id);
      } catch (caught: unknown) {
        toast(
          caught instanceof Error
            ? caught.message
            : `Не удалось добавить «${value.display_value}».`,
          "error",
        );
      }
    }
  };

  /** Новый базовый цвет в общий справочник. `null` — сервер отказал. */
  const addPaletteColor = async (input: {
    name: string;
    hex: string;
  }): Promise<ColorPaletteEntry | null> => {
    try {
      const created = await createPaletteColor({
        name: input.name,
        hex_code: input.hex,
        sort_order: palette.reduce((max, color) => Math.max(max, color.sort_order), 0) + 1,
      });
      setPalette((prev) => [...prev, created]);
      return created;
    } catch (caught: unknown) {
      toast(
        caught instanceof Error ? caught.message : "Не удалось добавить базовый цвет.",
        "error",
      );
      return null;
    }
  };

  const changeType = async (
    attribute: DictionaryAttribute,
    choice: KindChoice,
  ): Promise<boolean> => {
    const kindChanged = choice.kind !== attribute.kind;
    const unitChanged = (choice.unit ?? null) !== (attribute.unit ?? null);
    if (!kindChanged && !unitChanged) return true;

    const unitOnly = !kindChanged;
    const categories = usage.get(attribute.id) ?? 0;
    if (categories > 0 || attribute.product_count > 0) {
      const ok = await confirm({
        title: unitOnly ? `Сменить единицу «${attribute.name}»?` : `Сменить тип «${attribute.name}»?`,
        message: changeConsequenceMessage(unitOnly, categories, attribute.product_count),
        confirmLabel: unitOnly ? "Сменить единицу" : "Сменить тип",
      });
      if (!ok) return false;
    }
    setSaving(true);
    try {
      await changeAttributeType(attribute.id, choice);
      await sendColorValues(attribute.id, choice.values);
      toast(unitOnly ? "Единица сменена" : "Тип сменён");
      try {
        await refresh();
      } catch {
        toast(
          unitOnly
            ? "Единица сменена, но экран не обновился. Обновите страницу."
            : "Тип сменён, но экран не обновился. Обновите страницу.",
          "error",
        );
      }
      return true;
    } catch (caught: unknown) {
      toast(
        caught instanceof Error
          ? caught.message
          : unitOnly
            ? "Не удалось сменить единицу."
            : "Не удалось сменить тип.",
        "error",
      );
      return false;
    } finally {
      setSaving(false);
    }
  };

  const adopt = async (
    node: CatalogCategoryNode,
    attribute: DictionaryAttribute,
    choice: KindChoice,
  ) => {
    if (!(await changeType(attribute, choice))) return;
    append(
      node,
      bindingFrom({ ...attribute, kind: choice.kind, value_type: choice.kind, unit: choice.unit }),
    );
  };

  const create = async (node: CatalogCategoryNode, input: { name: string } & KindChoice) => {
    setSaving(true);
    try {
      const created = await createAttribute({
        name: input.name,
        value_type: input.kind,
        unit: input.unit,
        filter_type: FILTER_TYPE_BY_KIND[input.kind],
      });
      await sendColorValues(created.id, input.values);
      const entry: DictionaryAttribute = {
        id: created.id,
        name: created.name,
        value_type: created.value_type,
        kind: input.kind,
        unit: created.unit,
        product_count: 0,
      };
      setDictionary((prev) => [...prev, entry]);
      append(node, bindingFrom(entry));
    } catch (caught: unknown) {
      toast(caught instanceof Error ? caught.message : "Не удалось создать характеристику.", "error");
    } finally {
      setSaving(false);
    }
  };

  const leaves = nodes.filter((n) => n.is_leaf);
  // Что осталось сделать: категории с товарами, которым нейронке спросить не о чем.
  const withoutSet = leaves.filter((n) => n.product_count > 0 && readiness(n, index) === null).length;
  const productsInGroups = nodes
    .filter((n) => !n.is_leaf)
    .reduce((sum, n) => sum + n.product_count, 0);

  /**
   * Карточка категории одна на оба дерева: на широком экране она стоит рядом
   * с деревом, на телефоне — поверх него. Собирается функцией, а не вторым
   * JSX, чтобы два десятка обработчиков не разошлись между экранами.
   */
  const card = (node: CatalogCategoryNode) => (
    <CategoryCard
      key={node.id}
      node={node}
      index={index}
      draft={draftFor(node)}
      dictionary={dictionary}
      dictionaryById={dictionaryById}
      usage={usage}
      dirty={dirtyIds.has(node.id)}
      saving={saving}
      onChange={(next) => change(node, next)}
      onSave={() => void save(node)}
      onReset={() => reset(node)}
      onGoTo={setSelectedId}
      onPick={(attribute) => append(node, bindingFrom(attribute))}
      onAdopt={(attribute, choice) => void adopt(node, attribute, choice)}
      onCreate={(input) => void create(node, input)}
      onChangeType={changeType}
      palette={palette}
      onCreatePaletteColor={addPaletteColor}
      onValuesChanged={() => {
        // Счётчики на кнопках «Значения» и заполненность — из дерева.
        // Не перечиталось — не беда: решение уже сохранено.
        void refresh().catch(() => undefined);
      }}
    />
  );

  return (
    <AdminPage
      title="Характеристики категорий"
      description="Какие характеристики нужны товарам каждой категории для хорошего поиска"
    >
      {state === "loading" ? (
        <p className="text-sm text-neutral-text-secondary">Загружаем дерево категорий…</p>
      ) : null}

      {state === "error" ? (
        <div className="flex flex-col items-start gap-3 rounded-xl border border-neutral-200 bg-white p-6">
          <p className="flex items-center gap-2 text-sm text-neutral-text">
            <Icon name="error" className="text-red-500" style={{ fontSize: 18 }} />
            {error}
          </p>
          <button
            type="button"
            onClick={() => void load()}
            className="rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-white transition-opacity hover:opacity-90"
          >
            Повторить
          </button>
        </div>
      ) : null}

      {state === "ready" ? (
        <>
          <div className="flex flex-wrap gap-x-6 gap-y-2 rounded-xl border border-neutral-200 bg-white px-4 py-3 text-sm text-neutral-text-secondary">
            <span>
              Категорий с товарами: <b className="text-neutral-text">{num(leaves.length)}</b>
            </span>
            <span>
              Товаров в них:{" "}
              <b className="text-neutral-text">
                {num(leaves.reduce((sum, n) => sum + n.product_count, 0))}
              </b>
            </span>
            <span>
              Без набора характеристик: <b className="text-neutral-text">{num(withoutSet)}</b>
            </span>
            {productsInGroups > 0 ? (
              <span className="text-amber-700">
                Товаров прямо в группах: <b>{num(productsInGroups)}</b>. Нейронка их пропустит,
                пока их не разложат по категориям.
              </span>
            ) : null}
          </div>

          <div className="flex flex-col gap-4 lg:flex-row lg:items-start">
            <aside className="rounded-xl border border-neutral-200 bg-white p-3 lg:sticky lg:top-4 lg:max-h-[calc(100vh-6rem)] lg:w-80 lg:shrink-0 lg:overflow-y-auto">
              <CategoryTree
                nodes={nodes}
                index={index}
                selectedId={selectedId}
                dirtyIds={dirtyIds}
                onSelect={(id) => {
                  setSelectedId(id);
                  setCardOpen(true);
                }}
              />
            </aside>

            {phone ? (
              cardOpen && selected ? (
                <section
                  aria-label={selected.name}
                  className="fixed inset-x-0 top-0 bottom-[var(--vv-bottom)] z-50 flex flex-col bg-white"
                >
                  <header className="flex items-center gap-1 border-b border-neutral-200 px-2 py-1.5 pt-[calc(0.375rem+env(safe-area-inset-top))]">
                    <button
                      type="button"
                      onClick={() => setCardOpen(false)}
                      aria-label="Назад к дереву категорий"
                      className="flex size-10 shrink-0 items-center justify-center rounded-lg text-neutral-text-secondary transition-colors hover:bg-neutral-100"
                    >
                      <Icon name="arrow_back" style={{ fontSize: 24 }} />
                    </button>
                    <h2 className="min-w-0 flex-1 truncate text-[15px] font-bold text-neutral-text">
                      {selected.name}
                    </h2>
                  </header>
                  {/* Прокручивается тело, а не экран: полоса сохранения в
                      карточке липнет к его нижнему краю, и `overscroll-contain`
                      не даёт жесту утащить страницу с деревом под ней. */}
                  <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 pt-3">
                    {card(selected)}
                  </div>
                </section>
              ) : null
            ) : (
              <section className="min-w-0 flex-1 rounded-xl border border-neutral-200 bg-white p-4 md:p-5">
                {selected ? (
                  card(selected)
                ) : (
                  <p className="text-sm text-neutral-text-secondary">Выберите категорию слева.</p>
                )}
              </section>
            )}
          </div>
        </>
      ) : null}
    </AdminPage>
  );
}
