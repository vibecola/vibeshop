"use client";

import { useEffect, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { DateField } from "@/components/ui/DateField";
import { FormSelect } from "@/components/ui/FormSelect";
import { useToast } from "@/components/ui/Toast";
import { loadCities, type City } from "@/lib/cities";
import { updateProject, type ProjectResponse } from "@/lib/procurement";
import {
  budgetToKopecks,
  deadlineLabel,
  formatBudgetInput,
  kopecksToBudget,
  MAX_PROJECT_FILES,
} from "@/lib/procurement-logic";

import { MaterialsBlock, type FilesDraft } from "./MaterialsBlock";
import type { RunAction } from "./RequestSheets";
import { BTN_LINE, BTN_PRIMARY, INPUT, LABEL } from "./ui";

/**
 * «Параметры проекта» (Params.dc.html): название, город, бюджет, срок, телефон, материалы
 * и заметка одной формой. Правки копятся до «Сохранить»: город решает, каким компаниям уйдут
 * новые заявки, и менять его на каждом нажатии в списке нельзя.
 *
 * Шторка общая (`BottomSheet`): снизу на телефоне, диалог на компьютере.
 */

type Form = {
  title: string;
  cityId: string;
  budget: string;
  deadline: string;
  phone: string;
  note: string;
};

function formOf(project: ProjectResponse): Form {
  return {
    title: project.title,
    cityId: project.city_id === null ? "" : String(project.city_id),
    budget: kopecksToBudget(project.budget_kopecks),
    deadline: project.deadline ?? "",
    phone: project.contact.phone ?? "",
    note: project.client_note ?? "",
  };
}

export function ProjectParamsSheet({
  open,
  project,
  editable,
  files,
  run,
  onClose,
}: {
  open: boolean;
  project: ProjectResponse;
  editable: boolean;
  files: FilesDraft;
  run: RunAction;
  onClose: () => void;
}) {
  const toast = useToast();
  const [form, setForm] = useState<Form>(() => formOf(project));
  const [cities, setCities] = useState<City[]>([]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ownPhone = project.contact_mode === "designer";

  // Каждое открытие начинает с того, что на сервере: брошенные правки не возвращаются.
  useEffect(() => {
    if (!open) return;
    setForm(formOf(project));
    setError(null);
    // Перечитанный по сигналу проект не должен затирать набранное, пока шторка открыта.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => {
    if (open && editable && cities.length === 0) void loadCities().then(setCities);
  }, [open, editable, cities.length]);

  const set = <K extends keyof Form>(key: K, value: Form[K]) =>
    setForm((prev) => ({ ...prev, [key]: value }));

  function patchBody(): Record<string, unknown> {
    const body: Record<string, unknown> = {};
    const title = form.title.trim();
    if (title && title !== project.title) body.title = title;
    if (form.cityId && form.cityId !== String(project.city_id ?? "")) body.city_id = Number(form.cityId);
    const budget = budgetToKopecks(form.budget);
    if (budget !== project.budget_kopecks) body.budget_kopecks = budget;
    if ((form.deadline || null) !== project.deadline) body.deadline = form.deadline || null;
    const phone = form.phone.trim();
    if (ownPhone && phone && phone !== (project.contact.phone ?? "")) body.designer_phone = phone;
    const note = form.note.trim() || null;
    if (note !== project.client_note) body.client_note = note;
    return body;
  }

  async function save() {
    if (!form.title.trim()) {
      setError("Название не может быть пустым");
      return;
    }
    if (ownPhone && !form.phone.trim()) {
      setError("Укажите телефон: его увидят компании, чьи предложения вы выберете");
      return;
    }
    setError(null);
    setSaving(true);
    try {
      const body = patchBody();
      if (Object.keys(body).length > 0 && !(await run(() => updateProject(project.id, body)))) return;
      if (files.dirty && !(await files.save())) return;
      toast("Сохранено", "success");
      onClose();
    } finally {
      setSaving(false);
    }
  }

  function cancel() {
    if (files.dirty) files.reset();
    onClose();
  }

  const cityOptions = [
    ...(form.cityId === "" ? [{ value: "", title: "Выберите город", empty: true }] : []),
    ...cities.map((city) => ({ value: String(city.id), title: city.name })),
    ...(cities.length === 0 && project.city_id !== null
      ? [{ value: String(project.city_id), title: project.city_name ?? "" }]
      : []),
  ];
  const busy = saving || files.saving;

  return (
    <BottomSheet
      open={open}
      onClose={cancel}
      title="Параметры проекта"
      dismissible={!busy}
      footer={
        editable ? (
          <div className="flex gap-2">
            <button type="button" onClick={() => void save()} disabled={busy} className={`${BTN_PRIMARY} flex-1`}>
              {busy ? "Сохраняем…" : "Сохранить"}
            </button>
            <button type="button" onClick={cancel} disabled={busy} className={BTN_LINE}>
              Отмена
            </button>
          </div>
        ) : undefined
      }
    >
      <div className="flex flex-col gap-[18px]">
        <div>
          <label htmlFor="pp-title" className={LABEL}>
            Название
          </label>
          <input
            id="pp-title"
            maxLength={120}
            value={form.title}
            disabled={!editable}
            onChange={(event) => set("title", event.target.value)}
            className={INPUT}
          />
        </div>

        <div>
          <span className={LABEL}>Город</span>
          {editable ? (
          <FormSelect
            tone="filled"
            className="min-h-11 max-md:text-base"
            ariaLabel="Город"
            searchable
            searchPlaceholder="Найти город"
            value={form.cityId}
            options={cityOptions}
            onChange={(cityId) => set("cityId", cityId)}
          />
          ) : (
            <p className="text-sm text-[#141821]">{project.city_name ?? "Не указан"}</p>
          )}
          <p className="mt-1.5 text-xs text-[#5E6577]">
            Новые заявки получат компании, которые работают в этом городе
          </p>
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div>
            <label htmlFor="pp-budget" className={LABEL}>
              Бюджет, ₽
            </label>
            <input
              id="pp-budget"
              inputMode="numeric"
              value={form.budget}
              disabled={!editable}
              onChange={(event) => set("budget", formatBudgetInput(event.target.value))}
              className={INPUT}
            />
          </div>
          <div>
            <label htmlFor={editable ? "pp-deadline" : undefined} className={LABEL}>
              Срок
            </label>
            {editable ? (
            <DateField
              id="pp-deadline"
              tone="filled"
              className="min-h-11 max-md:text-base"
              clearable
              value={form.deadline}
              onChange={(deadline) => set("deadline", deadline)}
            />
            ) : (
              <p className="text-sm text-[#141821]">
                {project.deadline ? deadlineLabel(project.deadline, new Date().getFullYear()) : "Не указан"}
              </p>
            )}
          </div>
        </div>

        {ownPhone ? (
          <div>
            <label htmlFor="pp-phone" className={LABEL}>
              Телефон
            </label>
            <input
              id="pp-phone"
              type="tel"
              autoComplete="tel"
              maxLength={30}
              value={form.phone}
              disabled={!editable}
              onChange={(event) => set("phone", event.target.value)}
              className={INPUT}
            />
            <p className="mt-1.5 text-xs text-[#5E6577]">
              Номер видят только компании, чьи предложения вы выбрали
            </p>
          </div>
        ) : project.contact.name || project.contact.phone ? (
          <div>
            <span className={LABEL}>Контакт клиента</span>
            <p className="text-sm text-[#141821]">
              {[project.contact.name, project.contact.phone].filter(Boolean).join(", ")}
            </p>
          </div>
        ) : null}

        {editable || files.uploads.entries.length > 0 ? (
          <div>
            <span className={LABEL}>
              Материалы
              {files.uploads.entries.length > 0 ? (
                <span className="font-medium text-[#7A8193]"> · {files.uploads.entries.length}</span>
              ) : null}
            </span>
            <p className="-mt-0.5 mb-2 text-xs text-[#5E6577]">
              Планировки, визуализации, референсы: компании увидят их во всех заявках проекта
            </p>
            <MaterialsBlock
              emptyTitle="Добавить фото или PDF"
              emptyHint={`До ${MAX_PROJECT_FILES} файлов`}
              draft={files}
              editable={editable}
            />
          </div>
        ) : null}

        {editable || project.client_note ? (
          <div>
            <label htmlFor="pp-note" className={LABEL}>
              Заметка для себя
            </label>
            <textarea
              id="pp-note"
              rows={2}
              maxLength={500}
              value={form.note}
              disabled={!editable}
              placeholder="Компании её не видят"
              onChange={(event) => set("note", event.target.value)}
              className={`${INPUT} resize-none leading-normal`}
            />
          </div>
        ) : null}

        {error ? (
          <p role="alert" className="text-[13px] text-[#B42318]">
            {error}
          </p>
        ) : null}
      </div>
    </BottomSheet>
  );
}
