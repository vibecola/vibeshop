"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";

import { Icon } from "@/components/icons";
import { useToast } from "@/components/ui/Toast";
import { loadFavorites, pluralProducts, setFavorite } from "@/lib/expert-catalog";
import type { PickedProduct } from "@/lib/interior-products";
import { formatNumber } from "@/lib/products";

import { CatalogCard } from "./CatalogCard";
import { EmptyState, SkeletonTile } from "./states";
import { PageColumn } from "@/components/cabinet/PageColumn";

/**
 * Избранное специалиста — порт клиентской части `static/js/favorites.js`.
 *
 * Список приходит из api-server целиком, поэтому отбор по названию считается
 * здесь же, без похода в сеть: у ручки есть параметр `search`, но спрашивать её
 * на каждую букву ради списка, который уже лежит в памяти, незачем.
 *
 * Три отличия от оригинала, и все три про поведение.
 *
 * **Список не обрывался на двадцатом товаре.** Оригинал звал `/api/favorites/`
 * без параметров, а у ручки `page_size` по умолчанию двадцать: у кого избранного
 * больше, тот остального не видел вовсе и никак об этом не узнавал. Обход
 * страниц теперь в `fetchFavorites` — он же кормит отметки каталога.
 *
 * **Отказ сервера виден.** Оригинал на неудачное удаление не делал ничего:
 * карточка оставалась на месте, и это читалось как «кнопка не нажимается».
 * Здесь карточка уходит сразу, а отказ возвращает её и говорит вслух — этим
 * занимается общий `FavoriteButton`.
 *
 * **Вопроса «точно убрать?» нет намеренно.** Действие обратимо одним нажатием
 * по тому же сердцу в каталоге, а диалог на каждое такое нажатие приучает
 * закрывать диалоги не читая — тогда он не сработает там, где действительно
 * нужен.
 *
 * Скелетон показывается только на первой загрузке: дальше список меняется
 * нашими же руками, и подменять его пульсирующими прямоугольниками нечему.
 */

type ViewState = "loading" | "list" | "empty" | "error";

/** Сколько плитка гаснет, прежде чем уйти из списка. Столько же в `CatalogCard`. */
const EXIT_MS = 200;

