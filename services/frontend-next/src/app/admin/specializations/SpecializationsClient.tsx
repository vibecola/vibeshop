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
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import {
  buildSpecializationPayload,
  createSpecialization,
  deleteSpecialization,
  draftFromSpecialization,
  EMPTY_SPECIALIZATION_DRAFT,
  fetchSpecializations,
  roleMeta,
  ROLES,
  SPECIALIZATION_DESCRIPTION_MAX,
  SPECIALIZATION_NAME_MAX,
  updateSpecialization,
  type SpecialistRole,
  type Specialization,
  type SpecializationDraft,
} from "@/lib/admin-specializations";
import { plural } from "@/lib/format";

/**
 * Специализации — список, фильтр по роли, правка.
 *
 * Роль здесь не украшение: специализация мастера не попадёт в анкету эксперта и
 * наоборот, поэтому она стоит и в фильтре, и в форме, и в строке списка.
 * Значений ровно два, третьего в `SpecialistRole` нет.
 *
 * Описание видно прямо в строке, а не только в форме. В оригинале его нигде не
 * показывали: поле заполняли вслепую и прочитать написанное можно было, лишь
 * открыв правку каждой записи по очереди.
 */

type Sheet = { mode: "create" } | { mode: "edit"; item: Specialization };
type RoleFilter = SpecialistRole | "all";

