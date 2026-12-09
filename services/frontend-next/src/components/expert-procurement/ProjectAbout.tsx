"use client";

import { useEffect, useState } from "react";

import { usePhone } from "@/components/cabinet/usePhone";
import { Icon, type IconName } from "@/components/icons";
import { DateField } from "@/components/ui/DateField";
import { FormSelect } from "@/components/ui/FormSelect";
import { useToast } from "@/components/ui/Toast";
import { loadCities, type City } from "@/lib/cities";
import {
  updateProject,
  type ProjectResponse,
} from "@/lib/procurement";
import { budgetToKopecks, kopecksToBudget, deadlineLabel, MAX_PROJECT_FILES } from "@/lib/procurement-logic";

import { MaterialsBlock, type FilesDraft } from "./MaterialsBlock";
import type { RunAction } from "./RequestsBlock";
import { INPUT } from "./ui";

export function ProjectAbout({
  project,
  editable,
  run,
  files,
}: {
  project: ProjectResponse;
  editable: boolean;
  run: RunAction;
  files: FilesDraft;
}) {
  const toast = useToast();
  const phoneViewport = usePhone();
  const [cities, setCities] = useState<City[]>([]);
  const [phone, setPhone] = useState(project.contact.phone ?? "");
  const [budget, setBudget] = useState(kopecksToBudget(project.budget_kopecks));
  useEffect(() => setBudget(kopecksToBudget(project.budget_kopecks)), [project.budget_kopecks]);
  const [note, setNote] = useState(project.client_note ?? "");

  useEffect(() => {
    if (editable) void loadCities().then(setCities);
  }, [editable]);

  // Сигнал перечитывает проект: поле, которое сейчас не правят, догоняет сервер.
  useEffect(
    () => setPhone(project.contact.phone ?? ""),
    [project.contact.phone],
  );
  useEffect(() => setNote(project.client_note ?? ""), [project.client_note]);

  const patch = (body: Record<string, unknown>) =>
    run(() => updateProject(project.id, body)).then((ok) => {
      if (ok) toast("Сохранено", "success");
      return ok;
    });

  const ownPhone = project.contact_mode === "designer";
  const cityOptions = [
    ...(project.city_id === null
      ? [{ value: "", title: "Выберите город", empty: true }]
      : []),
    ...cities.map((city) => ({ value: String(city.id), title: city.name })),
  ];

  return (
    <div className="grid min-w-0 gap-3">
      <details key={`details-${phoneViewport}`} open={!phoneViewport} className={PANEL}>
        <summary className={SUMMARY}>Детали проекта</summary>
        <div className="grid gap-4 px-4 pb-4">
        <Fact icon="location_on" label="Город">
          {editable ? (
            <FormSelect
              tone="filled"
              className="min-h-11 max-md:text-base"
              ariaLabel="Город"
              searchable
              searchPlaceholder="Найти город"
              value={project.city_id === null ? "" : String(project.city_id)}
              options={
                cities.length > 0
                  ? cityOptions
                  : [
                      ...cityOptions,
                      ...(project.city_id !== null
                        ? [
                            {
                              value: String(project.city_id),
                              title: project.city_name ?? "",
                            },
                          ]
                        : []),
                    ]
              }
              onChange={(cityId) => {
                if (cityId) void patch({ city_id: Number(cityId) });
              }}
            />
          ) : (
            <Value text={project.city_name} />
          )}
        </Fact>

        <Fact icon="payments" label="Бюджет проекта, ₽" htmlFor="pa-budget">
          {editable ? <input id="pa-budget" inputMode="numeric" className={INPUT} value={budget} onChange={(event) => setBudget(event.target.value.replace(/[^0-9 ]/g, ""))}
            onBlur={() => {
              const value = budgetToKopecks(budget);
              if (value !== project.budget_kopecks) void patch({ budget_kopecks: value }).then((ok) => { if (!ok) setBudget(kopecksToBudget(project.budget_kopecks)); });
            }} /> : <Value text={budget || null} />}
        </Fact>
        <Fact icon="event" label="Срок проекта" htmlFor="pa-deadline">
          {editable ? (
            <DateField
              id="pa-deadline"
              tone="filled"
              className="min-h-11 max-md:text-base"
              clearable
              value={project.deadline ?? ""}
              onChange={(deadline) => {
                if ((deadline || null) !== project.deadline)
                  void patch({ deadline: deadline || null });
              }}
            />
          ) : (
            <Value
              text={
                project.deadline
                  ? deadlineLabel(project.deadline, new Date().getFullYear())
                  : null
              }
            />
          )}
        </Fact>

        {ownPhone ? (
          <Fact icon="call" label="Ваш телефон" htmlFor="pa-phone">
            {editable ? (
              <input
                id="pa-phone"
                type="tel"
                autoComplete="tel"
                maxLength={30}
                value={phone}
                onChange={(event) => setPhone(event.target.value)}
                onBlur={() => {
                  const next = phone.trim();
                  if (!next || next === (project.contact.phone ?? "")) {
                    setPhone(project.contact.phone ?? "");
                    return;
                  }
                  void patch({ designer_phone: next }).then((ok) => {
                    if (!ok) setPhone(project.contact.phone ?? "");
                  });
                }}
                onKeyDown={(event) => {
                  if (event.key === "Enter") event.currentTarget.blur();
                }}
                className={INPUT}
              />
            ) : (
              <Value text={project.contact.phone} />
            )}
          </Fact>
        ) : null}
      </div>

      {ownPhone ? (
        <p className="-mt-1 px-4 pb-3 text-xs text-neutral-text-secondary md:px-5">
          Номер видят компании, чьи предложения вы выбрали.
        </p>
      ) : null}

      </details>

      {(editable || files.uploads.entries.length > 0) && <details key={`materials-${phoneViewport}`} open={!phoneViewport} className={PANEL}>
        <summary className={SUMMARY}>Материалы{files.uploads.entries.length > 0 ? ` · ${files.uploads.entries.length}` : ""}</summary>
        <div className="min-w-0 px-4 pb-4">
        <MaterialsBlock
          emptyTitle="Добавить фото или PDF"
          emptyHint={`Планировка, референсы, фото места. До ${MAX_PROJECT_FILES} файлов`}
          draft={files}
          editable={editable}
        />
        </div>
      </details>}

      {editable || project.client_note ? (
        <details key={`note-${phoneViewport}`} open={!phoneViewport && Boolean(project.client_note)} className={PANEL}>
          <summary className={SUMMARY}>Заметка для себя</summary>
          <div className="px-4 pb-4">
            <label
              htmlFor="pa-note"
              className="sr-only"
            >
              Заметка для себя
            </label>
            {editable ? (
              <textarea
                id="pa-note"
                rows={1}
                maxLength={500}
                value={note}
                placeholder="Компании её не видят"
                onChange={(event) => setNote(event.target.value)}
                onBlur={() => {
                  const next = note.trim() || null;
                  if (next !== project.client_note) {
                    void patch({ client_note: next }).then((ok) => { if (!ok) setNote(project.client_note ?? ""); });
                  }
                }}
                className={`${INPUT} resize-none leading-normal`}
              />
            ) : (
              <p className="whitespace-pre-line break-words text-sm text-neutral-text">
                {project.client_note}
              </p>
            )}
          </div>
        </details>
      ) : null}
    </div>
  );
}