export function FavoritesClient() {
  const showToast = useToast();
  const [items, setItems] = useState<PickedProduct[]>([]);
  const [view, setView] = useState<ViewState>("loading");
  const [needle, setNeedle] = useState("");
  const [attempt, setAttempt] = useState(0);
  const requestId = useRef(0);

  useEffect(() => {
    const id = ++requestId.current;
    setView("loading");
    loadFavorites()
      .then((list) => {
        if (id !== requestId.current) return;
        setItems(list);
        setView(list.length ? "list" : "empty");
      })
      .catch(() => {
        if (id !== requestId.current) return;
        setView("error");
      });
  }, [attempt]);

  const shown = useMemo(() => {
    const text = needle.trim().toLowerCase();
    if (!text) return items;
    return items.filter(
      (product) =>
        product.name.toLowerCase().includes(text) ||
        product.category.toLowerCase().includes(text),
    );
  }, [items, needle]);

  /**
   * Три состояния вместо двух, и это не усложнение ради усложнения.
   *
   * Нажали сердце — товар теряет отметку сразу (`unmarked`): отклик обязан
   * случиться под пальцем, а не после ответа сервера. Убрать карточку из
   * списка в этот же момент нельзя: вместе с ней размонтировалась бы кнопка,
   * которая держит запрос, и вернуть товар после отказа было бы уже некому.
   * Поэтому карточка стоит на месте до ответа, потом гаснет (`leaving`) и
   * только после этого уходит из списка. Отказ возвращает отметку и ничего не
   * убирает.
   */
  const [unmarked, setUnmarked] = useState<Set<number>>(new Set());
  const [leaving, setLeaving] = useState<Set<number>>(new Set());
  const exitTimers = useRef<ReturnType<typeof setTimeout>[]>([]);

  useEffect(() => {
    const pending = exitTimers.current;
    return () => pending.forEach(clearTimeout);
  }, []);

  function changeFavorite(productId: number, next: boolean) {
    setUnmarked((prev) => {
      const copy = new Set(prev);
      if (next) copy.delete(productId);
      else copy.add(productId);
      return copy;
    });
  }

  /**
   * Вернуть товар после случайного нажатия по сердцу.
   *
   * Сердце стоит в углу плитки, и промах на 44px убирал товар из списка
   * насовсем: искать его приходилось в каталоге заново. Теперь тост держит
   * «Вернуть» семь секунд; нажатие ставит отметку обратно и возвращает плитку
   * на прежнее место, а не в конец.
   */
  function restoreFavorite(product: PickedProduct, index: number) {
    setUnmarked((prev) => {
      const copy = new Set(prev);
      copy.delete(product.id);
      return copy;
    });
    setItems((prev) => {
      if (prev.some((row) => row.id === product.id)) return prev;
      const copy = [...prev];
      copy.splice(Math.min(index, copy.length), 0, product);
      return copy;
    });
    setView("list");
    setFavorite(product.id, true).catch(() => {
      showToast("Не удалось вернуть в избранное", "error");
      setItems((prev) => prev.filter((row) => row.id !== product.id));
    });
  }

  function settleFavorite(productId: number, ok: boolean, next: boolean) {
    if (!ok || next) return;
    const index = items.findIndex((row) => row.id === productId);
    const product = items[index];
    setLeaving((prev) => new Set(prev).add(productId));
    exitTimers.current.push(
      setTimeout(() => {
        setItems((prev) => prev.filter((row) => row.id !== productId));
        setLeaving((prev) => {
          const copy = new Set(prev);
          copy.delete(productId);
          return copy;
        });
      }, EXIT_MS),
    );
    if (product) {
      showToast("Убрано из избранного", {
        type: "info",
        action: { label: "Вернуть", onClick: () => restoreFavorite(product, index) },
      });
    }
  }

  // Пустой список после удаления последнего товара — это уже пустой раздел, а
  // не выдача: экран обязан сказать, куда идти за товарами.
  useEffect(() => {
    if (view === "list" && items.length === 0) setView("empty");
  }, [view, items.length]);

  return (
    <PageColumn bleed topBar gap={false}>
      <div className="flex flex-col gap-3 px-4 pt-3 md:gap-4 md:px-0 md:pt-6">
        <div className="flex items-baseline justify-between gap-3 md:items-center">
          <div className="min-w-0">
            <h1 className="text-2xl font-bold leading-7 tracking-tight text-neutral-text md:text-4xl">
              Избранное
            </h1>
            <p className="mt-0.5 hidden text-sm text-neutral-text-secondary md:block">
              Товары, отложенные для ваших проектов.
            </p>
          </div>
          {view === "list" ? (
            <span className="shrink-0 whitespace-nowrap text-[13px] text-neutral-text-secondary">
              {formatNumber(items.length)} {pluralProducts(items.length)}
            </span>
          ) : null}
        </div>

        {view === "list" ? (
          <div className="relative md:max-w-md">
            <div className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3">
              <Icon name="search" className="text-xl text-gray-400" />
            </div>
            <input
              value={needle}
              onChange={(event) => setNeedle(event.target.value)}
              type="search"
              aria-label="Поиск по избранному"
              placeholder="Поиск по названию"
              className="block h-11 w-full rounded-[10px] border-none bg-[#f0f2f4] pl-10 pr-3 text-sm text-gray-900 placeholder:text-gray-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-primary"
            />
          </div>
        ) : null}
      </div>

      {view === "loading" ? (
        <div className="grid grid-cols-2 gap-3 px-4 pt-3 md:grid-cols-3 md:gap-6 md:px-0 md:pt-6">
          {[0, 1, 2, 3, 4, 5].map((i) => (
            <SkeletonTile key={i} />
          ))}
        </div>
      ) : null}

      {view === "empty" ? (
        <EmptyState
          icon="favorite"
          disc
          title="Пока пусто"
          text="Добавляйте товары из каталога, чтобы быстро находить их здесь."
        >
          <Link
            href="/expert/catalog"
            className="mt-1 inline-flex h-12 items-center justify-center gap-2 rounded-xl bg-primary px-5 text-[15px] font-bold text-white shadow-sm transition-[background-color,scale] duration-fast ease-settle hover:bg-primary-dark active:scale-95"
          >
            <Icon name="storefront" className="text-[22px]" />
            Перейти в каталог
          </Link>
        </EmptyState>
      ) : null}

      {view === "error" ? (
        <EmptyState
          icon="error"
          iconClass="text-red-500"
          title="Не удалось загрузить избранное"
          text="Проверьте соединение и попробуйте снова. Сами товары никуда не делись."
        >
          <button
            type="button"
            onClick={() => setAttempt((n) => n + 1)}
            className="inline-flex h-12 items-center justify-center gap-2 rounded-xl px-4 text-[15px] font-bold text-primary transition-colors hover:text-primary-dark"
          >
            <Icon name="refresh" className="text-xl" />
            Повторить
          </button>
        </EmptyState>
      ) : null}

      {view === "list" ? (
        shown.length ? (
          <div className="grid grid-cols-2 gap-3 px-4 pt-3 md:grid-cols-3 md:gap-6 md:px-0 md:pt-6">
            {shown.map((product) => (
              <CatalogCard
                key={product.id}
                product={product}
                favorite={!unmarked.has(product.id)}
                leaving={leaving.has(product.id)}
                onFavoriteChange={(next) => changeFavorite(product.id, next)}
                onFavoriteSettled={(ok, next) => settleFavorite(product.id, ok, next)}
              />
            ))}
          </div>
        ) : (
          <EmptyState
            icon="search_off"
            title="Ничего не нашлось"
            text="В избранном нет товара с таким названием."
          >
            <button
              type="button"
              onClick={() => setNeedle("")}
              className="inline-flex h-12 items-center justify-center rounded-xl px-4 text-[15px] font-bold text-primary transition-colors hover:text-primary-dark"
            >
              Очистить поиск
            </button>
          </EmptyState>
        )
      ) : null}
    </PageColumn>
  );
}
