"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import { AdminPage } from "@/components/admin/AdminPage";
import {
  DirectoryField,
  DirectoryFormSheet,
  DirectoryRow,
  DirectoryScreen,
  FIELD_CLASS,
  Highlight,
} from "@/components/admin/Directory";
import { ReorderSheet } from "@/components/admin/ReorderSheet";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import {
  createSegment,
  deleteSegment,
  fetchSegments,
  renameSegment,
  reorderSegments,
  SEGMENT_NAME_MAX,
  validateSegmentName,
  type Segment,
} from "@/lib/admin-segments";
import { plural } from "@/lib/format";

/**
 * Сегменты специалистов — список, поиск, порядок выдачи.
 *
 * Slug в форме не спрашивают: его собирает сервер из названия и перегенерирует
 * при переименовании. В списке он показан, потому что по нему сегмент узнают в
 * ответах API и в фильтрах приложения.
 *
 * Порядок меняется в отдельной шторке (`ReorderSheet`), а не перетаскиванием
 * прямо в списке. Причина в поиске: набранный запрос показывает часть списка, и
 * «поднять выше» посреди отфильтрованного означает не то, что видно. Оригинал
 * решал это тем, что гасил перенос, пока в поиске что-то есть, и просил сбросить
 * запрос.
 */

type Sheet = { mode: "create" } | { mode: "edit"; segment: Segment };

