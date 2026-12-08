"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";

import { AdminPage } from "@/components/admin/AdminPage";
import { DirectoryScreen } from "@/components/admin/Directory";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import {
  fetchCategoryTree,
  flattenCategories,
  linkCategories,
  reorderRoomCategories,
  unlinkCategory,
  type FlatCategory,
} from "@/lib/admin-room-categories";
import { fetchRooms, type Room, type RoomCategory } from "@/lib/admin-rooms";
import { plural, pluralWord } from "@/lib/format";

import { AddCategoriesSheet } from "./AddCategoriesSheet";
import { CategoryProductsSheet } from "./CategoryProductsSheet";

/**
 * Привязка категорий к комнатам.
 *
 * Экран отвечает на два вопроса: что лежит в комнате и в каком порядке это
 * увидит человек в приложении. Порядок здесь не украшение: он уезжает в
 * `room_rank_<id>` документа товара и задаёт выдачу внутри комнаты.
 *
 * **Комнаты и их состав приезжают одним запросом.** Оригинал брал список
 * комнат, а потом спрашивал каждую комнату отдельно ради поля `categories`,
 * которое уже было в первом ответе: двадцать комнат означали двадцать один
 * запрос на каждое открытие страницы.
 *
 * Порядок внутри комнаты меняют стрелки, а не перетаскивание, и это тот же
 * выбор, что был в оригинале. Категорий в комнате единицы, список открыт не
 * весь, а строка живёт внутри раскрытой комнаты: жест переноса пришлось бы
 * ограничить пределами одной комнаты, и это правило существовало бы только
 * здесь.
 */

type ProductsTarget = { id: number; name: string };

