"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { AdminPage } from "@/components/admin/AdminPage";
import {
  DirectoryField,
  DirectoryFormSheet,
  DirectoryScreen,
  FIELD_CLASS,
} from "@/components/admin/Directory";
import { ReorderSheet } from "@/components/admin/ReorderSheet";
import { UploadOverlay } from "@/components/admin/UploadOverlay";
import { usePendingUpload } from "@/components/cabinet/usePendingUpload";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import {
  attachRoomImage,
  checkRoomImage,
  createRoom,
  deleteRoom,
  deleteRoomImage,
  fetchRooms,
  nextSortOrder,
  renameRoom,
  reorderRooms,
  ROOM_NAME_MAX,
  uploadRoomImageFile,
  validateRoomName,
  type Room,
} from "@/lib/admin-rooms";
import { plural, pluralWord } from "@/lib/format";

/**
 * Комнаты — карточки со снимком, поиск, порядок.
 *
 * Комнаты показываются плитками, а не строками: снимок и есть то, чем комната
 * отличается от соседней в приложении, и список без него отвечал бы на вопрос
 * «как называется», а не «как выглядит».
 *
 * **Числового поля «Порядок» в форме нет.** В оригинале порядок задавали и
 * числом в форме, и перетаскиванием в отдельном окне: два способа сказать одно
 * и то же расходятся ровно тогда, когда одним из них воспользовались. Осталось
 * перетаскивание, число новой комнаты считается само (в конец списка).
 *
 * Снимок уезжает на сервер сразу при выборе, но без комнаты: ручка загрузки
 * отдаёт адреса и ничего не записывает. В комнату он ставится по «Сохранить»,
 * после того как запись создана или переименована, — у новой комнаты до этого
 * нет id. Пока файл едет, сохранение его ждёт; не доехал — форма не уходит.
 */

type Sheet = { mode: "create" } | { mode: "edit"; room: Room };

