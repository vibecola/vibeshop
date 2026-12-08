"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { requestLeave } from "@/components/cabinet/useUnsavedGuard";
import { attachToGroup, type ProductVariantShort } from "@/lib/product";
import { newVariantHref, productHref, type ProductScope } from "@/lib/product-scope";
import { formatPrice, searchProductsForVariant, type ProductDoc } from "@/lib/products";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import { AxisInfoPopover } from "./AttributesEditor";

/**
 * Варианты товара — порт блока «Варианты» из edit-product.js.
 *
 * Вариант это отдельный товар в той же группе: краска 1 л и 5 л — две карточки,
 * связанные общей группой и осью «Объём». Поэтому здесь нет формы: варианты
 * либо создаются как новый товар с `?group_id=`, либо привязываются из уже
 * существующих.
 *
 * До первого сохранения секция заперта: группы у товара ещё нет, привязывать
 * не к чему.
 */

type Props = {
  /** Чей товар: адреса ссылок и область ключа поиска. */
  scope: ProductScope;
  locked: boolean;
  productId: number | null;
  groupId: number | null;
  variants: ProductVariantShort[];
  axisNames: string[];
  onDetach: () => void;
  onVariantsChanged: () => void;
  canAddVariant: boolean;
};

export function VariantsPanel({
  scope,
  locked,
  productId,
  groupId,
  variants,
  axisNames,
  onDetach,
  onVariantsChanged,
  canAddVariant,
}: Props) {
  const [dropdownOpen, setDropdownOpen] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const dropdownRef = useRef<HTMLDivElement>(null);
  const confirm = useConfirm();
  const router = useRouter();

  useEffect(() => {
    if (!dropdownOpen) return;
    function onClick(event: MouseEvent) {
      if (!dropdownRef.current?.contains(event.target as Node)) setDropdownOpen(false);
    }
    document.addEventListener("click", onClick, true);
    return () => document.removeEventListener("click", onClick, true);
  }, [dropdownOpen]);

  async function detach() {
    const ok = await confirm({
      title: "Открепить товар от группы?",
      message: "Он станет самостоятельным товаром и перестанет быть вариантом.",
      confirmLabel: "Открепить",
      icon: "link_off",
      danger: true,
    });
    if (ok) onDetach();
  }

  return (
    <section className="rounded-xl border border-[#e5e7eb] bg-white p-4 shadow-sm md:p-6 dark:border-gray-700 dark:bg-[#1a2632]">
      <div className="mb-4 flex items-center justify-between">
        <div>
          <h3 className="text-base font-bold text-neutral-text dark:text-white">
            Варианты
          </h3>
          <p className="mt-0.5 text-xs text-[#6b7280] dark:text-gray-400">
            Если товар продаётся в разных размерах, цветах или объёмах
          </p>
        </div>
        <div ref={dropdownRef} className="relative flex items-center gap-2">
          {groupId ? (
            <button
              type="button"
              onClick={detach}
              title="Открепить от группы"
              className="flex h-7 items-center gap-1 rounded-lg px-2.5 text-xs font-medium text-[#9ca3af] transition-colors hover:bg-red-50 hover:text-red-500 dark:hover:bg-red-900/30"
            >
              <span className="material-symbols-outlined text-sm">link_off</span>{" "}
              Открепить
            </button>
          ) : null}
          <button
            type="button"
            disabled={!canAddVariant}
            onClick={(event) => {
              event.stopPropagation();
              setDropdownOpen((prev) => !prev);
            }}
            className="flex h-7 items-center gap-1 rounded-lg bg-primary/10 px-2.5 text-xs font-bold text-primary transition-colors hover:bg-primary/20 disabled:cursor-not-allowed disabled:opacity-40"
          >
            <span className="material-symbols-outlined text-sm">add</span> Вариант
          </button>

          {dropdownOpen ? (
            <div className="absolute right-0 top-full z-50 mt-1 min-w-[210px] overflow-hidden rounded-xl border border-[#e5e7eb] bg-white py-1.5 shadow-xl dark:border-gray-700 dark:bg-[#1a2632]">
              <button
                type="button"
                onClick={() => {
                  setDropdownOpen(false);
                  if (!groupId) return;
                  // Несохранённое в форме — вопрос задаёт общая защита, и
                  // уйдёт по ответу она же.
                  const href = newVariantHref(scope, groupId, productId);
                  if (requestLeave(href)) router.push(href);
                }}
                className="flex w-full items-center gap-3 px-4 py-2.5 text-left text-sm text-neutral-text transition-colors hover:bg-gray-50 dark:text-white dark:hover:bg-gray-800"
              >
                <span className="flex size-7 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary">
                  <span className="material-symbols-outlined text-base">add_box</span>
                </span>
                <span>
                  <span className="block font-semibold">Создать новый товар</span>
                  <span className="mt-0.5 block text-xs text-[#6b7280]">
                    Добавить в эту группу
                  </span>
                </span>
              </button>
              <div className="mx-3 my-1 h-px bg-[#e5e7eb] dark:bg-gray-700" />
              <button
                type="button"
                onClick={() => {
                  setDropdownOpen(false);
                  setModalOpen(true);
                }}
                className="flex w-full items-center gap-3 px-4 py-2.5 text-left text-sm text-neutral-text transition-colors hover:bg-gray-50 dark:text-white dark:hover:bg-gray-800"
              >
                <span className="flex size-7 shrink-0 items-center justify-center rounded-lg bg-gray-100 text-gray-500 dark:bg-gray-700 dark:text-gray-400">
                  <span className="material-symbols-outlined text-base">
                    inventory_2
                  </span>
                </span>
                <span>
                  <span className="block font-semibold">Добавить существующий</span>
                  <span className="mt-0.5 block text-xs text-[#6b7280]">
                    Привязать из каталога
                  </span>
                </span>
              </button>
            </div>
          ) : null}
        </div>
      </div>

      <div className="variants-info-banner">
        <span className="material-symbols-outlined">lightbulb</span>
        <div>
          <span>
            Варианты — один товар в разных исполнениях. Например, краска одной марки
            в разных объёмах (1л, 5л, 10л) или профлист разных цветов.
          </span>
          <details>
            <summary>Как это работает?</summary>
            <p style={{ marginTop: 4 }}>
              Допустим, вы продаёте облицовочный кирпич трёх цветов: красный, жёлтый,
              белый. Это один товар, но разного цвета.
            </p>
            <p>Чтобы покупатель мог выбрать цвет прямо в карточке:</p>
            <ol className="info-example-list">
              <li>Создайте товар для каждого цвета</li>
              <li>В характеристиках укажите «Цвет»</li>
              <li>
                Отметьте «Цвет» как признак различия (значок{" "}
                <span className="mx-0.5 inline-flex size-4 items-center justify-center rounded bg-blue-200/50 align-middle">
                  <span className="material-symbols-outlined" style={{ fontSize: 11 }}>
                    tune
                  </span>
                </span>
                )
              </li>
              <li>Свяжите товары в этой секции</li>
            </ol>
          </details>
        </div>
      </div>

      <div className="mb-4 border-b border-[#e5e7eb] pb-4 dark:border-gray-700">
        <div className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-[#6b7280] dark:text-gray-400">
          Признаки различия
          <AxisInfoPopover />
        </div>
        {axisNames.length > 0 ? (
          <div className="flex flex-wrap gap-1.5">
            {axisNames.map((name) => (
              <span
                key={name}
                className="inline-flex items-center gap-1 rounded-full bg-primary/10 px-2.5 py-1 text-xs font-semibold text-primary"
              >
                <span className="material-symbols-outlined text-[13px]">tune</span>
                {name}
              </span>
            ))}
          </div>
        ) : (
          <p className="text-xs italic text-[#9ca3af]">
            Отметьте{" "}
            <span className="mx-0.5 inline-flex size-4 items-center justify-center rounded bg-gray-200 align-middle dark:bg-gray-700">
              <span className="material-symbols-outlined" style={{ fontSize: 11 }}>
                tune
              </span>
            </span>{" "}
            в характеристиках, чтобы указать, чем варианты отличаются
          </p>
        )}
      </div>

      {locked ? (
        <div className="py-6 text-center">
          <span
            className="material-symbols-outlined mb-2 block text-gray-200 dark:text-gray-700"
            style={{ fontSize: 32 }}
          >
            lock
          </span>
          <p className="text-sm font-semibold text-[#9ca3af]">
            Сначала сохраните товар
          </p>
          <p className="mt-0.5 text-xs text-[#9ca3af]">
            После этого можно будет связать его с другими исполнениями (цвета,
            размеры и т.д.)
          </p>
        </div>
      ) : variants.length === 0 ? (
        <div className="py-3 text-center">
          <span
            className="material-symbols-outlined mb-1 block text-gray-300 dark:text-gray-600"
            style={{ fontSize: 28 }}
          >
            inventory_2
          </span>
          <p className="text-xs text-[#9ca3af]">Единственный товар в группе</p>
        </div>
      ) : (
        <div className="space-y-2">
          {variants.map((variant) => (
            <a
              key={variant.id}
              href={productHref(scope, variant.id)}
              className="group/variant flex items-center gap-3 rounded-lg border border-[#e5e7eb] bg-gray-50/50 p-2.5 transition-all hover:border-primary/40 dark:border-gray-700 dark:bg-gray-800/30"
            >
              <div className="size-16 shrink-0 overflow-hidden rounded-lg bg-gray-200 dark:bg-gray-700">
                {variant.thumbnail_url || variant.image_url ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src={variant.thumbnail_url || variant.image_url || ""}
                    alt=""
                    className="h-full w-full object-cover"
                  />
                ) : (
                  <div className="flex h-full w-full items-center justify-center">
                    <span
                      className="material-symbols-outlined text-gray-400 dark:text-gray-500"
                      style={{ fontSize: 20 }}
                    >
                      image
                    </span>
                  </div>
                )}
              </div>
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-semibold text-neutral-text dark:text-white">
                  {variant.name}
                </p>
                {variant.variation_attrs?.length ? (
                  <div className="mt-1 flex flex-wrap gap-1">
                    {variant.variation_attrs.map((attr) => (
                      <span
                        key={`${attr.attr_name}:${attr.attr_value}`}
                        className="rounded bg-primary/10 px-1.5 py-0.5 text-[10px] font-medium text-primary"
                      >
                        {attr.attr_name}: {attr.attr_value}
                      </span>
                    ))}
                  </div>
                ) : null}
              </div>
              <span
                className="material-symbols-outlined shrink-0 text-gray-300 transition-colors group-hover/variant:text-primary dark:text-gray-600"
                style={{ fontSize: 16 }}
              >
                chevron_right
              </span>
            </a>
          ))}
        </div>
      )}

      {/* Шторка стоит всегда, а не по условию: закрытая она уезжает вниз
          переходом, и жест доводит её до края сам. Поиск сторожит `open`. */}
      <AddExistingSheet
        scope={scope}
        open={modalOpen && groupId !== null}
        groupId={groupId}
        excludeIds={[
          ...variants.map((v) => v.id),
          ...(productId ? [productId] : []),
        ]}
        onClose={() => setModalOpen(false)}
        onAttached={() => {
          setModalOpen(false);
          onVariantsChanged();
        }}
      />
    </section>
  );
}

