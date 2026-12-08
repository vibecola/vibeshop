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
  ALIAS_MAX,
  MAX_ALIASES,
  WORK_NAME_MAX,
  aliasLines,
  buildWorkPayload,
  createAdminWork,
  deleteAdminWork,
  draftFromWork,
  emptyDraft,
  fetchAdminWorks,
  mergeAdminWork,
  onlyDigits,
  typicalText,
  updateAdminWork,
  workMatches,
  type AdminWork,
  type AdminWorksData,
  type WorkDraft,
} from "@/lib/admin-master-works";
import { plural } from "@/lib/format";

/**
 * Словарь работ мастеров: работы словаря и очередь формулировок.
 *
 * Вкладок две, а таблица одна. «Словарь» — то, что мастер видит в подсказках и
 * по чему его находит клиент. «Очередь» — строки, которые мастера вписали
 * своими словами: каждая уже видна на профиле и находится поиском, но в
 * подсказки другим не попадает. С формулировкой делают одно из трёх: принимают
 * в словарь, сводят к работе, которая там уже есть, или удаляют.
 *
 * Свести — главное действие очереди. Название формулировки остаётся алиасом
 * работы, поэтому решение принимается один раз: следующий мастер, написавший
 * то же самое, попадёт в словарь сразу, а клиент найдёт работу и по этим
 * словам.
 */

type Sheet = { mode: "create" } | { mode: "edit"; work: AdminWork };
type Tab = "canon" | "queue";