const PANEL = "group min-w-0 rounded-2xl border border-[#dae2eb] bg-white";
const SUMMARY = "flex min-h-11 cursor-pointer list-none items-center px-4 py-3 text-sm font-bold text-neutral-text after:ml-auto after:text-neutral-text-secondary after:content-[\x27+\x27] group-open:after:content-[\x27−\x27]";

function Fact({
  icon,
  label,
  htmlFor,
  children,
}: {
  icon: IconName;
  label: string;
  htmlFor?: string;
  children: React.ReactNode;
}) {
  const caption = (
    <>
      <Icon name={icon} className="text-base text-neutral-text-secondary" />
      {label}
    </>
  );
  return (
    <div className="min-w-0">
      {htmlFor ? (
        <label
          htmlFor={htmlFor}
          className="mb-1.5 flex items-center gap-1.5 text-[13px] font-bold text-neutral-text"
        >
          {caption}
        </label>
      ) : (
        <span className="mb-1.5 flex items-center gap-1.5 text-[13px] font-bold text-neutral-text">
          {caption}
        </span>
      )}
      {children}
    </div>
  );
}

function Value({ text }: { text: string | null }) {
  return text ? (
    <p className="break-words text-sm font-bold text-neutral-text">{text}</p>
  ) : (
    <p className="text-sm text-neutral-text-secondary">Не указан</p>
  );
}