/**
 * Привязка существующего товара к группе.
 *
 * Поиск идёт в Typesense по тому же scoped-ключу компании, что и список
 * товаров: искать чужие товары здесь нечего, а ключ уже ограничивает выборку.
 * Товары, которые в группе уже есть, из выдачи убираются — привязать их второй
 * раз нельзя, а видеть в списке значит приглашать к бессмысленному клику.
 *
 * Поверхность — общая шторка кабинета (`components/cabinet/BottomSheet`): на
 * телефоне снизу, выше 768px диалог посреди экрана. Своя рамка здесь была
 * копией той же двери и на телефоне вставала окном посреди экрана, а карточка
 * товара — единственный экран кабинета, где такое окно ещё оставалось. Строка
 * поиска стоит в `toolbar`: выдача длиннее экрана, и в теле поиск уезжал бы
 * вверх ровно тогда, когда им пользуются.
 */
function AddExistingSheet({
  scope,
  open,
  groupId,
  excludeIds,
  onClose,
  onAttached,
}: {
  scope: ProductScope;
  open: boolean;
  /** `null` — группы у товара ещё нет; тогда шторка и не открывается. */
  groupId: number | null;
  excludeIds: number[];
  onClose: () => void;
  onAttached: () => void;
}) {
  const [query, setQuery] = useState("");
  const [items, setItems] = useState<ProductDoc[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [busyId, setBusyId] = useState<number | null>(null);
  const showToast = useToast();
  const requestId = useRef(0);

  // Закрыли — запрос сбрасывается: в следующий раз шторка открывается со
  // всеми доступными товарами, а не с остатком прошлого поиска.
  useEffect(() => {
    if (!open) setQuery("");
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const timer = setTimeout(
      async () => {
        const id = ++requestId.current;
        setItems(null);
        setFailed(false);
        try {
          const found = await searchProductsForVariant(query.trim(), scope);
          if (id !== requestId.current) return;
          setItems(found.filter((p) => !excludeIds.includes(Number(p.id))));
        } catch {
          if (id !== requestId.current) return;
          setFailed(true);
        }
      },
      query ? 350 : 0,
    );
    return () => clearTimeout(timer);
    // excludeIds меняет ссылку на каждый рендер родителя — сравниваем по
    // содержимому, иначе поиск перезапускался бы бесконечно.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, query, excludeIds.join(",")]);

  async function attach(productId: number) {
    if (groupId === null) return;
    setBusyId(productId);
    try {
      await attachToGroup(productId, groupId);
      showToast("Товар добавлен в группу вариантов", "success");
      onAttached();
    } catch (error) {
      showToast(
        error instanceof Error ? error.message : "Ошибка при добавлении товара",
        "error",
      );
    } finally {
      setBusyId(null);
    }
  }

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title="Добавить существующий товар"
      subtitle="Выберите товар для добавления в группу вариантов"
      toolbar={
        <div className="relative">
          <span
            className="material-symbols-outlined absolute left-3 top-1/2 -translate-y-1/2 text-[#6b7280]"
            style={{ fontSize: 18 }}
          >
            search
          </span>
          <input
            type="text"
            autoComplete="off"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Название или артикул товара..."
            className="w-full rounded-lg border border-[#d1d5db] bg-white py-2.5 pl-9 pr-4 text-sm text-neutral-text transition-colors placeholder:text-[#9ca3af] focus:border-primary focus:ring-1 focus:ring-primary dark:border-gray-600 dark:bg-gray-800 dark:text-white"
          />
        </div>
      }
    >
      <div className="min-h-[160px] space-y-2">
        {failed ? (
          <div className="flex h-32 flex-col items-center justify-center text-center">
            <span
              className="material-symbols-outlined mb-2 text-red-400"
              style={{ fontSize: 32 }}
            >
              error
            </span>
            <p className="text-sm text-[#9ca3af]">Ошибка поиска</p>
          </div>
        ) : items === null ? (
          <div className="flex h-32 flex-col items-center justify-center">
            <span
              className="material-symbols-outlined mb-2 animate-spin text-gray-300 dark:text-gray-600"
              style={{ fontSize: 32 }}
            >
              progress_activity
            </span>
            <p className="text-xs text-[#9ca3af]">Поиск...</p>
          </div>
        ) : items.length === 0 ? (
          <div className="flex h-32 flex-col items-center justify-center text-center">
            <span
              className="material-symbols-outlined mb-2 text-gray-300 dark:text-gray-600"
              style={{ fontSize: 32 }}
            >
              inventory_2
            </span>
            <p className="text-sm text-[#9ca3af]">
              {query ? "Товары не найдены" : "Нет доступных товаров"}
            </p>
            {query ? (
              <p className="mt-1 text-xs text-[#9ca3af]">Попробуйте другой запрос</p>
            ) : null}
          </div>
        ) : (
          items.map((item) => {
            const price = item.price != null && item.price > 0 ? item.price : null;
            const oldPrice =
              item.old_price != null && item.old_price > 0 ? item.old_price : null;
            return (
              <button
                key={item.id}
                type="button"
                disabled={busyId !== null}
                onClick={() => attach(Number(item.id))}
                className="group/item flex w-full items-center gap-3 rounded-xl border border-[#e5e7eb] p-3 text-left transition-all hover:border-primary/50 hover:bg-primary/5 disabled:opacity-60 dark:border-gray-700 dark:hover:bg-primary/10"
              >
                <div className="size-16 shrink-0 overflow-hidden rounded-xl bg-gray-100 dark:bg-gray-700">
                  {item.image_thumbnail ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img
                      src={item.image_thumbnail}
                      alt=""
                      className="h-full w-full object-cover"
                    />
                  ) : (
                    <div className="flex h-full w-full items-center justify-center">
                      <span
                        className="material-symbols-outlined text-gray-400 dark:text-gray-500"
                        style={{ fontSize: 28 }}
                      >
                        image
                      </span>
                    </div>
                  )}
                </div>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-semibold text-neutral-text transition-colors group-hover/item:text-primary dark:text-white">
                    {item.name}
                  </p>
                  <div className="mt-1 flex flex-wrap items-center gap-1.5">
                    {price !== null ? (
                      oldPrice && oldPrice > price ? (
                        <>
                          <span className="text-sm font-bold text-primary">
                            {formatPrice(price)}
                          </span>
                          <span className="ml-1.5 text-xs text-[#9ca3af] line-through">
                            {formatPrice(oldPrice)}
                          </span>
                        </>
                      ) : (
                        <span className="text-sm font-bold text-neutral-text dark:text-white">
                          {formatPrice(price)}
                        </span>
                      )
                    ) : null}
                    {item.product_group_id ? (
                      <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium text-amber-600 dark:bg-amber-900/30 dark:text-amber-400">
                        В группе
                      </span>
                    ) : null}
                  </div>
                </div>
                <span
                  className="material-symbols-outlined shrink-0 text-gray-300 transition-colors group-hover/item:text-primary dark:text-gray-600"
                  style={{ fontSize: 20 }}
                >
                  add_circle
                </span>
              </button>
            );
          })
        )}
      </div>
    </BottomSheet>
  );
}