export function RoomCategoriesClient() {
  const toast = useToast();
  const confirm = useConfirm();

  const [rooms, setRooms] = useState<Room[]>([]);
  const [flat, setFlat] = useState<FlatCategory[]>([]);
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const [loadError, setLoadError] = useState("");
  const [search, setSearch] = useState("");
  const [expanded, setExpanded] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState<number | null>(null);

  const [addRoomId, setAddRoomId] = useState<number | null>(null);
  const [addOpen, setAddOpen] = useState(false);

  const [products, setProducts] = useState<ProductsTarget | null>(null);
  const [productsOpen, setProductsOpen] = useState(false);

  const load = useCallback(async () => {
    try {
      const [roomList, tree] = await Promise.all([fetchRooms(), fetchCategoryTree()]);
      setRooms(roomList);
      setFlat(flattenCategories(tree));
      setExpanded((prev) => {
        // Первая комната раскрыта: страница с одними закрытыми строками не
        // показывает того, ради чего её открыли.
        if (prev.size || !roomList.length) return prev;
        return new Set([roomList[0].id]);
      });
      setState("ready");
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : "Не удалось загрузить данные.");
      setState("error");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const pathOf = useMemo(() => {
    const map = new Map(flat.map((item) => [item.node.id, item.path]));
    return (id: number) => map.get(id) ?? "";
  }, [flat]);

  /**
   * Что показывать по запросу.
   *
   * Совпало название комнаты — показываем её целиком; совпали категории —
   * показываем только их. Комната без совпадений пропадает вовсе.
   */
  const visible = useMemo(() => {
    const query = search.trim().toLowerCase();
    if (!query) return rooms.map((room) => ({ room, categories: room.categories }));
    return rooms.flatMap((room) => {
      if (room.name.toLowerCase().includes(query)) {
        return [{ room, categories: room.categories }];
      }
      const matched = room.categories.filter(
        (category) =>
          category.name.toLowerCase().includes(query) ||
          pathOf(category.id).toLowerCase().includes(query),
      );
      return matched.length ? [{ room, categories: matched }] : [];
    });
  }, [rooms, search, pathOf]);

  const linkedTotal = rooms.reduce((sum, room) => sum + room.categories.length, 0);
  const addRoom = rooms.find((room) => room.id === addRoomId) ?? null;

  const patchRoom = (roomId: number, categories: RoomCategory[]) => {
    setRooms((prev) =>
      prev.map((room) => (room.id === roomId ? { ...room, categories } : room)),
    );
  };

  const add = async (categoryIds: number[]) => {
    if (addRoomId === null) return;
    const roomId = addRoomId;
    try {
      await linkCategories(roomId, categoryIds);
      const room = rooms.find((item) => item.id === roomId);
      const added = categoryIds.flatMap((id) => {
        const found = flat.find((item) => item.node.id === id);
        if (!found) return [];
        return [
          {
            id: found.node.id,
            name: found.node.name,
            parent_id: found.node.parent_id,
            sort_order: found.node.sort_order,
            icon: found.node.icon,
          } satisfies RoomCategory,
        ];
      });
      patchRoom(roomId, [...(room?.categories ?? []), ...added]);
      setExpanded((prev) => new Set(prev).add(roomId));
      setAddOpen(false);
      toast(`Добавлено: ${plural(added.length, "категория", "категории", "категорий")}`);
    } catch (error) {
      toast(
        error instanceof Error ? error.message : "Не удалось привязать категории.",
        "error",
      );
    }
  };

  const unlink = async (room: Room, category: RoomCategory) => {
    const ok = await confirm({
      title: "Отвязать категорию?",
      message: `«${category.name}» пропадёт из комнаты «${room.name}». Товары этой категории перестанут попадать в неё. Сама категория и её товары останутся.`,
      confirmLabel: "Отвязать",
      danger: true,
      icon: "link_off",
    });
    if (!ok) return;
    setBusy(room.id);
    try {
      await unlinkCategory(room.id, category.id);
      patchRoom(
        room.id,
        room.categories.filter((item) => item.id !== category.id),
      );
      toast("Категория отвязана");
    } catch (error) {
      toast(error instanceof Error ? error.message : "Не удалось отвязать категорию.", "error");
    } finally {
      setBusy(null);
    }
  };

  /**
   * Перестановка показывается сразу, а при отказе возвращается назад.
   *
   * Ждать ответа сервера, чтобы сдвинуть строку, значило бы держать нажатую
   * стрелку без отклика; поэтому список едет сразу, а прежний порядок лежит
   * рядом ровно до ответа.
   */
  const move = async (room: Room, index: number, delta: number) => {
    const target = index + delta;
    if (target < 0 || target >= room.categories.length) return;
    const previous = room.categories;
    const next = [...previous];
    const [moved] = next.splice(index, 1);
    next.splice(target, 0, moved);
    patchRoom(room.id, next);
    try {
      await reorderRoomCategories(
        room.id,
        next.map((category) => category.id),
      );
    } catch (error) {
      patchRoom(room.id, previous);
      toast(error instanceof Error ? error.message : "Не удалось изменить порядок.", "error");
    }
  };

  return (
    <AdminPage
      title="Категории комнат"
      description="Какие полки каталога попадают в комнату и в каком порядке."
      actions={
        <div className="grid shrink-0 grid-cols-2 gap-2 sm:flex">
          <button
            type="button"
            onClick={() => setExpanded(new Set(rooms.map((room) => room.id)))}
            disabled={state !== "ready"}
            className="inline-flex h-11 min-w-0 items-center justify-center gap-2 whitespace-nowrap rounded-lg border border-neutral-border bg-white px-3 text-sm font-bold sm:px-4 text-neutral-text shadow-sm transition-colors hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-40"
          >
            <span className="material-symbols-outlined text-[19px]">unfold_more</span>
            Раскрыть все
          </button>
          <button
            type="button"
            onClick={() => setExpanded(new Set())}
            disabled={state !== "ready"}
            className="inline-flex h-11 min-w-0 items-center justify-center gap-2 whitespace-nowrap rounded-lg border border-neutral-border bg-white px-3 text-sm font-bold sm:px-4 text-neutral-text shadow-sm transition-colors hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-40"
          >
            <span className="material-symbols-outlined text-[19px]">unfold_less</span>
            Свернуть все
          </button>
        </div>
      }
    >
      <DirectoryScreen
        state={state}
        errorText={loadError}
        onRetry={() => {
          setState("loading");
          void load();
        }}
        search={search}
        onSearchChange={setSearch}
        searchPlaceholder="Комната или категория"
        count={
          rooms.length
            ? `${visible.length} из ${rooms.length} ${pluralWord(rooms.length, "комнаты", "комнат", "комнат")}, привязано ${linkedTotal}`
            : ""
        }
        hint={
          <span className="flex items-start gap-2">
            <span className="material-symbols-outlined mt-px shrink-0 text-[17px]">info</span>
            <span>
              Порядок категорий задаёт выдачу товаров внутри комнаты. Верхняя
              категория показывается первой.
            </span>
          </span>
        }
        total={rooms.length}
        shown={visible.length}
        onResetSearch={() => setSearch("")}
        empty={{
          icon: "meeting_room",
          title: "Комнат пока нет",
          text: "Категории привязывают к комнате, а комнат ещё нет.",
          action: (
            <Link
              href="/admin/rooms"
              className="inline-flex h-10 items-center gap-2 rounded-lg bg-primary px-4 text-sm font-bold text-white transition-colors hover:bg-primary-dark"
            >
              <span className="material-symbols-outlined text-[19px]">meeting_room</span>
              Перейти к комнатам
            </Link>
          ),
        }}
      >
        <div className="divide-y divide-neutral-border overflow-hidden rounded-xl border border-neutral-border bg-white shadow-sm">
          {visible.map(({ room, categories }) => {
            const isOpen = expanded.has(room.id) || (!!search.trim() && categories.length > 0);
            const locked = busy === room.id;

            return (
              <section key={room.id}>
                <div className="flex items-center gap-3 px-4 py-3">
                  <button
                    type="button"
                    onClick={() =>
                      setExpanded((prev) => {
                        const next = new Set(prev);
                        if (next.has(room.id)) next.delete(room.id);
                        else next.add(room.id);
                        return next;
                      })
                    }
                    aria-expanded={isOpen}
                    className="flex min-w-0 flex-1 items-center gap-3 text-left"
                  >
                    <span className="flex size-6 shrink-0 items-center justify-center text-neutral-text-secondary">
                      <span
                        className="material-symbols-outlined text-[19px] transition-transform duration-fast ease-settle"
                        style={{ transform: isOpen ? "none" : "rotate(-90deg)" }}
                      >
                        expand_more
                      </span>
                    </span>
                    <span className="flex size-10 shrink-0 items-center justify-center overflow-hidden rounded-lg bg-[#f0f2f4]">
                      {room.thumbnail_url || room.image_url ? (
                        <img
                          src={room.thumbnail_url ?? room.image_url ?? ""}
                          alt=""
                          className="size-full object-cover"
                          loading="lazy"
                        />
                      ) : (
                        <span className="material-symbols-outlined text-[21px] text-neutral-text-secondary">
                          meeting_room
                        </span>
                      )}
                    </span>
                    <span className="min-w-0">
                      <span className="line-clamp-2 break-words text-sm font-bold text-neutral-text sm:line-clamp-1">
                        {room.name}
                      </span>
                      <span className="block text-xs text-neutral-text-secondary">
                        {room.categories.length
                          ? plural(
                              room.categories.length,
                              "категория",
                              "категории",
                              "категорий",
                            )
                          : "Категорий нет"}
                      </span>
                    </span>
                  </button>

                  <button
                    type="button"
                    onClick={() => {
                      setAddRoomId(room.id);
                      setAddOpen(true);
                    }}
                    disabled={locked}
                    aria-label={`Добавить категории в комнату ${room.name}`}
                    className="inline-flex size-10 shrink-0 items-center justify-center gap-1.5 rounded-lg border border-primary/20 bg-primary/5 text-xs font-bold text-primary transition-colors hover:bg-primary/10 disabled:cursor-not-allowed disabled:opacity-40 sm:h-9 sm:w-auto sm:px-3"
                  >
                    <span className="material-symbols-outlined text-[18px] sm:text-[16px]">add_link</span>
                    {/* На телефоне кнопка значком: подпись отнимала у названия
                        комнаты половину строки. */}
                    <span className="hidden sm:inline">Добавить</span>
                  </button>
                </div>

                {isOpen ? (
                  <div className="border-t border-neutral-border/60 bg-[#fbfcfd]">
                    {categories.length === 0 ? (
                      <p className="flex items-center gap-2 px-4 py-3 text-sm sm:pl-16 text-neutral-text-secondary">
                        <span className="material-symbols-outlined text-[19px]">link_off</span>
                        Ни одной категории. Комната покажет пустую полку.
                      </p>
                    ) : (
                      categories.map((category, index) => {
                        // Стрелки работают на полном списке комнаты. При поиске
                        // видны не все категории, и «выше» означало бы не то,
                        // что на экране.
                        const canMove = !search.trim() && room.categories.length > 1;
                        return (
                          // На телефоне кнопки уходят второй строкой под название:
                          // в одну строку с четырьмя кнопками от названия
                          // оставалось «Диван…», и понять, что за полка, было нельзя.
                          <div
                            key={category.id}
                            className="flex flex-wrap items-center gap-x-2 gap-y-0.5 py-2 pl-4 pr-2 sm:flex-nowrap sm:pl-16 sm:pr-4"
                          >
                            <span className="w-5 shrink-0 text-center text-xs tabular-nums text-neutral-text-secondary">
                              {index + 1}
                            </span>
                            <span className="flex size-7 shrink-0 items-center justify-center rounded-md bg-primary/10 text-primary">
                              <span className="material-symbols-outlined text-[15px]">
                                {category.icon || "category"}
                              </span>
                            </span>
                            <span className="min-w-0 flex-1">
                              <span className="line-clamp-2 break-words text-sm font-medium text-neutral-text sm:line-clamp-1">
                                {category.name}
                              </span>
                              {pathOf(category.id) &&
                              pathOf(category.id) !== category.name ? (
                                <span className="line-clamp-2 break-words text-xs text-neutral-text-secondary sm:line-clamp-1">
                                  {pathOf(category.id)}
                                </span>
                              ) : null}
                            </span>

                            <span className="flex w-full shrink-0 items-center justify-end sm:w-auto">
                            {canMove ? (
                              <span className="flex shrink-0 items-center">
                                <button
                                  type="button"
                                  onClick={() => void move(room, index, -1)}
                                  disabled={index === 0}
                                  aria-label={`Поднять «${category.name}» выше`}
                                  className="flex size-9 items-center justify-center rounded-lg text-neutral-text-secondary sm:size-8 transition-colors hover:bg-primary/10 hover:text-primary disabled:opacity-25"
                                >
                                  <span className="material-symbols-outlined text-[17px]">
                                    arrow_upward
                                  </span>
                                </button>
                                <button
                                  type="button"
                                  onClick={() => void move(room, index, 1)}
                                  disabled={index === room.categories.length - 1}
                                  aria-label={`Опустить «${category.name}» ниже`}
                                  className="flex size-9 items-center justify-center rounded-lg text-neutral-text-secondary sm:size-8 transition-colors hover:bg-primary/10 hover:text-primary disabled:opacity-25"
                                >
                                  <span className="material-symbols-outlined text-[17px]">
                                    arrow_downward
                                  </span>
                                </button>
                              </span>
                            ) : null}

                            <button
                              type="button"
                              onClick={() => {
                                setProducts({ id: category.id, name: category.name });
                                setProductsOpen(true);
                              }}
                              aria-label={`Товары категории ${category.name}`}
                              title="Показать товары"
                              className="flex size-9 shrink-0 items-center justify-center rounded-lg text-neutral-text-secondary sm:size-8 transition-colors hover:bg-primary/10 hover:text-primary"
                            >
                              <span className="material-symbols-outlined text-[17px]">
                                inventory_2
                              </span>
                            </button>
                            <button
                              type="button"
                              onClick={() => void unlink(room, category)}
                              disabled={locked}
                              aria-label={`Отвязать ${category.name} от комнаты ${room.name}`}
                              title="Отвязать"
                              className="flex size-9 shrink-0 items-center justify-center rounded-lg text-neutral-text-secondary sm:size-8 transition-colors hover:bg-red-50 hover:text-red-600 disabled:cursor-not-allowed disabled:opacity-40"
                            >
                              <span className="material-symbols-outlined text-[17px]">
                                link_off
                              </span>
                            </button>
                            </span>
                          </div>
                        );
                      })
                    )}
                  </div>
                ) : null}
              </section>
            );
          })}
        </div>
      </DirectoryScreen>

      <AddCategoriesSheet
        open={addOpen}
        onClose={() => setAddOpen(false)}
        room={addRoom}
        flat={flat}
        onSubmit={add}
        onViewProducts={(id, name) => {
          setProducts({ id, name });
          setProductsOpen(true);
        }}
      />

      <CategoryProductsSheet
        open={productsOpen}
        onClose={() => setProductsOpen(false)}
        category={products}
      />
    </AdminPage>
  );
}