export function SegmentsClient() {
  const toast = useToast();
  const confirm = useConfirm();

  const [segments, setSegments] = useState<Segment[]>([]);
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const [loadError, setLoadError] = useState("");
  const [search, setSearch] = useState("");

  const [sheet, setSheet] = useState<Sheet | null>(null);
  const [sheetOpen, setSheetOpen] = useState(false);
  const [name, setName] = useState("");
  const [formError, setFormError] = useState("");
  const [saving, setSaving] = useState(false);

  const [orderOpen, setOrderOpen] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setSegments(await fetchSegments());
      setState("ready");
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : "Не удалось загрузить сегменты.");
      setState("error");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const shown = useMemo(() => {
    const query = search.trim().toLowerCase();
    if (!query) return segments;
    return segments.filter(
      (segment) =>
        segment.name.toLowerCase().includes(query) ||
        segment.slug.toLowerCase().includes(query),
    );
  }, [segments, search]);

  const openCreate = () => {
    setSheet({ mode: "create" });
    setName("");
    setFormError("");
    setSheetOpen(true);
  };

  const openEdit = (segment: Segment) => {
    setSheet({ mode: "edit", segment });
    setName(segment.name);
    setFormError("");
    setSheetOpen(true);
  };

  const submit = async () => {
    if (!sheet) return;
    const problem = validateSegmentName(name);
    if (problem) {
      setFormError(problem);
      return;
    }
    setSaving(true);
    setFormError("");
    try {
      const trimmed = name.trim();
      if (sheet.mode === "create") {
        const created = await createSegment(trimmed);
        setSegments((prev) => [...prev, created]);
        toast("Сегмент добавлен");
      } else {
        const saved = await renameSegment(sheet.segment.id, trimmed);
        setSegments((prev) => prev.map((item) => (item.id === saved.id ? saved : item)));
        toast("Сегмент изменён");
      }
      setSheetOpen(false);
    } catch (error) {
      setFormError(error instanceof Error ? error.message : "Не удалось сохранить сегмент.");
    } finally {
      setSaving(false);
    }
  };

  const remove = async (segment: Segment) => {
    const ok = await confirm({
      title: "Удалить сегмент?",
      message: `Сегмент «${segment.name}» исчезнет из профилей специалистов, которые в нём числятся. Вернуть его нельзя.`,
      confirmLabel: "Удалить",
      danger: true,
    });
    if (!ok) return;
    setBusy(true);
    try {
      await deleteSegment(segment.id);
      setSegments((prev) => prev.filter((item) => item.id !== segment.id));
      setSheetOpen(false);
      toast("Сегмент удалён");
    } catch (error) {
      toast(error instanceof Error ? error.message : "Не удалось удалить сегмент.", "error");
    } finally {
      setBusy(false);
    }
  };

  const saveOrder = async (orderedIds: number[]) => {
    try {
      await reorderSegments(orderedIds);
      const byId = new Map(segments.map((segment) => [segment.id, segment]));
      setSegments(
        orderedIds.flatMap((id, index) => {
          const segment = byId.get(id);
          return segment ? [{ ...segment, sort_order: index }] : [];
        }),
      );
      setOrderOpen(false);
      toast("Порядок сохранён");
    } catch (error) {
      toast(error instanceof Error ? error.message : "Не удалось сохранить порядок.", "error");
    }
  };

  return (
    <AdminPage
      title="Сегменты специалистов"
      description="Группы, в которых специалисты оказывают услуги."
      actions={
        /* На телефоне главное действие во всю ширину, а «Порядок» — значком
           справа от него: две подписи рядом в 320px рвут кнопку на две строки.
           Порядок в разметке тот же, что на широком экране, ряд просто
           перевёрнут. */
        <div className="flex shrink-0 flex-row-reverse gap-2 md:flex-row">
          <button
            type="button"
            onClick={() => setOrderOpen(true)}
            disabled={state !== "ready" || segments.length < 2}
            aria-label="Порядок"
            title="Порядок"
            className="inline-flex size-11 shrink-0 items-center justify-center gap-2 rounded-lg border border-neutral-border bg-white text-sm font-bold text-neutral-text shadow-sm transition-colors hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-40 md:w-auto md:px-4"
          >
            <span className="material-symbols-outlined text-[19px]">swap_vert</span>
            <span className="hidden md:inline">Порядок</span>
          </button>
          <button
            type="button"
            onClick={openCreate}
            disabled={state !== "ready"}
            className="inline-flex h-11 flex-1 items-center justify-center gap-2 rounded-lg bg-primary px-4 text-sm font-bold text-white shadow-sm transition-colors hover:bg-primary-dark disabled:cursor-not-allowed disabled:opacity-40 md:flex-none"
          >
            <span className="material-symbols-outlined text-[19px]">add</span>
            Добавить сегмент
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
        searchPlaceholder="Поиск по названию или slug"
        count={segments.length ? plural(shown.length, "сегмент", "сегмента", "сегментов") : ""}
        hint={
          <span className="flex items-start gap-2">
            <span className="material-symbols-outlined mt-px shrink-0 text-[17px]">info</span>
            <span>
              Порядок сегментов задаёт кнопка «Порядок». В нём их видит специалист
              при выборе.
            </span>
          </span>
        }
        total={segments.length}
        shown={shown.length}
        onResetSearch={() => setSearch("")}
        empty={{
          icon: "category",
          title: "Сегментов пока нет",
          text: "Добавьте первый сегмент, чтобы специалисты могли указать направление работы.",
          action: (
            <button
              type="button"
              onClick={openCreate}
              className="inline-flex h-10 items-center gap-2 rounded-lg bg-primary px-4 text-sm font-bold text-white transition-colors hover:bg-primary-dark"
            >
              <span className="material-symbols-outlined text-[19px]">add</span>
              Добавить сегмент
            </button>
          ),
        }}
      >
        <div className="flex flex-col gap-2">
          {shown.map((segment) => (
            <DirectoryRow
              key={segment.id}
              icon="category"
              label={segment.name}
              disabled={busy}
              title={<Highlight text={segment.name} query={search} />}
              meta={
                <>
                  <code className="rounded bg-gray-100 px-1.5 py-0.5">{segment.slug}</code>
                  <span>ID {segment.id}</span>
                </>
              }
              onEdit={() => openEdit(segment)}
              onDelete={() => void remove(segment)}
            />
          ))}
        </div>
      </DirectoryScreen>

      <DirectoryFormSheet
        open={sheetOpen}
        onClose={() => setSheetOpen(false)}
        title={sheet?.mode === "edit" ? "Изменить сегмент" : "Добавить сегмент"}
        error={formError}
        saving={saving}
        onSubmit={() => void submit()}
        onDelete={
          sheet?.mode === "edit" ? () => void remove(sheet.segment) : undefined
        }
      >
        <DirectoryField
          label="Название"
          required
          hint="Slug соберётся из названия сам."
          counter={{ length: name.length, max: SEGMENT_NAME_MAX }}
        >
          <input
            type="text"
            value={name}
            autoComplete="off"
            onChange={(event) => {
              setName(event.target.value);
              setFormError("");
            }}
            placeholder="Например: Премиум"
            className={FIELD_CLASS}
          />
        </DirectoryField>
      </DirectoryFormSheet>

      <ReorderSheet
        open={orderOpen}
        onClose={() => setOrderOpen(false)}
        title="Порядок сегментов"
        subtitle="В этом порядке их видит специалист"
        items={segments.map((segment) => ({
          id: segment.id,
          name: segment.name,
          icon: "category",
        }))}
        onSave={saveOrder}
      />
    </AdminPage>
  );
}
