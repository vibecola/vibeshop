"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import { CategorySheet } from "@/components/catalog-import/CategorySheet";
import { Icon } from "@/components/icons/Icon";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import { formatNumber, pluralize } from "@/lib/catalog-import";
import type { ImportScope } from "@/lib/catalog-import-scope";
import {
  buildCategoryTree,
  fetchCatalogCategories,
  fetchMappings,
  lastSeenLabel,
  pathsById,
  saveMapping,
  saveMappingsBatch,
  splitSourcePath,
  type CatalogCategory,
  type CategoryMapping,
} from "@/lib/category-mappings";
import { fetchPlacement, fetchPlacementSummary, type PlacementTotals } from "@/lib/category-placement";
import {
  inSectionLine,
  placeHref,
  productsInSectionsTitle,
  retargetMessage,
  sectionIds,
  sectionsBannerText,
  summaryByFolder,
  unmapMessage,
  type FolderSection,
} from "@/lib/category-placement-logic";
import { adminProductScope, cabinetProductScope, type ProductScope } from "@/lib/product-scope";
import { searchFolderPreview, type ProductDoc } from "@/lib/products";

/**
 * Очередь категорий: тело `/catalog-import/mapping` и его админского близнеца
 * (NEC-544). Различие целиком в `ImportScope`.
 *
 * Замена `companies/catalog_mapping.html` + `catalog-mapping.js` (802 строки).
 * Устройство очереди и разбор пути поставщика оттуда сохранены: они правильные.
 * Переделано то, что разъезжалось с остальным кабинетом:
 *
 *   • выбор категории теперь `BottomSheet`, а не выезжающая справа панель на
 *     470px: на телефоне она занимала весь экран и закрывалась только
 *     крестиком, без жеста, которым закрывается всё остальное в кабинете;
 *   • вместо страниц по восемь строк одна кнопка «Показать ещё»: две кнопки
 *     листания со счётчиком «9–16 из 137» отвечали на вопрос, которого никто
 *     не задавал, а на телефоне занимали целую строку;
 *   • тон. Прежний экран называл очередь очередью, но соседний экран импорта
 *     считал те же строки ошибками. Теперь оба говорят одно: это не ошибка.
 */

type Props = {
  scope: ImportScope;
  /** Крошки над заголовком. Кабинету не нужны, админке нужны. */
  breadcrumbs?: React.ReactNode;
  /**
   * Строка под заголовком.
   *
   * Единственное место экрана, которое обращается к человеку: компании это
   * «ваша выгрузка», админу — «выгрузка компании». Всё остальное сказано так,
   * чтобы годиться обоим, и переводить каждую подпись на два лица не пришлось.
   */
  intro: string;
};

/** По сколько строк показываем за раз. */
const PAGE = 12;

type Tab = "pending" | "mapped";
type Sort = "count" | "recent";