export function SpecializationsClient() {
  const toast = useToast();
  const confirm = useConfirm();

  const [items, setItems] = useState<Specialization[]>([]);
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const [loadError, setLoadError] = useState("");
  const [search, setSearch] = useState("");
  const [role, setRole] = useState<RoleFilter>("all");

  const [sheet, setSheet] = useState<Sheet | null>(null);
  const [sheetOpen, setSheetOpen] = useState(false);
  const [draft, setDraft] = useState<SpecializationDraft>(EMPTY_SPECIALIZATION_DRAFT);
  const [formError, setFormError] = useState("");
  const [saving, setSaving] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setItems(await fetchSpecializations());
      setState("ready");
    } catch (error) {
      setLoadError(
        error instanceof Error ? error.message : "Не удалось загрузить специализации.",
      );
      setState("error");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const shown = useMemo(() => {
    const query = search.trim().toLowerCase();
    return items.filter((item) => {
      if (role !== "all" && item.role !== role) return false;
      if (!query) return true;
      return (
        item.name.toLowerCase().includes(query) ||
        (item.description ?? "").toLowerCase().includes(query)
      );
    });
  }, [items, role, search]);

  const openCreate = () => {
    setSheet({ mode: "create" });
    setDraft(EMPTY_SPECIALIZATION_DRAFT);
    setFormError("");
    setSheetOpen(true);
  };

  const openEdit = (item: Specialization) => {
    setSheet({ mode: "edit", item });
    setDraft(draftFromSpecialization(item));
    setFormError("");
    setSheetOpen(true);
  };

  const submit = async () => {
    if (!sheet) return;
    const built = buildSpecializationPayload(
      draft,
      sheet.mode === "create" ? "create" : "update",
    );
    if ("error" in built) {
      setFormError(built.error);
      return;
    }
    setSaving(true);
    setFormError("");
    try {
      if (sheet.mode === "create") {
        const created = await createSpecialization(built.payload);
        setItems((prev) => [...prev, created]);
        toast("Специализация создана");
      } else {
        const saved = await updateSpecialization(sheet.item.id, built.payload);
        setItems((prev) => prev.map((item) => (item.id === saved.id ? saved : item)));
        toast("Специализация сохранена");
      }
      setSheetOpen(false);
    } catch (error) {
      setFormError(
        error instanceof Error ? error.message : "Не удалось сохранить специализацию.",
      );
    } finally {
      setSaving(false);
    }
  };

  const remove = async (item: Specialization) => {
    const ok = await confirm({
      title: "Удалить специализацию?",
      message: `«${item.name}» исчезнет из анкет специалистов, которые её выбрали. Вернуть её нельзя.`,
      confirmLabel: "Удалить",
      danger: true,
    });
    if (!ok) return;
    setBusy(true);
    try {
      await deleteSpecialization(item.id);
      setItems((prev) => prev.filter((row) => row.id !== item.id));
      setSheetOpen(false);
      toast("Специализация удалена");
    } catch (error) {
      toast(
        error instanceof Error ? error.message : "Не удалось удалить специализацию.",
        "error",
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <AdminPage
      title="Специализации"
      description="Направления работы, которые специалист указывает в анкете."
      actions={
        <button
          type="button"
          onClick={openCreate}
          disabled={state !== "ready"}
          className="inline-flex h-11 shrink-0 items-center justify-center gap-2 rounded-lg bg-primary px-4 text-sm font-bold text-white shadow-sm transition-colors hover:bg-primary-dark disabled:cursor-not-allowed disabled:opacity-40"
        >
          <span className="material-symbols-outlined text-[19px]">add</span>
          Добавить специализацию
        </button>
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
        searchPlaceholder="Название или описание"
        count={
          items.length
            ? plural(shown.length, "специализация", "специализации", "специализаций")
            : ""
        }
        filters={
          <>
            <RoleChip
              active={role === "all"}
              onClick={() => setRole("all")}
              label={`Все (${items.length})`}
            />
            {ROLES.map((meta) => (
              <RoleChip
                key={meta.value}
                active={role === meta.value}
                onClick={() => setRole(meta.value)}
                icon={meta.icon}
                label={`${meta.label} (${items.filter((item) => item.role === meta.value).length})`}
              />
            ))}
          </>
        }
        total={items.length}
        shown={shown.length}
        onResetSearch={() => {
          setSearch("");
          setRole("all");
        }}
        empty={{
          icon: "workspace_premium",
          title: "Специализаций пока нет",
          text: "Добавьте первую, чтобы специалисты могли выбрать направление работы.",
          action: (
            <button
              type="button"
              onClick={openCreate}
              className="inline-flex h-10 items-center gap-2 rounded-lg bg-primary px-4 text-sm font-bold text-white transition-colors hover:bg-primary-dark"
            >
              <span className="material-symbols-outlined text-[19px]">add</span>
              Добавить специализацию
            </button>
          ),
        }}
      >
        <div className="flex flex-col gap-2">
          {shown.map((item) => {
            const meta = roleMeta(item.role);
            return (
              <DirectoryRow
                key={item.id}
                icon={meta.icon}
                tone={meta.tone}
                label={item.name}
                disabled={busy}
                title={<Highlight text={item.name} query={search} />}
                meta={
                  <>
                    <span
                      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-semibold ${
                        meta.tone === "amber"
                          ? "bg-amber-50 text-amber-700"
                          : "bg-violet-50 text-violet-700"
                      }`}
                    >
                      {meta.label}
                    </span>
                    <span>ID {item.id}</span>
                    {item.description ? (
                      <span className="line-clamp-2 basis-full text-neutral-text-secondary">
                        {item.description}
                      </span>
                    ) : null}
                  </>
                }
                onEdit={() => openEdit(item)}
                onDelete={() => void remove(item)}
              />
            );
          })}
        </div>
      </DirectoryScreen>

      <DirectoryFormSheet
        open={sheetOpen}
        onClose={() => setSheetOpen(false)}
        title={sheet?.mode === "edit" ? "Изменить специализацию" : "Добавить специализацию"}
        error={formError}
        saving={saving}
        onSubmit={() => void submit()}
        onDelete={sheet?.mode === "edit" ? () => void remove(sheet.item) : undefined}
      >
        <DirectoryField
          label="Название"
          required
          counter={{ length: draft.name.length, max: SPECIALIZATION_NAME_MAX }}
        >
          <input
            type="text"
            value={draft.name}
            autoComplete="off"
            onChange={(event) => {
              setDraft((prev) => ({ ...prev, name: event.target.value }));
              setFormError("");
            }}
            placeholder="Например: Ландшафтный дизайн"
            className={FIELD_CLASS}
          />
        </DirectoryField>

        <fieldset>
          <legend className="text-sm font-medium text-neutral-text">
            Чья специализация <span className="text-red-500">*</span>
          </legend>
          <div className="mt-1.5 grid grid-cols-2 gap-2">
            {ROLES.map((meta) => {
              const active = draft.role === meta.value;
              return (
                <label
                  key={meta.value}
                  className={`flex cursor-pointer flex-col gap-0.5 rounded-lg border p-3 transition-colors ${
                    active
                      ? meta.tone === "amber"
                        ? "border-amber-300 bg-amber-50"
                        : "border-violet-300 bg-violet-50"
                      : "border-neutral-border bg-white hover:bg-gray-50"
                  }`}
                >
                  <input
                    type="radio"
                    name="specialization-role"
                    className="sr-only"
                    checked={active}
                    onChange={() => {
                      setDraft((prev) => ({ ...prev, role: meta.value }));
                      setFormError("");
                    }}
                  />
                  <span className="flex items-center gap-1.5 text-sm font-bold text-neutral-text">
                    <span className="material-symbols-outlined text-[19px]">{meta.icon}</span>
                    {meta.label}
                  </span>
                  <span className="text-xs text-neutral-text-secondary">{meta.hint}</span>
                </label>
              );
            })}
          </div>
        </fieldset>

        <DirectoryField
          label="Описание"
          hint="Короткое пояснение. Видно в анкете специалиста."
          counter={{ length: draft.description.length, max: SPECIALIZATION_DESCRIPTION_MAX }}
        >
          <textarea
            value={draft.description}
            rows={4}
            onChange={(event) => {
              setDraft((prev) => ({ ...prev, description: event.target.value }));
              setFormError("");
            }}
            placeholder="Что входит в эту специализацию"
            className="block w-full rounded-lg bg-[#f0f2f4] px-4 py-2.5 text-sm text-neutral-text placeholder-neutral-text-secondary transition-colors focus:bg-white focus:outline-none focus:ring-2 focus:ring-primary"
          />
        </DirectoryField>
      </DirectoryFormSheet>
    </AdminPage>
  );
}

function RoleChip({
  active,
  onClick,
  label,
  icon,
}: {
  active: boolean;
  onClick: () => void;
  label: string;
  icon?: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      // На телефоне три фильтра делят строку поровну: иначе третий уезжал на
      // вторую строку один.
      className={`inline-flex h-9 flex-1 items-center justify-center gap-1.5 whitespace-nowrap rounded-lg px-2 text-sm transition-colors sm:h-8 sm:flex-none sm:px-3 ${
        active
          ? "bg-primary/10 font-bold text-primary"
          : "font-medium text-neutral-text-secondary hover:bg-gray-50 hover:text-neutral-text"
      }`}
    >
      {icon ? (
        <span className="material-symbols-outlined hidden text-[17px] sm:inline">{icon}</span>
      ) : null}
      {label}
    </button>
  );
}