export function RoomsClient() {
  const toast = useToast();
  const confirm = useConfirm();

  const [rooms, setRooms] = useState<Room[]>([]);
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const [loadError, setLoadError] = useState("");
  const [search, setSearch] = useState("");

  const [sheet, setSheet] = useState<Sheet | null>(null);
  const [sheetOpen, setSheetOpen] = useState(false);
  const [name, setName] = useState("");
  const [formError, setFormError] = useState("");
  const [saving, setSaving] = useState(false);
  const [busy, setBusy] = useState(false);

  /** Выбранный, но ещё не поставленный в комнату снимок, и его превью. */
  const [pendingFile, setPendingFile] = useState<File | null>(null);
  const upload = usePendingUpload(uploadRoomImageFile);
  const resetUpload = upload.reset;
  const [preview, setPreview] = useState<string | null>(null);
  const [dropImage, setDropImage] = useState(false);
  const fileInput = useRef<HTMLInputElement | null>(null);

  const [orderOpen, setOrderOpen] = useState(false);

  const load = useCallback(async () => {
    try {
      setRooms(await fetchRooms());
      setState("ready");
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : "Не удалось загрузить комнаты.");
      setState("error");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  // Превью живёт объектной ссылкой, и её надо отпускать: иначе выбранные один
  // за другим файлы держат память до перезагрузки страницы.
  useEffect(() => {
    if (!pendingFile) return;
    const url = URL.createObjectURL(pendingFile);
    setPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [pendingFile]);

  const shown = useMemo(() => {
    const query = search.trim().toLowerCase();
    if (!query) return rooms;
    return rooms.filter((room) => room.name.toLowerCase().includes(query));
  }, [rooms, search]);

  const openCreate = () => {
    setSheet({ mode: "create" });
    setName("");
    setPendingFile(null);
    resetUpload();
    setPreview(null);
    setDropImage(false);
    setFormError("");
    setSheetOpen(true);
  };

  const openEdit = (room: Room) => {
    setSheet({ mode: "edit", room });
    setName(room.name);
    setPendingFile(null);
    resetUpload();
    setPreview(room.image_url);
    setDropImage(false);
    setFormError("");
    setSheetOpen(true);
  };

  const chooseFile = (file: File | null) => {
    if (!file) return;
    const problem = checkRoomImage(file);
    if (problem) {
      setFormError(problem);
      return;
    }
    setFormError("");
    setDropImage(false);
    setPendingFile(file);
    upload.start(file);
  };

  const submit = async () => {
    if (!sheet) return;
    const problem = validateRoomName(name);
    if (problem) {
      setFormError(problem);
      return;
    }
    setSaving(true);
    setFormError("");
    try {
      // Файл уехал при выборе; здесь только ждём, если он ещё в пути.
      const uploaded = pendingFile ? await upload.settle() : null;
      if (pendingFile && !uploaded) {
        setFormError("Снимок не загрузился. Нажмите «Повторить» или уберите снимок.");
        return;
      }

      const trimmed = name.trim();
      const saved =
        sheet.mode === "create"
          ? await createRoom(trimmed, nextSortOrder(rooms))
          : await renameRoom(sheet.room.id, trimmed);

      let image = { image_url: saved.image_url, thumbnail_url: saved.thumbnail_url };
      if (uploaded) {
        image = await attachRoomImage(saved.id, uploaded);
      } else if (dropImage && sheet.mode === "edit") {
        await deleteRoomImage(saved.id);
        image = { image_url: null, thumbnail_url: null };
      }

      // Ответ ручки правки категории комнаты не несёт, а на экране они
      // показаны: берём их из записи, которая уже есть.
      const merged: Room = {
        ...saved,
        ...image,
        categories: sheet.mode === "edit" ? sheet.room.categories : (saved.categories ?? []),
      };
      setRooms((prev) =>
        sheet.mode === "create"
          ? [...prev, merged]
          : prev.map((room) => (room.id === merged.id ? merged : room)),
      );
      setSheetOpen(false);
      toast(sheet.mode === "create" ? "Комната создана" : "Комната сохранена");
    } catch (error) {
      setFormError(error instanceof Error ? error.message : "Не удалось сохранить комнату.");
    } finally {
      setSaving(false);
    }
  };

  const remove = async (room: Room) => {
    const linked = room.categories.length;
    const ok = await confirm({
      title: "Удалить комнату?",
      message:
        `Комната «${room.name}» исчезнет из приложения вместе со снимком.` +
        (linked
          ? ` Привязка ${plural(linked, "категории", "категорий", "категорий")} к ней тоже пропадёт.`
          : "") +
        " Вернуть её нельзя.",
      confirmLabel: "Удалить",
      danger: true,
    });
    if (!ok) return;
    setBusy(true);
    try {
      await deleteRoom(room.id);
      setRooms((prev) => prev.filter((item) => item.id !== room.id));
      setSheetOpen(false);
      toast("Комната удалена");
    } catch (error) {
      toast(error instanceof Error ? error.message : "Не удалось удалить комнату.", "error");
    } finally {
      setBusy(false);
    }
  };

  const saveOrder = async (orderedIds: number[]) => {
    try {
      await reorderRooms(orderedIds);
      const byId = new Map(rooms.map((room) => [room.id, room]));
      setRooms(
        orderedIds.flatMap((id, index) => {
          const room = byId.get(id);
          return room ? [{ ...room, sort_order: index }] : [];
        }),
      );
      setOrderOpen(false);
      toast("Порядок сохранён");
    } catch (error) {
      toast(error instanceof Error ? error.message : "Не удалось сохранить порядок.", "error");
    }
  };

  const showImage = dropImage ? null : preview;

  return (
    <AdminPage
      title="Комнаты"
      description="Разделы витрины приложения. Товары в них попадают через категории."
      actions={
        <div className="flex shrink-0 gap-2">
          <button
            type="button"
            onClick={() => setOrderOpen(true)}
            disabled={state !== "ready" || rooms.length < 2}
            className="inline-flex h-11 items-center justify-center gap-2 rounded-lg border border-neutral-border bg-white px-4 text-sm font-bold text-neutral-text shadow-sm transition-colors hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-40"
          >
            <span className="material-symbols-outlined text-[19px]">swap_vert</span>
            Порядок
          </button>
          <button
            type="button"
            onClick={openCreate}
            disabled={state !== "ready"}
            className="inline-flex h-11 items-center justify-center gap-2 rounded-lg bg-primary px-4 text-sm font-bold text-white shadow-sm transition-colors hover:bg-primary-dark disabled:cursor-not-allowed disabled:opacity-40"
          >
            <span className="material-symbols-outlined text-[19px]">add</span>
            Добавить комнату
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
        searchPlaceholder="Поиск по названию комнаты"
        count={rooms.length ? plural(shown.length, "комната", "комнаты", "комнат") : ""}
        hint={
          <span className="flex items-start gap-2">
            <span className="material-symbols-outlined mt-px shrink-0 text-[17px]">info</span>
            <span>
              Состав комнаты задаётся на странице{" "}
              <Link href="/admin/room-categories" className="font-bold text-primary">
                «Категории комнат»
              </Link>
              . Пустая комната в приложении ничего не покажет.
            </span>
          </span>
        }
        total={rooms.length}
        shown={shown.length}
        onResetSearch={() => setSearch("")}
        skeleton={<GridSkeleton />}
        empty={{
          icon: "meeting_room",
          title: "Комнат пока нет",
          text: "Добавьте первую комнату, чтобы собрать в ней категории каталога.",
          action: (
            <button
              type="button"
              onClick={openCreate}
              className="inline-flex h-10 items-center gap-2 rounded-lg bg-primary px-4 text-sm font-bold text-white transition-colors hover:bg-primary-dark"
            >
              <span className="material-symbols-outlined text-[19px]">add</span>
              Добавить комнату
            </button>
          ),
        }}
      >
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
          {shown.map((room) => (
            <article
              key={room.id}
              className="flex flex-col overflow-hidden rounded-xl border border-neutral-border bg-white shadow-sm"
            >
              <div className="flex aspect-[4/3] items-center justify-center bg-[#f0f2f4]">
                {room.image_url ? (
                  <img
                    src={room.image_url}
                    alt=""
                    className="size-full object-cover"
                    loading="lazy"
                  />
                ) : (
                  <span className="material-symbols-outlined text-[44px] text-neutral-text-secondary">
                    meeting_room
                  </span>
                )}
              </div>
              <div className="flex flex-1 flex-col gap-1 p-3">
                <p className="text-sm font-bold leading-snug text-neutral-text">{room.name}</p>
                <p className="text-xs text-neutral-text-secondary">
                  {room.categories.length
                    ? `${room.categories.length} ${pluralWord(room.categories.length, "категория", "категории", "категорий")}`
                    : "Категорий нет"}
                </p>
                <div className="mt-auto flex items-center justify-end gap-1.5 pt-2">
                  <button
                    type="button"
                    onClick={() => openEdit(room)}
                    disabled={busy}
                    aria-label={`Изменить комнату ${room.name}`}
                    className="flex size-9 items-center justify-center rounded-lg border border-neutral-border text-neutral-text-secondary transition-colors hover:bg-gray-50 hover:text-neutral-text disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    <span className="material-symbols-outlined text-[19px]">edit</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => void remove(room)}
                    disabled={busy}
                    aria-label={`Удалить комнату ${room.name}`}
                    className="flex size-9 items-center justify-center rounded-lg border border-red-100 text-red-500 transition-colors hover:bg-red-50 hover:text-red-700 disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    <span className="material-symbols-outlined text-[19px]">delete</span>
                  </button>
                </div>
              </div>
            </article>
          ))}
        </div>
      </DirectoryScreen>

      <DirectoryFormSheet
        open={sheetOpen}
        onClose={() => setSheetOpen(false)}
        title={sheet?.mode === "edit" ? "Изменить комнату" : "Добавить комнату"}
        error={formError}
        saving={saving}
        onSubmit={() => void submit()}
        onDelete={sheet?.mode === "edit" ? () => void remove(sheet.room) : undefined}
      >
        <DirectoryField
          label="Название"
          required
          counter={{ length: name.length, max: ROOM_NAME_MAX }}
        >
          <input
            type="text"
            value={name}
            autoComplete="off"
            onChange={(event) => {
              setName(event.target.value);
              setFormError("");
            }}
            placeholder="Например: Кухня"
            className={FIELD_CLASS}
          />
        </DirectoryField>

        <div>
          <p className="text-sm font-medium text-neutral-text">Снимок комнаты</p>
          <div className="mt-1.5 flex items-center gap-3">
            <div className="relative size-24 shrink-0 overflow-hidden rounded-lg">
              <button
                type="button"
                onClick={() => fileInput.current?.click()}
                className="flex size-full items-center justify-center overflow-hidden rounded-lg border border-dashed border-neutral-border bg-[#f0f2f4] transition-colors hover:bg-gray-100"
              >
                {showImage ? (
                  <img src={showImage} alt="" className="size-full object-cover" />
                ) : (
                  <span className="material-symbols-outlined text-[28px] text-neutral-text-secondary">
                    add_photo_alternate
                  </span>
                )}
              </button>
              {pendingFile ? (
                <UploadOverlay
                  status={upload.status}
                  error={upload.error}
                  compact
                  onRetry={() => {
                    setFormError("");
                    upload.retry();
                  }}
                />
              ) : null}
            </div>
            <div className="min-w-0 text-xs leading-relaxed text-neutral-text-secondary">
              <p>PNG, JPEG, GIF или WEBP. До 10 МБ.</p>
              <p className="mt-0.5">Снимок видно в приложении на плитке комнаты.</p>
              {pendingFile && upload.status === "uploading" ? (
                <p className="mt-0.5 font-bold text-neutral-text">Снимок загружается…</p>
              ) : null}
              {pendingFile && upload.status === "error" ? (
                <p className="mt-0.5 font-bold text-red-600">
                  Снимок не загрузился. {upload.error}
                </p>
              ) : null}
              {showImage ? (
                <button
                  type="button"
                  onClick={() => {
                    setPendingFile(null);
                    resetUpload();
                    setDropImage(true);
                  }}
                  className="mt-1.5 font-bold text-red-600 transition-colors hover:text-red-700"
                >
                  Убрать снимок
                </button>
              ) : null}
            </div>
          </div>
          <input
            ref={fileInput}
            type="file"
            accept="image/png,image/jpeg,image/gif,image/webp"
            hidden
            onChange={(event) => {
              chooseFile(event.target.files?.[0] ?? null);
              event.target.value = "";
            }}
          />
        </div>
      </DirectoryFormSheet>

      <ReorderSheet
        open={orderOpen}
        onClose={() => setOrderOpen(false)}
        title="Порядок комнат"
        subtitle="В этом порядке они стоят в приложении"
        items={rooms.map((room) => ({
          id: room.id,
          name: room.name,
          imageUrl: room.thumbnail_url ?? room.image_url,
          icon: "meeting_room",
        }))}
        onSave={saveOrder}
      />
    </AdminPage>
  );
}

function GridSkeleton() {
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
      {[0, 1, 2, 3, 4, 5, 6, 7].map((card) => (
        <div
          key={card}
          className="overflow-hidden rounded-xl border border-neutral-border bg-white shadow-sm"
        >
          <div className="aspect-[4/3] animate-pulse bg-gray-200" />
          <div className="space-y-2 p-3">
            <div className="h-4 w-24 animate-pulse rounded bg-gray-200" />
            <div className="h-3 w-16 animate-pulse rounded bg-gray-200" />
          </div>
        </div>
      ))}
    </div>
  );
}