export function MappingQueue({ scope, breadcrumbs, intro }: Props) {
  const toast = useToast();
  const confirm = useConfirm();

  const [rows, setRows] = useState<CategoryMapping[]>([]);
  const [flat, setFlat] = useState<CatalogCategory[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState("");
  const [tab, setTab] = useState<Tab>("pending");
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState<Sort>("count");
  const [shown, setShown] = useState(PAGE);
  const [picking, setPicking] = useState<CategoryMapping | null>(null);
  const [previews, setPreviews] = useState<ProductDoc[]>([]);
  const [saving, setSaving] = useState(false);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  // Папки, чьи товары лежат в общих разделах, а не на полках. `null` — не
  // посчитали: тогда ни плашек, ни «все на полках», чтобы не обещать зря.
  const [sectionsByFolder, setSectionsByFolder] = useState<Map<string, FolderSection> | null>(null);
  // Сколько товаров открытой папки следуют за ней и сколько разложены руками.
  // Нужно, чтобы смена полки и возврат в очередь назвали последствия числами.
  const [pickingTotals, setPickingTotals] = useState<PlacementTotals | null>(null);

  // Область поиска товаров: кабинет берёт компанию из сессии, админка —
  // из адреса. Строится из `ImportScope`, а не хранится отдельным пропом —
  // одна и та же компания, два разных типа адреса.
  const productScope: ProductScope = useMemo(
    () =>
      scope.pathCompanyId == null
        ? cabinetProductScope()
        : adminProductScope(scope.pathCompanyId),
    [scope.pathCompanyId],
  );

  const load = useCallback(async () => {
    try {
      setRows(await fetchMappings(scope));
      setError("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Не удалось получить очередь.");
    } finally {
      setLoaded(true);
    }
  }, [scope]);

  useEffect(() => {
    void load();
  }, [load]);

  // `?show=sections` ведёт с пульта прямо к папкам, чьи товары в разделах. Они
  // живут на «Разобрано», а по умолчанию открыта соседняя вкладка: человек,
  // пришедший по жёлтой карточке, не должен искать, где тут жёлтое.
  useEffect(() => {
    if (new URLSearchParams(window.location.search).get("show") === "sections") {
      setTab("mapped");
    }
  }, []);

  const loadSummary = useCallback(async () => {
    try {
      setSectionsByFolder(summaryByFolder(await fetchPlacementSummary(scope)));
    } catch {
      setSectionsByFolder(null);
    }
  }, [scope]);

  useEffect(() => {
    void loadSummary();
  }, [loadSummary]);

  // Каталог категорий грузится отдельно от очереди намеренно: он нужен только
  // для выбора, и его недоступность не повод прятать саму очередь.
  useEffect(() => {
    let stopped = false;
    void fetchCatalogCategories()
      .then((list) => {
        if (!stopped) setFlat(list);
      })
      .catch(() => {
        if (!stopped) setFlat([]);
      });
    return () => {
      stopped = true;
    };
  }, []);

  const tree = useMemo(() => buildCategoryTree(flat), [flat]);
  const paths = useMemo(() => pathsById(flat), [flat]);
  const sections = useMemo(() => sectionIds(flat), [flat]);

  const pending = useMemo(() => rows.filter((row) => row.target_category_id == null), [rows]);
  const mapped = useMemo(() => rows.filter((row) => row.target_category_id != null), [rows]);

  const list = useMemo(() => {
    const query = search.trim().toLowerCase();
    let result = (tab === "pending" ? pending : mapped).slice();
    if (query) {
      result = result.filter((row) => {
        const source = row.source_path_raw.toLowerCase();
        const target =
          row.target_category_id == null
            ? ""
            : (paths.get(row.target_category_id) ?? "").toLowerCase();
        return source.includes(query) || target.includes(query);
      });
    }
    // «По дате» — это порядок ответа сервера (last_seen_at DESC), поэтому у
    // него своей сортировки нет: пересортировать уже отсортированное значило
    // бы завести вторую правду о том, что считается свежим.
    if (tab === "pending" && sort === "count") {
      result.sort((a, b) => b.product_count - a.product_count);
    }
    // На «Разобрано» первыми стоят папки, у которых товары лежат в разделе:
    // это единственная работа на вкладке, и искать её среди сотни готовых
    // строк не нужно. Внутри групп порядок сервера сохраняется.
    if (tab === "mapped" && sectionsByFolder) {
      const weight = (row: CategoryMapping) =>
        (sectionsByFolder.get(row.source_path_norm)?.products ?? 0) > 0 ? 0 : 1;
      result.sort((a, b) => weight(a) - weight(b));
    }
    return result;
  }, [tab, sort, search, pending, mapped, paths, sectionsByFolder]);

  useEffect(() => {
    setShown(PAGE);
  }, [tab, sort, search]);

  // Выбор — состояние списка, а не строк: смена вкладки или поиска меняет,
  // какие строки вообще видны, и отметки о невидимых строках были бы либо
  // молча забыты панелью внизу, либо, того хуже, применились бы к папке,
  // которую человек уже не видит на экране.
  useEffect(() => setSelected(new Set()), [tab, search]);

  // Превью грузятся только при открытой шторке и только для нужной папки:
  // список очереди может быть длинным, и запрос на каждую строку заранее
  // никому не нужен. Пустой ряд, пока ответа нет — шторка открытие не ждёт.
  useEffect(() => {
    if (!picking) {
      setPreviews([]);
      return;
    }
    let stopped = false;
    setPreviews([]);
    void searchFolderPreview(picking.source_path_norm, productScope, 5)
      .then((list) => {
        if (!stopped) setPreviews(list);
      })
      .catch(() => {
        if (!stopped) setPreviews([]);
      });
    return () => {
      stopped = true;
    };
  }, [picking, productScope]);

  useEffect(() => {
    setPickingTotals(null);
    if (!picking || picking.target_category_id == null) return;
    let stopped = false;
    void fetchPlacement(scope, picking.source_path_norm)
      .then((overview) => {
        if (!stopped) setPickingTotals(overview.totals);
      })
      .catch(() => {
        if (!stopped) setPickingTotals(null);
      });
    return () => {
      stopped = true;
    };
  }, [picking, scope]);

  const sectionPreview = useCallback(
    async (sectionId: number) => {
      if (!picking) return null;
      const overview = await fetchPlacement(scope, picking.source_path_norm, sectionId);
      return {
        waiting: overview.totals.waiting,
        suggested: overview.suggestions.reduce((sum, item) => sum + item.groups.length, 0),
      };
    },
    [picking, scope],
  );

  const waitingProducts = pending.reduce((sum, row) => sum + (row.product_count || 0), 0);

  // Одна папка с товарами в разделе: карточка-задача ведёт прямо на её
  // раскладку. Несколько: на вкладку, где они стоят первыми.
  const sectionTask = useMemo(() => {
    if (!sectionsByFolder || sectionsByFolder.size === 0) return null;
    const entries = [...sectionsByFolder.entries()];
    const productsCount = entries.reduce((sum, [, item]) => sum + item.products, 0);
    const single = entries.length === 1 ? entries[0] : null;
    const singleRow = single ? rows.find((row) => row.source_path_norm === single[0]) : null;
    return {
      folders: entries.length,
      productsCount,
      single:
        single && singleRow
          ? { folder: singleRow.source_path_raw, section: single[1].path, href: placeHref(scope, single[0]) }
          : null,
    };
  }, [sectionsByFolder, rows, scope]);

  async function pick(row: CategoryMapping, categoryId: number) {
    const totals = row.target_category_id != null ? pickingTotals : null;
    if (totals && totals.manual > 0 && categoryId !== row.target_category_id) {
      const ok = await confirm({
        title: "Сменить полку папки?",
        message: retargetMessage(totals.following, totals.manual),
        confirmLabel: "Сменить",
        icon: "category",
      });
      if (!ok) return;
    }
    setSaving(true);
    try {
      await saveMapping(scope, row.source_path_raw, categoryId);
      setRows((prev) =>
        prev.map((item) =>
          item.id === row.id ? { ...item, target_category_id: categoryId } : item,
        ),
      );
      setPicking(null);
      if (sections.has(categoryId)) {
        // Товары папки теперь в разделе: сразу туда, где их раскладывают.
        // Уведомление успевает показаться до перехода и объясняет, куда мы ушли.
        toast("Товары папки в общем разделе. Разложите их по полкам.");
        window.location.assign(placeHref(scope, row.source_path_norm));
        return;
      }
      toast("Категория выбрана. Товары этой папки уже на своей полке.");
      void loadSummary();
    } catch (e) {
      toast(e instanceof Error ? e.message : "Не удалось сохранить.", "error");
    } finally {
      setSaving(false);
    }
  }

  async function unmap(row: CategoryMapping) {
    const ok = await confirm({
      title: "Вернуть путь в очередь?",
      message: pickingTotals
        ? unmapMessage(pickingTotals.following, pickingTotals.manual)
        : "Товары, которые следуют за папкой, уйдут с витрины. Разложенные вами останутся на полках.",
      confirmLabel: "Вернуть в очередь",
      // Не `danger`: красная кнопка и корзина в этом диалоге означают
      // необратимое, а путь возвращается в очередь и выбирается заново в два
      // нажатия. Последствие названо словами, пугать значком нечем.
      icon: "link_off",
    });
    if (!ok) return;
    setSaving(true);
    try {
      await saveMapping(scope, row.source_path_raw, null);
      setRows((prev) =>
        prev.map((item) =>
          item.id === row.id ? { ...item, target_category_id: null } : item,
        ),
      );
      setPicking(null);
      toast("Путь вернулся в очередь.");
      void loadSummary();
    } catch (e) {
      toast(e instanceof Error ? e.message : "Не удалось снять связь.", "error");
    } finally {
      setSaving(false);
    }
  }

  async function unmapSelected() {
    const chosen = mapped.filter((row) => selected.has(row.id));
    if (chosen.length === 0) return;
    const total = chosen.reduce((sum, row) => sum + (row.product_count || 0), 0);
    const ok = await confirm({
      title: `Вернуть ${formatNumber(chosen.length)} ${pluralize(chosen.length, ["папку", "папки", "папок"])} в очередь?`,
      message:
        total > 0
          ? `Снимем с витрины товары, которые следуют за папками: до ${formatNumber(total)}. Разложенные вами останутся на полках.`
          : "Товары, которые следуют за папками, уйдут с витрины. Разложенные вами останутся на полках.",
      confirmLabel: "Вернуть в очередь",
      icon: "link_off",
    });
    if (!ok) return;
    setSaving(true);
    try {
      await saveMappingsBatch(scope, chosen.map((row) => row.source_path_raw), null);
      const ids = new Set(chosen.map((row) => row.id));
      setRows((prev) =>
        prev.map((item) => (ids.has(item.id) ? { ...item, target_category_id: null } : item)),
      );
      setSelected(new Set());
      toast("Папки вернулись в очередь.");
    } catch (e) {
      toast(e instanceof Error ? e.message : "Не удалось вернуть.", "error");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="mx-auto flex w-full max-w-5xl flex-col gap-5 px-4 py-6">
      {breadcrumbs}

      <header className="min-w-0">
        <a
          href={scope.dashboardHref}
          className="mb-2 inline-flex items-center gap-1.5 text-sm font-bold text-primary hover:underline"
        >
          <Icon name="arrow_back" className="text-lg" />
          К импорту каталога
        </a>
        <h1 className="text-2xl font-bold leading-tight text-neutral-text sm:text-3xl">
          Куда положить товары
        </h1>
        <p className="mt-2 max-w-2xl text-[15px] leading-relaxed text-neutral-text-secondary">
          {intro}
        </p>
        {loaded && pending.length > 0 ? (
          <Waiting count={pending.length} products={waitingProducts} />
        ) : null}
      </header>

      {error ? (
        <p className="flex items-start gap-2 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900">
          <Icon name="cloud_off" className="mt-0.5 shrink-0 text-base" />
          {error}
        </p>
      ) : null}

      {sectionTask ? (
        <SectionsTask
          folders={sectionTask.folders}
          productsCount={sectionTask.productsCount}
          single={sectionTask.single}
          onShow={() => {
            setTab("mapped");
            setSearch("");
          }}
        />
      ) : null}

      <div className="flex gap-1 border-b border-neutral-border">
        <TabButton
          active={tab === "pending"}
          count={pending.length}
          label="Ждут ответа"
          onClick={() => setTab("pending")}
        />
        <TabButton
          active={tab === "mapped"}
          count={mapped.length}
          label="Разобрано"
          onClick={() => setTab("mapped")}
        />
      </div>

      {rows.length > 0 ? (
        <div className="flex flex-wrap items-center gap-3">
          <div className="relative min-w-[220px] flex-1 md:max-w-md">
            <Icon
              name="search"
              className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[19px] text-gray-400"
            />
            <input
              type="text"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Найти папку поставщика"
              autoComplete="off"
              className="h-11 w-full rounded-lg border border-neutral-border bg-white pl-10 pr-3 text-sm outline-none focus:border-primary"
            />
          </div>
          {tab === "pending" ? (
            <div className="flex rounded-lg bg-gray-100 p-0.5">
              <SortButton active={sort === "count"} onClick={() => setSort("count")}>
                Где больше товаров
              </SortButton>
              <SortButton active={sort === "recent"} onClick={() => setSort("recent")}>
                Недавние
              </SortButton>
            </div>
          ) : null}
          {tab === "mapped" && list.length > 0 ? (
            <button
              type="button"
              onClick={() =>
                setSelected((prev) =>
                  prev.size === list.length ? new Set() : new Set(list.map((row) => row.id)),
                )
              }
              className="text-sm font-bold text-primary hover:underline"
            >
              {selected.size === list.length ? "Снять выбор" : "Выбрать все"}
            </button>
          ) : null}
        </div>
      ) : null}

      {!loaded ? (
        <Skeleton />
      ) : list.length === 0 ? (
        <Empty tab={tab} searching={Boolean(search.trim())} onReset={() => setSearch("")} />
      ) : (
        <div className="flex flex-col gap-2.5">
          {list.slice(0, shown).map((row) => (
            <Row
              key={row.id}
              row={row}
              scope={scope}
              targetPath={
                row.target_category_id == null
                  ? null
                  : (paths.get(row.target_category_id) ??
                    `категория №${row.target_category_id}`)
              }
              selectable={tab === "mapped"}
              isSection={row.target_category_id != null && sections.has(row.target_category_id)}
              section={sectionsByFolder?.get(row.source_path_norm) ?? null}
              summaryKnown={sectionsByFolder !== null}
              placeHref={placeHref(scope, row.source_path_norm)}
              checked={selected.has(row.id)}
              onToggle={() =>
                setSelected((prev) => {
                  const next = new Set(prev);
                  if (next.has(row.id)) next.delete(row.id);
                  else next.add(row.id);
                  return next;
                })
              }
              onPick={() => setPicking(row)}
            />
          ))}
          {list.length > shown ? (
            <button
              type="button"
              onClick={() => setShown((prev) => prev + PAGE)}
              className="mt-1 inline-flex h-11 items-center justify-center gap-2 self-center rounded-lg border border-neutral-border bg-white px-5 text-sm font-bold text-neutral-text hover:bg-gray-50"
            >
              Показать ещё {formatNumber(Math.min(PAGE, list.length - shown))}
            </button>
          ) : null}
        </div>
      )}

      {tab === "mapped" && selected.size > 0 ? (
        <div className="sticky bottom-4 z-20 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-neutral-border bg-white p-3 shadow-lg">
          <span className="text-sm font-bold text-neutral-text">
            Выбрано: {formatNumber(selected.size)}
          </span>
          <button
            type="button"
            onClick={() => void unmapSelected()}
            disabled={saving}
            className="inline-flex h-11 items-center gap-2 rounded-lg border border-neutral-border px-4 text-sm font-bold text-rose-700 hover:bg-rose-50 disabled:opacity-40"
          >
            <Icon name="link_off" className="text-lg" />
            Вернуть в очередь ({formatNumber(selected.size)})
          </button>
        </div>
      ) : null}

      <CategorySheet
        open={picking !== null}
        onClose={() => setPicking(null)}
        sourceParts={picking ? splitSourcePath(picking.source_path_raw) : []}
        previews={previews}
        tree={tree}
        flat={flat}
        currentId={picking?.target_category_id ?? null}
        saving={saving}
        sectionPreview={sectionPreview}
        onPick={(categoryId) => {
          if (picking) void pick(picking, categoryId);
        }}
        onUnmap={() => {
          if (picking) void unmap(picking);
        }}
      />
    </div>
  );
}

/**
 * Сколько всего ждёт.
 *
 * Единственное место в разделе, где сумма «столько товаров ждёт» осмысленна:
 * здесь счёт по КАТЕГОРИИ, категория у товара одна. На карточках источников
 * тот же товар, который тянут две ленты, посчитан дважды, и суммы там больше.
 * Это не расхождение, а разные вопросы.
 *
 * Ноль в `product_count` означает «сервер не посчитал», а не «товаров нет»:
 * строки очереди, заведённые до NEC-540, несут ноль. Поэтому при нулевой сумме
 * считаем папки, а не выдумываем товары.
 */
function Waiting({ count, products }: { count: number; products: number }) {
  // Строкой под вступлением, а не жёлтой плашкой. Это не ошибка, и жёлтый
  // здесь занят настоящей работой: товарами, лежащими в разделах. Две
  // одинаковые плашки подряд читались как два предупреждения об одном.
  return (
    <p className="mt-3 flex max-w-2xl items-start gap-2 text-sm leading-relaxed text-neutral-text-secondary">
      <Icon name="info" className="mt-0.5 shrink-0 text-base text-primary" />
      <span>
        <b className="font-semibold text-neutral-text">
          {products > 0
            ? `${formatNumber(products)} ${pluralize(products, ["товар", "товара", "товаров"])} в ${formatNumber(count)} ${pluralize(count, ["папке", "папках", "папках"])}`
            : `${formatNumber(count)} ${pluralize(count, ["папка", "папки", "папок"])}`}
        </b>{" "}
        {products > 0 ? "пока не видны покупателям." : "пока без полки."} Это не ошибка импорта.
        Выберите полку — и товары, кроме черновиков, появятся на витрине.
      </span>
    </p>
  );
}

/**
 * Папки, чьи товары лежат в общих разделах: карточка-задача с кнопкой.
 *
 * Жёлтым, потому что это единственная работа на экране, где товары уже на
 * витрине, но не там, где их ищут. Прежняя плашка говорила «откройте папку с
 * жёлтой отметкой», а отметка стояла на другой вкладке: до неё не доходили.
 * Теперь кнопка ведёт прямо к раскладке одной папки, а если папок несколько,
 * открывает вкладку, где они стоят первыми.
 */
function SectionsTask({
  folders,
  productsCount,
  single,
  onShow,
}: {
  folders: number;
  productsCount: number;
  single: { folder: string; section: string; href: string } | null;
  onShow: () => void;
}) {
  const button =
    "inline-flex h-11 shrink-0 items-center justify-center gap-2 rounded-lg bg-primary px-4 text-sm font-bold text-white hover:bg-primary/90";
  return (
    <section className="flex flex-col gap-4 rounded-2xl border border-amber-200 bg-amber-50 p-4 sm:flex-row sm:items-center sm:p-5">
      <span className="flex size-11 shrink-0 items-center justify-center rounded-xl bg-amber-100 text-amber-700">
        <Icon name="warning" className="text-2xl" />
      </span>
      <div className="min-w-0 flex-1">
        <p className="text-[15px] font-bold text-neutral-text">{productsInSectionsTitle(productsCount, folders)}</p>
        <p className="mt-1 text-sm leading-relaxed text-neutral-text-secondary">
          {sectionsBannerText(folders, single)} Покупатели ищут товары на полках и эти не найдут.
          Для многих полка уже подобрана: осталось подтвердить.
        </p>
      </div>
      {single ? (
        <a href={single.href} className={button}>
          <Icon name="playlist_add_check" className="text-lg" />
          Разложить по полкам
        </a>
      ) : (
        <button type="button" onClick={onShow} className={button}>
          Показать папки
          <Icon name="arrow_forward" className="text-lg" />
        </button>
      )}
    </section>
  );
}

function TabButton({
  active,
  count,
  label,
  onClick,
}: {
  active: boolean;
  count: number;
  label: string;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`-mb-px inline-flex items-center gap-2 border-b-2 px-1.5 pb-3 pt-2.5 text-sm font-bold transition-colors ${
        active
          ? "border-primary text-primary"
          : "border-transparent text-neutral-text-secondary hover:text-neutral-text"
      }`}
    >
      {label}
      <span
        className={`inline-flex h-5 min-w-[22px] items-center justify-center rounded-full px-1.5 text-xs font-extrabold ${
          active ? "bg-primary text-white" : "bg-gray-100 text-neutral-text-secondary"
        }`}
      >
        {formatNumber(count)}
      </span>
    </button>
  );
}

function SortButton({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`rounded-md px-3 py-1.5 text-xs font-bold transition-all ${
        active ? "bg-white text-neutral-text shadow-sm" : "text-neutral-text-secondary"
      }`}
    >
      {children}
    </button>
  );
}