export function MasterWorksClient() {
  const toast = useToast();
  const confirm = useConfirm();

  const [data, setData] = useState<AdminWorksData | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const [loadError, setLoadError] = useState("");
  const [search, setSearch] = useState("");
  const [tab, setTab] = useState<Tab>("canon");
  const [specialization, setSpecialization] = useState<number | "all">("all");

  const [sheet, setSheet] = useState<Sheet | null>(null);
  const [sheetOpen, setSheetOpen] = useState(false);
  const [draft, setDraft] = useState<WorkDraft>(emptyDraft(null, ""));
  const [mergeInto, setMergeInto] = useState("");
  const [formError, setFormError] = useState("");
  const [saving, setSaving] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setData(await fetchAdminWorks());
      setState("ready");
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : "Не удалось загрузить словарь работ.");
      setState("error");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const works = useMemo(() => data?.works ?? [], [data]);
  const specializationName = useCallback(
    (id: number) => data?.specializations.find((item) => item.id === id)?.name ?? "",
    [data],
  );

  const inScope = useMemo(
    () =>
      works.filter((work) => specialization === "all" || work.specialization_id === specialization),
    [works, specialization],
  );
  const queueCount = inScope.filter((work) => !work.is_canonical).length;
  const canonCount = inScope.length - queueCount;
  const tabItems = inScope.filter((work) => (tab === "canon" ? work.is_canonical : !work.is_canonical));
  const shown = tabItems.filter((work) => workMatches(work, search));

  const patchDraft = (changes: Partial<WorkDraft>) => {
    setDraft((prev) => ({ ...prev, ...changes }));
    setFormError("");
  };

  const openCreate = () => {
    setSheet({ mode: "create" });
    setDraft(
      emptyDraft(specialization === "all" ? null : specialization, data?.units[0]?.value ?? ""),
    );
    setMergeInto("");
    setFormError("");
    setSheetOpen(true);
  };

  const openEdit = (work: AdminWork) => {
    setSheet({ mode: "edit", work });
    setDraft(draftFromWork(work));
    setMergeInto("");
    setFormError("");
    setSheetOpen(true);
  };

  const editing = sheet?.mode === "edit" ? sheet.work : null;
  const raw = !!editing && !editing.is_canonical;
  // Сводить можно только внутри специализации: работы мастера показываются по
  // его специализациям, и строка, переехавшая в чужую, пропала бы с профиля.
  const mergeTargets = editing
    ? works.filter(
        (work) =>
          work.is_canonical &&
          work.id !== editing.id &&
          work.specialization_id === editing.specialization_id,
      )
    : [];

  const submit = async () => {
    if (!sheet) return;
    const built = buildWorkPayload(draft);
    if ("error" in built) {
      setFormError(built.error);
      return;
    }
    setSaving(true);
    setFormError("");
    try {
      if (sheet.mode === "create") {
        await createAdminWork(built.payload);
        toast("Работа добавлена в словарь");
      } else {
        const accept = !sheet.work.is_canonical;
        await updateAdminWork(sheet.work.id, {
          ...built.payload,
          ...(accept ? { is_canonical: true as const } : {}),
        });
        toast(accept ? "Формулировка принята в словарь" : "Работа сохранена");
      }
      setSheetOpen(false);
      // Перечитываем весь словарь: правка алиасов и принятие меняют счётчики
      // вкладок, а сведённая строка исчезает — проще спросить, чем угадывать.
      await load();
    } catch (error) {
      setFormError(error instanceof Error ? error.message : "Не удалось сохранить работу.");
    } finally {
      setSaving(false);
    }
  };

  const merge = async () => {
    if (!editing || !mergeInto) return;
    const target = works.find((work) => work.id === Number(mergeInto));
    if (!target) return;
    const ok = await confirm({
      title: "Свести формулировку?",
      message: `«${editing.name}» станет алиасом работы «${target.name}». ${
        editing.masters_count
          ? `В прайсах (${plural(editing.masters_count, "мастер", "мастера", "мастеров")}) строка заменится на работу словаря, цены сохранятся.`
          : "В прайсах её сейчас нет."
      }`,
      confirmLabel: "Свести",
    });
    if (!ok) return;
    setBusy(true);
    try {
      await mergeAdminWork(editing.id, target.id);
      setSheetOpen(false);
      toast(`Сведено к «${target.name}»`);
      await load();
    } catch (error) {
      setFormError(error instanceof Error ? error.message : "Не удалось свести работы.");
    } finally {
      setBusy(false);
    }
  };

  const remove = async (work: AdminWork) => {
    const ok = await confirm({
      title: work.is_canonical ? "Удалить работу из словаря?" : "Удалить формулировку?",
      message: work.masters_count
        ? `«${work.name}» исчезнет из прайсов: ${plural(work.masters_count, "мастер", "мастера", "мастеров")} потеряют эту строку вместе с ценой. Вернуть нельзя.`
        : `«${work.name}» сейчас ни у кого в прайсе нет. Вернуть её будет нельзя.`,
      confirmLabel: "Удалить",
      danger: true,
    });
    if (!ok) return;
    setBusy(true);
    try {
      await deleteAdminWork(work.id);
      setSheetOpen(false);
      toast(work.is_canonical ? "Работа удалена" : "Формулировка удалена");
      await load();
    } catch (error) {
      toast(error instanceof Error ? error.message : "Не удалось удалить работу.", "error");
    } finally {
      setBusy(false);
    }
  };

  const aliasCount = aliasLines(draft.aliases).length;

  return (
    <AdminPage
      title="Работы мастеров"
      description="Словарь работ для прайсов мастеров и формулировки, которые мастера вписали сами."
      actions={
        <button
          type="button"
          onClick={openCreate}
          disabled={state !== "ready"}
          className="inline-flex h-11 shrink-0 items-center justify-center gap-2 rounded-lg bg-primary px-4 text-sm font-bold text-white shadow-sm transition-colors hover:bg-primary-dark disabled:cursor-not-allowed disabled:opacity-40"
        >
          <span className="material-symbols-outlined text-[19px]">add</span>
          Добавить работу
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
        searchPlaceholder="Название или алиас"
        count={tabItems.length ? plural(shown.length, "строка", "строки", "строк") : ""}
        filters={
          <>
            <TabChip
              active={tab === "canon"}
              onClick={() => setTab("canon")}
              label={`Словарь (${canonCount})`}
            />
            <TabChip
              active={tab === "queue"}
              onClick={() => setTab("queue")}
              label={`Очередь (${queueCount})`}
              alert={queueCount > 0}
            />
            <select
              value={specialization}
              aria-label="Специализация"
              onChange={(event) =>
                setSpecialization(event.target.value === "all" ? "all" : Number(event.target.value))
              }
              className="h-9 min-w-0 flex-1 rounded-lg border border-neutral-border bg-white px-2 text-sm text-neutral-text sm:h-8 sm:flex-none"
            >
              <option value="all">Все специализации</option>
              {(data?.specializations ?? []).map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </select>
          </>
        }
        hint={
          tab === "queue" && queueCount > 0
            ? "Формулировки уже видны на профилях мастеров и находятся поиском. Сведите их к работам словаря или примите как новые."
            : undefined
        }
        total={tabItems.length}
        shown={shown.length}
        onResetSearch={() => setSearch("")}
        empty={
          tab === "queue"
            ? {
                // Лигатура шрифта: имя обязано быть в сабсете, поэтому берём
                // то, что уже рисуют соседние экраны.
                icon: "check_circle",
                title: "Очередь пуста",
                text: "Мастера пока не вписывали работ своими словами — или все уже разобраны.",
              }
            : {
                icon: "engineering",
                title: "Работ пока нет",
                text: "Добавьте первую: по работам словаря мастера собирают прайс, а клиенты их находят.",
              }
        }
      >
        <div className="flex flex-col gap-2">
          {shown.map((work) => {
            const typical = typicalText(work);
            return (
              <DirectoryRow
                key={work.id}
                icon={work.is_canonical ? "engineering" : "edit_note"}
                tone={work.is_canonical ? "primary" : "amber"}
                label={work.name}
                disabled={busy}
                title={<Highlight text={work.name} query={search} />}
                meta={
                  <>
                    <span className="rounded-full bg-gray-100 px-2 py-0.5 font-semibold text-neutral-text-secondary">
                      {work.unit_label}
                    </span>
                    {specialization === "all" ? (
                      <span>{specializationName(work.specialization_id)}</span>
                    ) : null}
                    <span>
                      {work.masters_count
                        ? `в прайсе у ${plural(work.masters_count, "мастера", "мастеров", "мастеров")}`
                        : "ни у кого в прайсе"}
                    </span>
                    {typical ? <span>{typical}</span> : null}
                    {work.suggested_by_name && !work.is_canonical ? (
                      <span>написал: {work.suggested_by_name}</span>
                    ) : null}
                    {work.aliases.length ? (
                      <span className="line-clamp-2 basis-full text-neutral-text-secondary">
                        {work.aliases.map((alias, index) => (
                          <span key={alias}>
                            {index ? ", " : ""}
                            <Highlight text={alias} query={search} />
                          </span>
                        ))}
                      </span>
                    ) : null}
                  </>
                }
                onEdit={() => openEdit(work)}
                onDelete={() => void remove(work)}
              />
            );
          })}
        </div>
      </DirectoryScreen>

      <DirectoryFormSheet
        open={sheetOpen}
        onClose={() => setSheetOpen(false)}
        title={!editing ? "Добавить работу" : raw ? "Формулировка мастера" : "Изменить работу"}
        error={formError}
        saving={saving}
        onSubmit={() => void submit()}
        submitLabel={raw ? "Принять в словарь" : undefined}
        onDelete={editing ? () => void remove(editing) : undefined}
      >
        {raw && editing ? (
          <div className="rounded-lg border border-amber-200 bg-amber-50 p-3">
            <p className="text-sm font-bold text-amber-900">Это уже есть в словаре?</p>
            <p className="mt-0.5 text-xs leading-snug text-amber-900">
              Сведите — формулировка станет алиасом работы, цены в прайсах сохранятся.
            </p>
            {mergeTargets.length ? (
              <div className="mt-2 flex flex-col gap-2 sm:flex-row">
                <select
                  value={mergeInto}
                  aria-label="Работа словаря"
                  onChange={(event) => setMergeInto(event.target.value)}
                  className="h-10 min-w-0 flex-1 rounded-lg border border-amber-300 bg-white px-2 text-sm text-neutral-text"
                >
                  <option value="">Выберите работу словаря</option>
                  {mergeTargets.map((work) => (
                    <option key={work.id} value={work.id}>
                      {work.name}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  disabled={!mergeInto || busy}
                  onClick={() => void merge()}
                  className="inline-flex h-10 shrink-0 items-center justify-center rounded-lg bg-amber-600 px-4 text-sm font-bold text-white transition-colors hover:bg-amber-700 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  Свести
                </button>
              </div>
            ) : (
              <p className="mt-2 text-xs text-amber-900">
                В этой специализации словарь пуст — сводить не к чему.
              </p>
            )}
          </div>
        ) : null}

        <DirectoryField
          label="Название"
          required
          hint="Как работу увидит клиент на профиле мастера."
          counter={{ length: draft.name.length, max: WORK_NAME_MAX }}
        >
          <input
            type="text"
            value={draft.name}
            autoComplete="off"
            onChange={(event) => patchDraft({ name: event.target.value })}
            placeholder="Например: Установка смесителя"
            className={FIELD_CLASS}
          />
        </DirectoryField>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <DirectoryField label="Специализация" required>
            <select
              value={draft.specializationId ?? ""}
              onChange={(event) =>
                patchDraft({ specializationId: event.target.value ? Number(event.target.value) : null })
              }
              className={FIELD_CLASS}
            >
              <option value="">Не выбрана</option>
              {(data?.specializations ?? []).map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </select>
          </DirectoryField>

          <DirectoryField label="За что цена" required>
            <select
              value={draft.unit}
              onChange={(event) => patchDraft({ unit: event.target.value })}
              className={FIELD_CLASS}
            >
              {(data?.units ?? []).map((unit) => (
                <option key={unit.value} value={unit.value}>
                  {unit.label}
                </option>
              ))}
            </select>
          </DirectoryField>
        </div>

        <DirectoryField
          label="Алиасы"
          hint={`Другие названия и слова клиента («течёт кран»), по одному в строке. По ним работу находят в поиске и узнают в прайсе. До ${MAX_ALIASES}, каждый до ${ALIAS_MAX} символов.`}
          counter={{ length: aliasCount, max: MAX_ALIASES }}
        >
          <textarea
            value={draft.aliases}
            rows={5}
            onChange={(event) => patchDraft({ aliases: event.target.value })}
            placeholder={"замена смесителя\nпоменять кран\nтечёт кран"}
            className="block w-full rounded-lg bg-[#f0f2f4] px-4 py-2.5 text-sm text-neutral-text placeholder-neutral-text-secondary transition-colors focus:bg-white focus:outline-none focus:ring-2 focus:ring-primary"
          />
        </DirectoryField>

        <div className="grid grid-cols-2 gap-4 sm:grid-cols-3">
          <DirectoryField label="Обычно от, ₽" hint="Подсказка мастеру в пустом поле цены.">
            <input
              type="text"
              inputMode="numeric"
              value={draft.typicalFrom}
              onChange={(event) => patchDraft({ typicalFrom: onlyDigits(event.target.value) })}
              className={`${FIELD_CLASS} tabular-nums`}
            />
          </DirectoryField>
          <DirectoryField label="Обычно до, ₽">
            <input
              type="text"
              inputMode="numeric"
              value={draft.typicalTo}
              onChange={(event) => patchDraft({ typicalTo: onlyDigits(event.target.value) })}
              className={`${FIELD_CLASS} tabular-nums`}
            />
          </DirectoryField>
          <DirectoryField label="Порядок" hint="Меньше — выше в подсказках.">
            <input
              type="text"
              inputMode="numeric"
              value={draft.sortOrder}
              onChange={(event) => patchDraft({ sortOrder: onlyDigits(event.target.value).slice(0, 5) })}
              className={`${FIELD_CLASS} tabular-nums`}
            />
          </DirectoryField>
        </div>
      </DirectoryFormSheet>
    </AdminPage>
  );
}

function TabChip({
  active,
  onClick,
  label,
  alert = false,
}: {
  active: boolean;
  onClick: () => void;
  label: string;
  /** В очереди есть неразобранное — вкладка янтарная, даже когда не выбрана. */
  alert?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      className={`inline-flex h-9 flex-1 items-center justify-center whitespace-nowrap rounded-lg px-3 text-sm transition-colors sm:h-8 sm:flex-none ${
        active
          ? alert
            ? "bg-amber-100 font-bold text-amber-800"
            : "bg-primary/10 font-bold text-primary"
          : alert
            ? "font-bold text-amber-700 hover:bg-amber-50"
            : "font-medium text-neutral-text-secondary hover:bg-gray-50 hover:text-neutral-text"
      }`}
    >
      {label}
    </button>
  );
}
