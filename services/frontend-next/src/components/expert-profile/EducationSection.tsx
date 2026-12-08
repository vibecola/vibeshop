"use client";

import { useState } from "react";

import {
  AddButton,
  FIELD,
  ListRow,
  RowMeta,
  Section,
  SectionBody,
  SectionHead,
} from "@/components/cabinet/sections";
import { usePhone } from "@/components/cabinet/usePhone";
import { Icon } from "@/components/icons";
import { FormSelect, type FormSelectOption } from "@/components/ui/FormSelect";
import { DEGREES, type EducationRow } from "@/lib/expert-profile";

import { EducationSheet } from "./EducationSheet";

/**
 * Образование. Уезжает на сервер целиком по кнопке «Сохранить»: ручка
 * `PUT /specialists/me/education` заменяет список, а не правит по одной записи.
 *
 * Дерево на телефоне и на широком экране разное, и это не стили. У записи три
 * поля, развёрнутые в столбик они занимают около двухсот пикселей, и пять мест
 * учёбы превращают секцию в отдельный экран прокрутки, по которому нельзя
 * пробежать глазами. Ниже 768px запись — строка-карточка, правка уезжает в
 * шторку; выше ширины хватает на всё сразу, и прятать поля за нажатием значило
 * бы добавить по два нажатия на каждую строку. Медиазапросом это не сделать:
 * CSS умеет прятать, но не переносить, а две копии полей — это два поля ввода
 * на одно значение. Ровно так же разведены телефоны в профиле компании.
 */

type Props = {
  rows: EducationRow[];
  onChange: (rows: EducationRow[]) => void;
  /** Генератор ключей строк: живёт во владельце формы, чтобы не сбрасываться. */
  nextUid: () => string;
};

/** Первым стоит «не указан»: выбранный уровень должно быть можно снять. */
const DEGREE_OPTIONS: FormSelectOption[] = [
  { value: "", title: "Не указан", empty: true },
  ...DEGREES.map((degree) => ({ value: degree.value, title: degree.label })),
];

function degreeLabel(value: string): string {
  return DEGREES.find((degree) => degree.value === value)?.label ?? "";
}

export function EducationSection({ rows, onChange, nextUid }: Props) {
  const narrow = usePhone();
  const [openUid, setOpenUid] = useState<string | null>(null);
  const [sheetOpen, setSheetOpen] = useState(false);

  function update(uid: string, patch: Partial<EducationRow>) {
    onChange(rows.map((row) => (row.uid === uid ? { ...row, ...patch } : row)));
  }

  function remove(uid: string) {
    onChange(rows.filter((row) => row.uid !== uid));
  }

  function add() {
    const uid = nextUid();
    onChange([...rows, { uid, institution: "", degree: "", year: "" }]);
    // На телефоне новая запись сразу открывает шторку: пустая строка-карточка
    // без полей не сообщает, что с ней делать дальше.
    if (narrow) {
      setOpenUid(uid);
      setSheetOpen(true);
    }
  }

  /** Уровень и год одной строкой под названием заведения. */
  function meta(row: EducationRow): string {
    return [degreeLabel(row.degree), row.year.trim() && `${row.year.trim()} год`]
      .filter(Boolean)
      .join(", ");
  }

  const openRow = rows.find((row) => row.uid === openUid) ?? null;

  return (
    <Section>
      <SectionHead
        icon="school"
        title="Образование"
        sub="Где учились: клиенты видят это на вашей странице."
      />
      <SectionBody className="flex flex-col gap-2.5">
        {narrow
          ? rows.map((row) => (
              <ListRow
                key={row.uid}
                icon="school"
                onClick={() => {
                  setOpenUid(row.uid);
                  setSheetOpen(true);
                }}
                label={`Изменить место учёбы ${row.institution || "без названия"}`}
              >
                <span
                  className={`block text-[15px] font-bold leading-tight ${
                    row.institution ? "text-neutral-text" : "text-gray-400"
                  }`}
                >
                  {row.institution || "Заведение не указано"}
                </span>
                {meta(row) ? <RowMeta icon="workspace_premium" text={meta(row)} /> : null}
              </ListRow>
            ))
          : rows.map((row) => (
              <div
                key={row.uid}
                className="grid grid-cols-[1fr_1fr_7rem_auto] items-start gap-2"
              >
                <input
                  type="text"
                  maxLength={255}
                  value={row.institution}
                  placeholder="Учебное заведение"
                  aria-label="Учебное заведение"
                  onChange={(event) => update(row.uid, { institution: event.target.value })}
                  className={FIELD}
                />
                <FormSelect
                  tone="filled"
                  value={row.degree}
                  ariaLabel="Уровень образования"
                  placeholder="Уровень"
                  options={DEGREE_OPTIONS}
                  onChange={(degree) => update(row.uid, { degree })}
                />
                <input
                  type="number"
                  min={1900}
                  max={2100}
                  value={row.year}
                  placeholder="Год"
                  aria-label="Год окончания"
                  onChange={(event) => update(row.uid, { year: event.target.value })}
                  className={`${FIELD} tabular-nums`}
                />
                <button
                  type="button"
                  title="Удалить"
                  aria-label="Удалить место учёбы"
                  onClick={() => remove(row.uid)}
                  className="flex size-10 shrink-0 items-center justify-center rounded-lg text-gray-400 transition-colors md:hover:bg-red-50 md:hover:text-red-500"
                >
                  <Icon name="delete" className="text-xl" />
                </button>
              </div>
            ))}

        {rows.length === 0 ? (
          <p className="text-sm leading-snug text-neutral-text-secondary">
            Пока пусто. Место учёбы говорит о вас больше, чем годы опыта цифрой.
          </p>
        ) : null}

        <AddButton onClick={add}>Добавить место учёбы</AddButton>
      </SectionBody>

      {narrow ? (
        <EducationSheet
          open={sheetOpen}
          onClose={() => setSheetOpen(false)}
          row={openRow}
          onChange={(patch) => {
            if (openUid) update(openUid, patch);
          }}
          onDelete={() => {
            if (openUid) remove(openUid);
          }}
        />
      ) : null}
    </Section>
  );
}