function Row({
  row,
  scope,
  targetPath,
  selectable,
  isSection,
  section,
  summaryKnown,
  placeHref: placeUrl,
  checked,
  onToggle,
  onPick,
}: {
  row: CategoryMapping;
  scope: ImportScope;
  targetPath: string | null;
  /** Флажок слева виден только на «Разобрано» — там и живёт массовый возврат. */
  selectable: boolean;
  /** Цель папки — раздел, а не полка. */
  isSection: boolean;
  /** Сколько товаров папки лежат в разделах. `null` — нет таких или не посчитали. */
  section: FolderSection | null;
  /** Сводка пришла. Без неё не говорим «все на полках». */
  summaryKnown: boolean;
  placeHref: string;
  checked: boolean;
  onToggle: () => void;
  onPick: () => void;
}) {
  const parts = splitSourcePath(row.source_path_raw);
  const seen = lastSeenLabel(row.last_seen_at);
  // Товары папки лежат в разделе: строка подсвечена и получает свою кнопку.
  // Мелкая плашка под путём терялась среди готовых строк, а это единственная
  // работа на вкладке «Разобрано».
  const needsPlacing = Boolean(section && section.products > 0);

  return (
    <div
      className={`flex flex-wrap items-center gap-3 rounded-xl border px-4 py-3.5 ${
        needsPlacing ? "border-amber-200 bg-amber-50/60" : "border-neutral-border bg-white"
      }`}
    >
      {selectable ? (
        <button
          type="button"
          role="checkbox"
          aria-checked={checked}
          aria-label="Выбрать папку"
          onClick={onToggle}
          className="shrink-0 text-primary"
        >
          <Icon name={checked ? "check_box" : "check_box_outline_blank"} className="text-[22px]" />
        </button>
      ) : null}

      <div className="min-w-0 basis-full sm:basis-0 sm:flex-1">
        <SourcePath parts={parts} muted={targetPath !== null} />

        {targetPath !== null ? (
          <>
            <div className="mt-1.5 flex items-center gap-1.5">
              <Icon name="arrow_forward" className="text-lg text-primary" />
              <span className="min-w-0 truncate rounded-lg border border-primary/20 bg-primary/5 px-2.5 py-1 text-[13px] font-bold text-primary">
                {targetPath}
              </span>
            </div>
            {needsPlacing && section ? (
              <p className="mt-2 flex items-start gap-1.5 text-[13px] font-semibold leading-snug text-amber-800">
                <Icon name="warning" className="mt-px shrink-0 text-base" />
                {inSectionLine(section.products, section.path)}
              </p>
            ) : isSection && summaryKnown ? (
              <div className="mt-2 flex items-center gap-1.5 text-xs font-semibold text-emerald-700">
                <Icon name="task_alt" className="text-sm" />
                Все товары на полках
              </div>
            ) : null}
          </>
        ) : (
          <>
            <a
              href={`${scope.productsHref}?folder=${encodeURIComponent(row.source_path_norm)}`}
              className="mt-1.5 inline-flex items-center gap-1 text-xs font-bold text-primary hover:underline"
            >
              Посмотреть товары
              <Icon name="arrow_forward" className="text-sm" />
            </a>
            {seen ? (
              <div className="mt-1.5 flex items-center gap-1.5 text-xs text-neutral-text-secondary">
                <Icon name="schedule" className="text-sm" />
                Приезжало в импорте: {seen}
              </div>
            ) : null}
          </>
        )}
      </div>

      {/* Число товаров показываем только когда сервер его посчитал: «≈0 ждут»
          читалось бы как «ничего не ждёт», а ждать может что угодно. */}
      {targetPath === null && row.product_count > 0 ? (
        <div className="flex shrink-0 flex-col items-center rounded-lg border border-amber-200 bg-amber-50 px-3 py-1.5 leading-none sm:items-end">
          <span className="text-[17px] font-extrabold text-amber-700">
            ≈{formatNumber(row.product_count)}
          </span>
          <span className="mt-0.5 text-[11px] font-semibold text-amber-600">
            {pluralize(row.product_count, ["товар ждёт", "товара ждут", "товаров ждут"])}
          </span>
        </div>
      ) : null}

      {targetPath === null ? (
        <button
          type="button"
          onClick={onPick}
          className="inline-flex h-11 flex-1 items-center justify-center gap-2 rounded-lg bg-primary px-4 text-sm font-bold text-white hover:bg-primary/90 sm:flex-none sm:shrink-0"
        >
          <Icon name="playlist_add_check" className="text-lg" />
          Выбрать полку
        </button>
      ) : (
        <div className="flex flex-1 items-center gap-2 sm:flex-none">
          {needsPlacing ? (
            <a
              href={placeUrl}
              className="inline-flex h-11 flex-1 items-center justify-center gap-2 rounded-lg bg-primary px-4 text-sm font-bold text-white hover:bg-primary/90 sm:flex-none"
            >
              <Icon name="playlist_add_check" className="text-lg" />
              Разложить по полкам
            </a>
          ) : null}
          <button
            type="button"
            onClick={onPick}
            title="Изменить полку"
            aria-label="Изменить полку"
            className={`inline-flex shrink-0 items-center justify-center rounded-lg border border-neutral-border text-neutral-text hover:bg-gray-50 ${
              needsPlacing ? "size-11 bg-white" : "size-10"
            }`}
          >
            <Icon name="edit" className="text-lg" />
          </button>
        </div>
      )}
    </div>
  );
}

