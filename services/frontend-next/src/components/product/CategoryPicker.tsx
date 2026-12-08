"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  deleteSuggestedCategory,
  fetchCategories,
  suggestCategory,
  type Category,
} from "@/lib/product";
import { Icon, isIconName } from "@/components/icons/Icon";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";

/**
 * Выбор категории товара — порт модуля CategoryPicker из edit-product.js.
 *
 * Дерево ровно в три уровня (раздел → подкатегория → тип), и панели уровней
 * ездят вбок, а не разворачиваются списком: категорий много, и на телефоне
 * развёрнутое дерево не помещается никуда.
 *
 * Категорию можно предложить свою — она сразу становится выбираемой с пометкой
 * «на проверке». Это не косметика: без неё человек с нетиповым товаром упирался
 * бы в стену на обязательном поле и не мог завести карточку вовсе.
 */

export type CategorySelection = {
  id: number;
  name: string;
  /** Полный путь от корня, включая саму категорию. */
  pathParts: string[];
  isVerified: boolean;
};

type Props = {
  /** Категория, выбранная ранее (режим правки) — раскрывается по дереву. */
  initialCategoryId: number | null;
  /**
   * Дерево, загруженное на сервере. Путь к выбранной категории известен только
   * из дерева, а товар несёт один `category_id`, — поэтому без этого пропа поле
   * в режиме правки появлялось пустым и через полсекунды дорисовывалось само.
   * `null` означает «сервер не смог» — тогда дерево грузится из браузера.
   */
  initialCategories?: Category[] | null;
  onSelect: (selection: CategorySelection) => void;
  onClear: () => void;
  required: boolean;
  /** Открыть пикер снаружи — по нажатию «Сохранить» без выбранной категории. */
  openSignal: number;
  /**
   * Можно ли отсюда предложить новую категорию.
   *
   * `POST /api/categories/suggest` — ручка компании и только её: админу она
   * отвечает 403 «Только компании могут предлагать категории». В Jinja кнопка
   * стояла и в админской карточке товара, потому что шаблон подключал тот же
   * скрипт; нажатие давало отказ на английском в тосте. Кнопка, которая всегда
   * отказывает, хуже её отсутствия.
   */
  canSuggest?: boolean;
};

const LEVELS = [0, 1, 2] as const;