/** Путь поставщика крошками: цельной строкой «Мебель > Кресла» читается хуже. */
function SourcePath({ parts, muted }: { parts: string[]; muted: boolean }) {
  return (
    <div className="flex flex-wrap items-center gap-0.5">
      {parts.map((name, index) => (
        <span key={`${name}-${index}`} className="flex items-center gap-0.5">
          {index > 0 ? <Icon name="chevron_right" className="text-base text-gray-300" /> : null}
          <span
            className={
              muted
                ? "text-[13.5px] font-semibold text-neutral-text-secondary"
                : "text-[14.5px] font-semibold text-neutral-text"
            }
          >
            {name}
          </span>
        </span>
      ))}
    </div>
  );
}

function Empty({
  tab,
  searching,
  onReset,
}: {
  tab: Tab;
  searching: boolean;
  onReset: () => void;
}) {
  if (searching) {
    return (
      <div className="flex flex-col items-center gap-2.5 rounded-xl border border-dashed border-neutral-border bg-white px-6 py-11 text-center">
        <Icon name="search_off" className="text-3xl text-gray-400" />
        <p className="text-sm text-neutral-text-secondary">По запросу ничего не нашлось.</p>
        <button
          type="button"
          onClick={onReset}
          className="text-sm font-bold text-primary hover:underline"
        >
          Сбросить поиск
        </button>
      </div>
    );
  }

  if (tab === "mapped") {
    return (
      <div className="flex flex-col items-center gap-3 rounded-2xl border border-dashed border-neutral-border bg-white px-6 py-12 text-center">
        <Icon name="link_off" className="text-3xl text-gray-400" />
        <p className="text-[15px] font-bold text-neutral-text">Пока ничего не разобрано</p>
        <p className="max-w-sm text-sm text-neutral-text-secondary">
          Начните с соседней вкладки. Разобранные папки соберутся здесь.
        </p>
      </div>
    );
  }

  return (
    <div className="flex flex-col items-center gap-3 rounded-2xl border border-neutral-border bg-white px-6 py-14 text-center">
      <span className="flex size-16 items-center justify-center rounded-2xl bg-emerald-50 text-emerald-600">
        <Icon name="task_alt" className="text-4xl" />
      </span>
      <p className="text-lg font-bold text-neutral-text">Очередь пуста</p>
      <p className="max-w-md text-sm leading-relaxed text-neutral-text-secondary">
        Все папки выгрузки разложены по каталогу. Появится новая папка, она
        встанет сюда.
      </p>
    </div>
  );
}

function Skeleton() {
  return (
    <div className="flex flex-col gap-2.5">
      {[0, 1, 2].map((index) => (
        <div
          key={index}
          className="flex animate-pulse items-center gap-4 rounded-xl border border-neutral-border bg-white p-4"
        >
          <div className="flex flex-1 flex-col gap-2">
            <div className="h-4 w-56 rounded bg-gray-200" />
            <div className="h-3 w-36 rounded bg-gray-200" />
          </div>
          <div className="h-11 w-36 rounded-lg bg-gray-200" />
        </div>
      ))}
    </div>
  );
}