export function CategoryPicker({
  initialCategoryId,
  initialCategories,
  onSelect,
  onClear,
  required,
  openSignal,
  canSuggest = true,
}: Props) {
  const [categories, setCategories] = useState<Category[]>(initialCategories ?? []);
  const [loaded, setLoaded] = useState(Boolean(initialCategories?.length));
  // Выбранная категория раскрывается синхронно, ещё до первой отрисовки: сделай
  // это эффектом — и поле мигнёт пустым «Выберите категорию» на кадр.
  const [selections, setSelections] = useState<(Category | null)[]>(
    () => resolveInitial(initialCategories ?? [], initialCategoryId)?.selections ?? [null, null, null],
  );
  const [currentLevel, setCurrentLevel] = useState(0);
  const [committed, setCommitted] = useState<CategorySelection | null>(
    () => resolveInitial(initialCategories ?? [], initialCategoryId)?.committed ?? null,
  );
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const [suggestLevel, setSuggestLevel] = useState<number | null>(null);
  const [suggestOpen, setSuggestOpen] = useState(false);
  const [suggestName, setSuggestName] = useState("");
  const [suggestInvalid, setSuggestInvalid] = useState(false);
  const [suggestSending, setSuggestSending] = useState(false);
  const [pendingCategory, setPendingCategory] = useState<Category | null>(null);

  const shellRef = useRef<HTMLDivElement>(null);
  const searchInputRef = useRef<HTMLInputElement>(null);
  const showToast = useToast();
  const confirm = useConfirm();

  useEffect(() => {
    if (initialCategories?.length) return;
    let alive = true;
    fetchCategories().then((tree) => {
      if (!alive) return;
      setCategories(tree);
      setLoaded(true);
    });
    return () => {
      alive = false;
    };
  }, [initialCategories]);

  // Тот же расчёт для случая, когда дерево пришло не с сервера, а из браузера:
  // путь к выбранной категории известен только когда дерево приехало.
  useEffect(() => {
    if (!loaded || initialCategoryId === null || committed) return;
    const resolved = resolveInitial(categories, initialCategoryId);
    if (!resolved) return;
    setSelections(resolved.selections);
    setCommitted(resolved.committed);
  }, [loaded, initialCategoryId, categories, committed]);

  useEffect(() => {
    if (openSignal > 0) setOpen(true);
  }, [openSignal]);

  useEffect(() => {
    if (!open) return;
    const timer = setTimeout(() => searchInputRef.current?.focus(), 50);
    return () => clearTimeout(timer);
  }, [open]);

  // Escape и клик мимо закрывают пикер — как bindKeyboard в оригинале. Порядок
  // важен: сначала закрывается форма предложения, потом поиск, и только потом
  // сам пикер, иначе одно нажатие схлопывало бы всё сразу.
  useEffect(() => {
    if (!open) return;
    function onKeyDown(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      event.preventDefault();
      if (suggestOpen) {
        setSuggestOpen(false);
        return;
      }
      if (search) {
        setSearch("");
        return;
      }
      setOpen(false);
    }
    function onClick(event: MouseEvent) {
      if (!shellRef.current?.contains(event.target as Node)) setOpen(false);
    }
    document.addEventListener("keydown", onKeyDown);
    document.addEventListener("click", onClick);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("click", onClick);
    };
  }, [open, suggestOpen, search]);

  const commit = useCallback(
    (cat: Category, level: number, chain: (Category | null)[]) => {
      const pathParts: string[] = [];
      for (let i = 0; i <= level; i++) {
        const node = chain[i];
        if (node) pathParts.push(node.name);
      }
      const selection: CategorySelection = {
        id: cat.id,
        name: cat.name,
        pathParts,
        isVerified: cat.is_verified !== false,
      };
      setCommitted(selection);
      setOpen(false);
      onSelect(selection);
    },
    [onSelect],
  );

  function selectItem(cat: Category, level: number) {
    const next: (Category | null)[] = [...selections];
    next[level] = cat;
    for (let i = level + 1; i < 3; i++) next[i] = null;
    setSelections(next);
    if (level < 2) {
      setCurrentLevel(level + 1);
    } else {
      commit(cat, level, next);
    }
  }

  function goBack(fromLevel: number) {
    const next = [...selections];
    next[fromLevel] = null;
    setSelections(next);
    setCurrentLevel(fromLevel - 1);
  }

  // ── Поиск ──────────────────────────────────────────────────────
  const searchResults = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return [];
    const results: { cat: Category; path: Category[] }[] = [];
    const walk = (node: Category, ancestors: Category[]) => {
      const path = [...ancestors, node];
      if (node.name.toLowerCase().includes(q)) results.push({ cat: node, path });
      node.subcategories?.forEach((child) => walk(child, path));
    };
    categories.forEach((root) => walk(root, []));
    return results;
  }, [search, categories]);

  function selectFromSearch(cat: Category, path: Category[]) {
    const next: (Category | null)[] = [null, null, null];
    path.forEach((node, i) => {
      if (i < 3) next[i] = node;
    });
    setSelections(next);
    setSearch("");
    const isLeaf = !cat.subcategories || cat.subcategories.length === 0;
    const level = Math.min(path.length - 1, 2);
    if (isLeaf) {
      commit(cat, level, next);
    } else {
      setCurrentLevel(level);
    }
  }

  // ── Предложение категории ──────────────────────────────────────
  function openSuggest(levelContext: number | null) {
    setSuggestLevel(levelContext);
    setPendingCategory(null);
    setSuggestName("");
    setSuggestInvalid(false);
    setSuggestOpen(true);
  }

  const suggestParent =
    suggestLevel === 1
      ? selections[0]
      : suggestLevel === 2
        ? selections[1]
        : null;

  async function submitSuggest() {
    const name = suggestName.trim();
    if (!name) {
      setSuggestInvalid(true);
      showToast("Введите название категории", "warning");
      return;
    }
    setSuggestInvalid(false);
    setSuggestSending(true);
    try {
      const created = await suggestCategory(name, suggestParent?.id ?? null);
      setCategories((prev) => injectCategory(prev, created, suggestParent?.id ?? null));
      setPendingCategory(created);
    } catch (error) {
      showToast(
        error instanceof Error ? error.message : "Не удалось предложить категорию",
        "error",
      );
    } finally {
      setSuggestSending(false);
    }
  }

  /**
   * «Выбрать эту» после успешного предложения.
   *
   * Предложенная категория всегда лист — у неё не может быть детей, — поэтому
   * достаточно восстановить путь до родителя и зафиксировать выбор. Оригинал
   * перебирал случаи корня, подкатегории и типа вручную; findWithAncestors
   * находит то же самое одним проходом по уже обновлённому дереву.
   */
  function applyPendingCategory() {
    if (!pendingCategory) return;
    setSuggestOpen(false);
    const found = findWithAncestors(categories, pendingCategory.id);
    const chainNodes = found ? [...found.ancestors, found.node] : [pendingCategory];
    const chain: (Category | null)[] = [null, null, null];
    chainNodes.forEach((node, i) => {
      if (i < 3) chain[i] = node;
    });
    setSelections(chain);
    commit(pendingCategory, Math.min(chainNodes.length - 1, 2), chain);
  }

  async function removeSuggested(cat: Category) {
    const ok = await confirm({
      title: "Удалить предложенную категорию?",
      message: `«${cat.name}» исчезнет из списка. Модератор её больше не увидит.`,
      confirmLabel: "Удалить",
      danger: true,
    });
    if (!ok) return;

    try {
      await deleteSuggestedCategory(cat.id);
    } catch (error) {
      showToast(
        error instanceof Error ? error.message : "Ошибка при удалении категории",
        "error",
      );
      return;
    }

    setCategories((prev) => removeFromTree(prev, cat.id));
    setSelections((prev) => {
      const next = [...prev];
      for (let i = 0; i < 3; i++) {
        if (next[i]?.id === cat.id) {
          for (let j = i; j < 3; j++) next[j] = null;
          break;
        }
      }
      return next;
    });
    if (committed?.id === cat.id) {
      setCommitted(null);
      onClear();
    }
    showToast("Категория удалена", "success");
  }

  // ── Отрисовка ──────────────────────────────────────────────────
  const levelParents: (Category | null)[] = [null, selections[0], selections[1]];
  const levelItems: Category[][] = [
    categories,
    selections[0]?.subcategories ?? [],
    selections[1]?.subcategories ?? [],
  ];

  // Высота панели считается по числу строк текущего уровня — та же формула, что
  // в setLevel: заголовок, список (не выше 320px) и подвал с «предложить».
  const slideHeight = useMemo(() => {
    if (suggestOpen) return 380;
    const count = Math.max(levelItems[currentLevel]?.length ?? 0, 1);
    return Math.min(Math.max(53 + Math.min(count * 44, 320) + 45, 260), 420);
  }, [currentLevel, levelItems, suggestOpen]);

  const breadcrumbNodes = selections.filter(Boolean) as Category[];

  // Пока дерево едет, поле остаётся на месте заглушкой: исчезающее и заново
  // возникающее поле сдвигает всю форму под курсором.
  if (!loaded) {
    return (
      <div>
        <span className="mb-2 flex items-center gap-1.5 text-sm font-semibold text-neutral-text dark:text-gray-200">
          Категория
          {required ? <span className="text-xs text-red-500">*</span> : null}
        </span>
        <div
          className="cat-collapsed-display cat-empty animate-pulse"
          aria-busy="true"
          aria-label="Загружаем категории"
        >
          <Icon name="category" style={{ fontSize: 20, color: "#94a3b8" }} />
          <span className="text-sm text-[#617589]">Загружаем категории…</span>
        </div>
      </div>
    );
  }

  return (
    <div>
      <span className="mb-2 flex items-center gap-1.5 text-sm font-semibold text-neutral-text dark:text-gray-200">
        Категория
        {required ? <span className="text-xs text-red-500">*</span> : null}
      </span>

      {!open && !committed ? (
        <button
          type="button"
          className="cat-collapsed-display cat-empty"
          aria-label="Выбрать категорию"
          onClick={(event) => {
            event.stopPropagation();
            setOpen(true);
          }}
        >
          <Icon name="category" style={{ fontSize: 20, color: "#94a3b8" }} />
          <span className="text-sm text-[#617589]">Выберите категорию</span>
          <Icon
            name="keyboard_arrow_down"
            style={{ fontSize: 16, color: "#94a3b8", marginLeft: "auto" }}
          />
        </button>
      ) : null}

      {!open && committed ? (
        <button
          type="button"
          className="cat-collapsed-display cat-selected"
          aria-label="Изменить категорию"
          title="Нажмите, чтобы изменить категорию"
          onClick={(event) => {
            event.stopPropagation();
            setOpen(true);
          }}
        >
          <Icon name="category" className="text-primary" style={{ fontSize: 20 }} />
          <div className="flex min-w-0 flex-1 flex-col">
            <span className="truncate text-xs text-[#617589]">
              {committed.pathParts.slice(0, -1).join(" › ") || "Категория"}
            </span>
            <span className="truncate text-sm font-semibold text-neutral-text dark:text-white">
              {committed.name}
            </span>
          </div>
          {!committed.isVerified ? (
            <span className="badge-unverified shrink-0">На проверке</span>
          ) : null}
          <Icon name="edit" className="change-hint" style={{ fontSize: 16 }} />
        </button>
      ) : null}

      {open ? (
        <div
          ref={shellRef}
          onClick={(event) => event.stopPropagation()}
          className="overflow-hidden rounded-xl border border-[#dbe0e6] bg-white shadow-sm dark:border-gray-700 dark:bg-[#1a2632]"
        >
          <div className="cat-search-wrap">
            <div className="cat-search-input-row">
              <Icon name="search" style={{ fontSize: 18, color: "#94a3b8" }} />
              <input
                ref={searchInputRef}
                type="text"
                className="cat-search-input"
                placeholder="Поиск категории..."
                aria-label="Поиск по категориям"
                autoComplete="off"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
              />
              {search ? (
                <button
                  type="button"
                  className="cat-search-clear"
                  title="Очистить"
                  aria-label="Очистить поиск"
                  onClick={() => {
                    setSearch("");
                    searchInputRef.current?.focus();
                  }}
                >
                  <Icon name="close" style={{ fontSize: 16 }} />
                </button>
              ) : null}
            </div>
            <button
              type="button"
              className="cat-picker-close"
              title="Закрыть"
              aria-label="Закрыть выбор категории"
              onClick={() => setOpen(false)}
            >
              <Icon name="close" style={{ fontSize: 18 }} />
            </button>
          </div>

          {!search && breadcrumbNodes.length > 0 ? (
            <nav className="cat-breadcrumb border-b border-[#f1f5f9]" aria-label="Путь по категориям">
              <button
                type="button"
                className="cat-crumb-btn"
                aria-label="Перейти к категориям верхнего уровня"
                onClick={() => {
                  setSelections([selections[0], null, null]);
                  setCurrentLevel(0);
                }}
              >
                Все категории
              </button>
              {breadcrumbNodes.map((node, idx) => (
                <span key={node.id} className="contents">
                  <span className="cat-crumb-sep" aria-hidden="true">
                    ›
                  </span>
                  <button
                    type="button"
                    className={idx < currentLevel ? "cat-crumb-btn" : "cat-crumb-current"}
                    aria-current={idx >= currentLevel ? "page" : undefined}
                    onClick={() => {
                      const next = [...selections];
                      for (let i = idx + 1; i < 3; i++) next[i] = null;
                      setSelections(next);
                      setCurrentLevel(idx + 1);
                    }}
                  >
                    {node.name}
                  </button>
                </span>
              ))}
            </nav>
          ) : null}

          <div className="cat-viewport">
            {search ? (
              <div className="cat-search-panel active" aria-live="polite">
                <div className="cat-search-results" role="listbox" aria-label="Найденные категории">
                  {searchResults.length === 0 ? (
                    <div className="cat-search-empty">
                      <Icon name="search_off" style={{ fontSize: 32, color: "#d1d5db" }} />
                      <p>
                        По запросу <strong>«{search}»</strong> ничего не найдено.
                        {canSuggest ? (
                          <>
                            <br />
                            Предложите новую категорию — мы её рассмотрим.
                          </>
                        ) : null}
                      </p>
                      {canSuggest ? (
                        <button
                          type="button"
                          className="cat-search-suggest-btn"
                          onClick={() => openSuggest(null)}
                        >
                          <Icon name="add_circle" style={{ fontSize: 16 }} />
                          Предложить категорию
                        </button>
                      ) : null}
                    </div>
                  ) : (
                    searchResults.map(({ cat, path }) => (
                      <button
                        key={`${cat.id}-${path.length}`}
                        type="button"
                        className="cat-search-result"
                        role="option"
                        aria-selected={false}
                        onClick={() => selectFromSearch(cat, path)}
                      >
                        <span className="cat-search-result-name">
                          {highlight(cat.name, search.trim())}
                        </span>
                        {path.length > 1 ? (
                          <span className="cat-search-result-path">
                            {path
                              .slice(0, -1)
                              .map((p) => p.name)
                              .join(" › ")}
                          </span>
                        ) : null}
                      </button>
                    ))
                  )}
                </div>
              </div>
            ) : (
              <div className="cat-slide-container" style={{ height: slideHeight }} aria-live="polite">
                {LEVELS.map((level) => {
                  const items = levelItems[level];
                  const parent = levelParents[level];
                  const state =
                    level < currentLevel ? "left" : level === currentLevel ? "center" : "right";
                  return (
                    <div
                      key={level}
                      className="cat-level"
                      data-state={state}
                      role="listbox"
                      aria-label={
                        level === 0 ? "Категории верхнего уровня" : level === 1 ? "Подкатегории" : "Типы"
                      }
                    >
                      <div className="cat-level-header">
                        {level > 0 ? (
                          <button
                            type="button"
                            className="cat-back-btn"
                            title="Назад"
                            aria-label="Вернуться назад"
                            onClick={() => goBack(level)}
                          >
                            <Icon name="arrow_back" style={{ fontSize: 18 }} />
                          </button>
                        ) : null}
                        <span className="cat-level-title">
                          {level === 0
                            ? "Раздел каталога"
                            : (parent?.name ?? (level === 1 ? "Подкатегории" : "Тип"))}
                        </span>
                      </div>

                      <div className="cat-list">
                        {items.length === 0 ? (
                          <>
                            <div className="cat-empty-state">
                              <Icon name="inbox" style={{ fontSize: 20, color: "#d1d5db" }} />
                              <span className="text-xs">
                                {level === 0
                                  ? "Категории не найдены"
                                  : level === 1
                                    ? "Нет подкатегорий"
                                    : "Нет типов"}
                              </span>
                            </div>
                            {/* Тупик в дереве не должен быть тупиком для человека:
                                родителя можно выбрать как саму категорию. */}
                            {parent ? (
                              <div className="cat-select-this-wrap">
                                <button
                                  type="button"
                                  className="cat-select-this-btn"
                                  onClick={() => {
                                    const chain = [...selections];
                                    commit(parent, level - 1, chain);
                                  }}
                                >
                                  <Icon name="check_circle" style={{ fontSize: 18 }} />
                                  Выбрать «{parent.name}»
                                </button>
                              </div>
                            ) : null}
                          </>
                        ) : (
                          items.map((cat) => {
                            const hasChildren =
                              level < 2 && (cat.subcategories?.length ?? 0) >= 0;
                            const selected = selections[level]?.id === cat.id;
                            return (
                              <button
                                key={cat.id}
                                type="button"
                                role="option"
                                aria-selected={selected}
                                className={`cat-item ${hasChildren ? "is-parent" : ""} ${
                                  selected ? "selected" : ""
                                }`}
                                onClick={() => selectItem(cat, level)}
                              >
                                <span className="cat-item-icon" aria-hidden="true">
                                  {/* Имя приходит из базы, и в карте его может не
                                      быть: тогда рисуется общий значок, а не слово. */}
                                  <Icon
                                    name={isIconName(cat.icon) ? cat.icon : "category"}
                                    style={{ fontSize: 17, color: "#617589" }}
                                  />
                                </span>
                                <span className="flex-1 truncate">{cat.name}</span>
                                {cat.is_verified === false ? (
                                  <>
                                    <span className="badge-unverified">На проверке</span>
                                    <span
                                      role="button"
                                      tabIndex={0}
                                      className="cat-delete-btn"
                                      title="Удалить предложенную категорию"
                                      aria-label={`Удалить категорию ${cat.name}`}
                                      onClick={(event) => {
                                        event.stopPropagation();
                                        removeSuggested(cat);
                                      }}
                                      onKeyDown={(event) => {
                                        if (event.key === "Enter" || event.key === " ") {
                                          event.preventDefault();
                                          event.stopPropagation();
                                          removeSuggested(cat);
                                        }
                                      }}
                                    >
                                      <Icon name="close" style={{ fontSize: 16 }} />
                                    </span>
                                  </>
                                ) : null}
                                {hasChildren ? (
                                  <Icon
                                    name="chevron_right"
                                    className="cat-item-chevron"
                                    style={{ fontSize: 18 }}
                                  />
                                ) : null}
                              </button>
                            );
                          })
                        )}
                      </div>

                      {canSuggest ? (
                        <div className="cat-suggest-wrap">
                          <button
                            type="button"
                            className="cat-suggest-btn"
                            onClick={() => openSuggest(level === 0 ? null : level)}
                          >
                            <Icon name="add_circle" style={{ fontSize: 18, color: "#137fec" }} />
                            {level === 0
                              ? "Предложить новую категорию"
                              : level === 1
                                ? "Предложить подкатегорию"
                                : "Предложить тип"}
                          </button>
                        </div>
                      ) : null}
                    </div>
                  );
                })}

                <div className={`cat-suggest-panel ${suggestOpen ? "open" : ""}`}>
                  <div className="cat-level-header border-b border-[#f1f5f9]">
                    <button
                      type="button"
                      className="cat-back-btn"
                      title="Отмена"
                      aria-label="Закрыть форму предложения"
                      onClick={() => setSuggestOpen(false)}
                    >
                      <Icon name="close" style={{ fontSize: 18 }} />
                    </button>
                    <span className="cat-level-title">
                      {suggestLevel === 1
                        ? "Предложить подкатегорию"
                        : suggestLevel === 2
                          ? "Предложить тип"
                          : "Предложить новую категорию"}
                    </span>
                  </div>

                  {pendingCategory ? (
                    <div className="flex flex-1 flex-col items-center justify-center gap-4 p-6 text-center">
                      <div className="flex size-14 items-center justify-center rounded-full bg-green-50">
                        <Icon name="check_circle" className="text-green-500" style={{ fontSize: 32 }} />
                      </div>
                      <div>
                        <p className="mb-1 text-base font-bold text-neutral-text dark:text-white">
                          Предложение отправлено
                        </p>
                        <p className="text-sm leading-relaxed text-[#617589]">
                          Категория <strong>{pendingCategory.name}</strong> передана
                          модератору.
                          <br />
                          Вы уже можете выбрать её — она отмечена как «на проверке».
                        </p>
                      </div>
                      <div className="cat-action-row w-full max-w-xs">
                        <button
                          type="button"
                          onClick={applyPendingCategory}
                          className="flex h-10 items-center justify-center gap-2 rounded-lg bg-primary px-4 text-sm font-bold text-white shadow-sm transition-all hover:bg-primary-dark active:scale-95"
                        >
                          <Icon name="check" style={{ fontSize: 18 }} />
                          Выбрать эту
                        </button>
                        <button
                          type="button"
                          onClick={() => setSuggestOpen(false)}
                          className="flex h-10 items-center justify-center gap-2 rounded-lg border border-[#dbe0e6] bg-white px-4 text-sm font-bold text-neutral-text shadow-sm transition-all hover:bg-[#f8fafc] active:scale-95 dark:text-white"
                        >
                          <Icon name="swap_horiz" style={{ fontSize: 18 }} />
                          Другую
                        </button>
                      </div>
                    </div>
                  ) : (
                    <div className="flex flex-1 flex-col gap-4 overflow-y-auto p-4">
                      <p className="text-xs leading-relaxed text-[#617589]">
                        Ваша заявка будет рассмотрена модератором. Категория станет
                        доступна после проверки, но вы сможете её выбрать уже сейчас.
                      </p>
                      <label className="flex flex-col gap-1.5">
                        <span className="text-sm font-semibold text-neutral-text dark:text-white">
                          Название <span className="text-red-500">*</span>
                        </span>
                        <input
                          type="text"
                          className={`cat-input ${suggestInvalid ? "invalid" : ""}`}
                          placeholder="Например: Раздвижные диваны"
                          maxLength={120}
                          value={suggestName}
                          onChange={(event) => setSuggestName(event.target.value)}
                        />
                        <span className="text-xs text-[#617589]">
                          Укажите точное название, как оно должно называться в каталоге
                        </span>
                      </label>
                      <label className="flex flex-col gap-1.5">
                        <span className="text-sm font-semibold text-neutral-text dark:text-white">
                          Родительская категория
                        </span>
                        <div className="flex items-center gap-2 rounded-lg border border-[#e2e8f0] bg-[#f8fafc] px-3 py-2 text-sm text-neutral-text">
                          <Icon name="account_tree" className="text-[#617589]" style={{ fontSize: 16 }} />
                          <span
                            className={suggestParent ? "" : "italic text-[#617589]"}
                          >
                            {suggestParent?.name ?? "Корневая категория"}
                          </span>
                        </div>
                      </label>
                      <button
                        type="button"
                        disabled={suggestSending}
                        onClick={submitSuggest}
                        className="flex h-12 w-full items-center justify-center gap-2 rounded-lg bg-primary text-base font-bold text-white shadow-sm transition-all hover:bg-primary-dark active:scale-95 disabled:opacity-60"
                      >
                        <Icon
                          name={suggestSending ? "progress_activity" : "send"}
                          style={{ fontSize: 18 }}
                        />
                        {suggestSending ? "Отправляем..." : "Отправить предложение"}
                      </button>
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>
        </div>
      ) : null}
    </div>
  );
}

// ─── Работа с деревом ──────────────────────────────────────────────

/**
 * Развернуть `category_id` товара в путь по дереву: товар несёт только id,
 * а поле показывает «раздел › подкатегория» и имя.
 */
function resolveInitial(
  categories: Category[],
  categoryId: number | null,
): { selections: (Category | null)[]; committed: CategorySelection } | null {
  if (categoryId === null || categories.length === 0) return null;
  const found = findWithAncestors(categories, categoryId);
  if (!found) return null;
  const chain = [...found.ancestors, found.node];
  const selections: (Category | null)[] = [null, null, null];
  chain.forEach((node, i) => {
    if (i < 3) selections[i] = node;
  });
  return {
    selections,
    committed: {
      id: found.node.id,
      name: found.node.name,
      pathParts: chain.map((n) => n.name),
      isVerified: found.node.is_verified !== false,
    },
  };
}

export function findWithAncestors(
  nodes: Category[],
  id: number,
  ancestors: Category[] = [],
): { node: Category; ancestors: Category[] } | null {
  for (const node of nodes) {
    if (node.id === id) return { node, ancestors };
    if (node.subcategories?.length) {
      const found = findWithAncestors(node.subcategories, id, [...ancestors, node]);
      if (found) return found;
    }
  }
  return null;
}

/** Свежепредложенная категория встаёт в дерево на место своего родителя. */
function injectCategory(
  nodes: Category[],
  category: Category,
  parentId: number | null,
): Category[] {
  if (parentId === null) return [...nodes, category];
  return nodes.map((node) =>
    node.id === parentId
      ? { ...node, subcategories: [...(node.subcategories ?? []), category] }
      : { ...node, subcategories: injectCategory(node.subcategories ?? [], category, parentId) },
  );
}

function removeFromTree(nodes: Category[], id: number): Category[] {
  return nodes
    .filter((node) => node.id !== id)
    .map((node) => ({
      ...node,
      subcategories: removeFromTree(node.subcategories ?? [], id),
    }));
}

/**
 * Подсветка совпадения в результатах поиска.
 *
 * Разбиением строки, а не подстановкой <mark> в HTML: имя категории приходит с
 * сервера, а запрос вводит человек — склеивать из них разметку значит открывать
 * дорогу чужому HTML на страницу.
 */
function highlight(text: string, query: string): React.ReactNode {
  if (!query) return text;
  const lower = text.toLowerCase();
  const needle = query.toLowerCase();
  const parts: React.ReactNode[] = [];
  let from = 0;
  let at = lower.indexOf(needle);
  let key = 0;
  while (at !== -1) {
    if (at > from) parts.push(text.slice(from, at));
    parts.push(<mark key={key++}>{text.slice(at, at + query.length)}</mark>);
    from = at + query.length;
    at = lower.indexOf(needle, from);
  }
  if (from < text.length) parts.push(text.slice(from));
  return parts;
}
