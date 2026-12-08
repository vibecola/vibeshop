"use client";

import Link from "next/link";
import { useState } from "react";

import { PageColumn } from "@/components/cabinet/PageColumn";
import { ProfileSkeleton, SaveBar } from "@/components/cabinet/SaveBar";
import {
  Counter,
  FIELD,
  Section,
  SectionBody,
  SectionHead,
} from "@/components/cabinet/sections";
import { usePhone } from "@/components/cabinet/usePhone";
import { useUnsavedGuard } from "@/components/cabinet/useUnsavedGuard";
import { Icon } from "@/components/icons";
import { WorkAdder } from "@/components/master-works/WorkAdder";
import { WorkSheet } from "@/components/master-works/WorkSheet";
import {
  useMasterWorks,
  type MasterWorksController,
} from "@/components/master-works/useMasterWorks";
import {
  PRICING_NOTE_MAX,
  onlyDigits,
  priceLabel,
  rowError,
  rub,
  typicalLabel,
  type GroupForm,
  type WorkRow,
} from "@/lib/master-works";

/**
 * Экран «Услуги и цены» в кабинете мастера.
 *
 * Строка прайса живёт в двух видах, и разводит их `usePhone`, а не
 * медиазапрос: на широком экране поля цены стоят прямо в строке таблицы, на
 * телефоне строка — название и цена, а поля уезжают в шторку. CSS умеет
 * прятать, но не переносить, а две копии полей — это два поля ввода на одно
 * значение. Ровно так же разведено образование в профиле.
 */

export function ServicesClient() {
  const works = useMasterWorks();
  const phone = usePhone();
  const [editing, setEditing] = useState<string | null>(null);

  useUnsavedGuard(works.dirty && !works.saving);

  const rows = works.form?.groups.flatMap((group) => group.rows) ?? [];
  const editingRow = rows.find((row) => row.uid === editing) ?? null;

  return (
    <PageColumn gap={false}>
      <div className="pb-3 md:pb-6">
        <h1 className="text-[27px] font-bold leading-[1.08] tracking-[-0.022em] text-neutral-text md:text-4xl md:tracking-tight">
          Услуги и цены
        </h1>
        <p className="mt-1.5 text-[13px] leading-snug text-neutral-text-secondary md:text-sm">
          Что вы делаете и сколько это стоит. По этим работам вас находят клиенты.
        </p>
      </div>

      <div className="flex flex-col gap-3 md:gap-6">
        {works.state === "loading" ? <ProfileSkeleton /> : null}

        {works.state === "error" ? (
          <div className="flex flex-col items-center gap-3.5 rounded-xl border border-gray-100 bg-white px-6 py-10 text-center shadow-sm">
            <span className="flex size-14 items-center justify-center rounded-xl bg-red-50">
              <Icon name="cloud_off" className="text-[28px] text-red-500" />
            </span>
            <div>
              <p className="text-[17px] font-bold tracking-[-0.01em] text-neutral-text">
                Прайс не загрузился
              </p>
              <p className="mt-1.5 text-sm leading-snug text-neutral-text-secondary">
                Проверьте соединение и попробуйте ещё раз.
              </p>
            </div>
            <button
              type="button"
              onClick={works.reload}
              className="flex h-12 w-full items-center justify-center gap-2 rounded-xl bg-primary text-[15px] font-bold text-white shadow-sm transition-[scale,background-color] duration-fast ease-out active:scale-[0.98] sm:w-auto sm:px-6 md:hover:bg-blue-600"
            >
              <Icon name="refresh" className="text-lg" />
              Повторить
            </button>
          </div>
        ) : null}

        {works.state === "ready" && works.form ? (
          <>
            <Meter total={works.counts.total} priced={works.counts.priced} />

            {works.form.groups.length === 0 ? (
              <Section className="flex flex-col items-start gap-3 p-4 md:p-8">
                <p className="text-[15px] leading-snug text-neutral-text md:text-base">
                  Сначала выберите специализацию в профиле — работы добавляются к ней.
                </p>
                <Link
                  href="/expert/profile"
                  className="flex h-11 items-center rounded-xl border border-primary px-4 text-sm font-bold text-primary transition-colors md:hover:bg-primary/5"
                >
                  Открыть профиль
                </Link>
              </Section>
            ) : null}

            {works.form.groups.map((group) => (
              <GroupSection
                key={group.specializationId}
                group={group}
                works={works}
                phone={phone}
                onEdit={setEditing}
              />
            ))}

            <Section>
              <SectionHead
                glyph={<Icon name="payments" className="text-[21px]" />}
                tone="amber"
                title="Условия"
                sub="Клиент увидит их под списком работ."
              />
              <SectionBody className="grid grid-cols-1 gap-4 md:grid-cols-[14rem_minmax(0,1fr)] md:gap-5">
                <div>
                  <label
                    htmlFor="works-min-order"
                    className="mb-1.5 block text-[13px] font-bold text-gray-700"
                  >
                    Минимальный заказ, ₽
                  </label>
                  <input
                    id="works-min-order"
                    type="text"
                    inputMode="numeric"
                    value={works.form.minOrder}
                    placeholder="Не указан"
                    onChange={(event) => works.patch({ minOrder: onlyDigits(event.target.value) })}
                    className={`${FIELD} tabular-nums`}
                  />
                </div>
                <div className="min-w-0">
                  <label
                    htmlFor="works-note"
                    className="mb-1.5 block text-[13px] font-bold text-gray-700"
                  >
                    Комментарий к ценам
                  </label>
                  <textarea
                    id="works-note"
                    rows={2}
                    maxLength={PRICING_NOTE_MAX}
                    value={works.form.note}
                    placeholder="Выезд и замер бесплатно при заказе, работаю по выходным"
                    onChange={(event) => works.patch({ note: event.target.value })}
                    className={`${FIELD} min-h-20 resize-none py-3 leading-relaxed [field-sizing:content] md:min-h-14`}
                  />
                  <Counter value={works.form.note.length} max={PRICING_NOTE_MAX} />
                </div>
              </SectionBody>
            </Section>

            <SaveBar
              dirty={works.dirty}
              saving={works.saving}
              onSave={() => void works.save()}
              onCancel={works.cancel}
            />
          </>
        ) : null}
      </div>

      <WorkSheet
        open={phone && editingRow !== null}
        onClose={() => setEditing(null)}
        row={editingRow}
        unitLabel={editingRow ? works.unitLabel(editingRow.unit) : ""}
        units={works.units}
        onChange={(changes) => editingRow && works.patchRow(editingRow.uid, changes)}
        onDelete={() => editingRow && works.removeRow(editingRow.uid)}
      />
    </PageColumn>
  );
}

/**
 * «Мастера с ценами стоят выше» и сколько работ с ценой.
 *
 * Полоска — не украшение: это единственное место, где мастеру сказано, зачем
 * выкладывать цены. Без работ она просит добавить работы, а не показывает
 * «0 из 0».
 */
function Meter({ total, priced }: { total: number; priced: number }) {
  const share = total > 0 ? Math.round((priced / total) * 100) : 0;
  return (
    <section className="flex flex-col gap-2.5 rounded-xl bg-blue-50 p-3.5 md:flex-row md:items-center md:gap-6 md:px-5 md:py-4">
      <p className="min-w-0 flex-1 text-[14px] leading-snug text-blue-900 md:text-[15px]">
        <b>Мастера с ценами стоят выше в списке.</b> Цена — ориентир «от», точную вы назовёте после
        осмотра.
      </p>
      {total > 0 ? (
        <div className="flex items-center gap-3 md:w-72 md:shrink-0">
          <div
            role="progressbar"
            aria-valuemin={0}
            aria-valuemax={total}
            aria-valuenow={priced}
            aria-label="Работ с ценой"
            className="h-2 flex-1 overflow-hidden rounded-full bg-blue-200"
          >
            <div
              className="h-full rounded-full bg-primary transition-[width] duration-slow ease-settle"
              style={{ width: `${share}%` }}
            />
          </div>
          <span className="shrink-0 text-[13px] font-bold tabular-nums text-blue-900">
            {priced} из {total} с ценой
          </span>
        </div>
      ) : null}
    </section>
  );
}

function GroupSection({
  group,
  works,
  phone,
  onEdit,
}: {
  group: GroupForm;
  works: MasterWorksController;
  phone: boolean;
  onEdit: (uid: string) => void;
}) {
  const add = (source: Parameters<MasterWorksController["addRow"]>[1]) => {
    const uid = works.addRow(group.specializationId, source);
    // На телефоне новая работа сразу открывается: добавили — и тут же цена.
    if (uid && phone) onEdit(uid);
  };

  return (
    <Section>
      <SectionHead
        glyph={<Icon name="handyman" className="text-[21px]" />}
        title={group.name}
        sub={
          group.rows.length === 0
            ? "Работ пока нет. Клиенты ищут по задаче — добавьте, что вы делаете."
            : undefined
        }
        right={
          group.rows.length > 0 ? (
            <span className="text-xs font-bold tabular-nums text-gray-400">
              {group.rows.length}
            </span>
          ) : undefined
        }
      />
      <SectionBody className="flex flex-col gap-3">
        {group.rows.length > 0 ? (
          phone ? (
            <ul className="flex flex-col gap-2">
              {group.rows.map((row) => (
                <li key={row.uid}>
                  <PhoneRow row={row} unitLabel={works.unitLabel(row.unit)} onOpen={onEdit} />
                </li>
              ))}
            </ul>
          ) : (
            <div className="overflow-x-auto">
              <div className="min-w-[620px]">
                <div className="grid grid-cols-[minmax(0,1fr)_7.5rem_8rem_8rem_2.75rem] items-center gap-3 pb-2 text-xs font-bold uppercase tracking-wider text-gray-400">
                  <span>Работа</span>
                  <span>За что</span>
                  <span>От, ₽</span>
                  <span>До, ₽</span>
                  <span />
                </div>
                {group.rows.map((row) => (
                  <DesktopRow key={row.uid} row={row} works={works} />
                ))}
              </div>
            </div>
          )
        ) : null}

        <WorkAdder
          specializationId={group.specializationId}
          takenWorkIds={group.rows.flatMap((row) => (row.workId === null ? [] : [row.workId]))}
          takenNames={group.rows.map((row) => row.name)}
          onPick={add}
        />
      </SectionBody>
    </Section>
  );
}

/** Метка у формулировки самого мастера: словарь её ещё не принял. */
function OwnWording() {
  return (
    <span className="shrink-0 rounded-full bg-[#f0f2f4] px-2 py-0.5 text-[11px] font-bold text-neutral-text-secondary">
      ваша формулировка
    </span>
  );
}

function PhoneRow({
  row,
  unitLabel,
  onOpen,
}: {
  row: WorkRow;
  unitLabel: string;
  onOpen: (uid: string) => void;
}) {
  const price = priceLabel(row);
  const error = rowError(row);
  return (
    <button
      type="button"
      onClick={() => onOpen(row.uid)}
      aria-label={`${row.name}: изменить цену`}
      className="flex w-full items-center gap-2.5 rounded-xl border border-gray-200 bg-white p-3 text-left transition-[scale,border-color] duration-fast ease-out active:scale-[0.985]"
    >
      <span className="min-w-0 flex-1">
        <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="text-[15px] font-bold leading-tight text-neutral-text">{row.name}</span>
          {row.canonical ? null : <OwnWording />}
        </span>
        <span
          className={`mt-1 block text-[13px] leading-snug ${
            error ? "text-red-500" : price ? "text-neutral-text-secondary" : "text-amber-700"
          }`}
        >
          {error ?? (price ? `${price} · ${unitLabel}` : `Цена не указана · ${unitLabel}`)}
        </span>
      </span>
      <Icon name="chevron_right" className="shrink-0 text-xl text-gray-300" />
    </button>
  );
}

function DesktopRow({ row, works }: { row: WorkRow; works: MasterWorksController }) {
  const error = rowError(row);
  const typical = typicalLabel(row.typicalFrom, row.typicalTo);
  // Единицу выбирают только у новой своей формулировки — см. `WorkSheet`.
  const unitEditable = row.workId === null;

  return (
    <div className="border-t border-gray-100 py-2">
      <div className="grid grid-cols-[minmax(0,1fr)_7.5rem_8rem_8rem_2.75rem] items-center gap-3">
        <span className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
          <span className="text-sm font-bold text-neutral-text">{row.name}</span>
          {row.canonical ? null : <OwnWording />}
        </span>
        {unitEditable ? (
          <select
            value={row.unit}
            aria-label={`${row.name}: за что цена`}
            onChange={(event) => works.patchRow(row.uid, { unit: event.target.value })}
            className={`${FIELD} px-2`}
          >
            {works.units.map((unit) => (
              <option key={unit.value} value={unit.value}>
                {unit.label}
              </option>
            ))}
          </select>
        ) : (
          <span className="text-sm text-neutral-text-secondary">{works.unitLabel(row.unit)}</span>
        )}
        <input
          type="text"
          inputMode="numeric"
          value={row.from}
          aria-label={`${row.name}: цена от`}
          aria-invalid={error ? true : undefined}
          placeholder={row.typicalFrom ? rub(row.typicalFrom) : ""}
          onChange={(event) => works.patchRow(row.uid, { from: onlyDigits(event.target.value) })}
          className={`${FIELD} text-right tabular-nums ${error ? "ring-2 ring-red-400" : ""}`}
        />
        <input
          type="text"
          inputMode="numeric"
          value={row.to}
          aria-label={`${row.name}: цена до`}
          aria-invalid={error ? true : undefined}
          placeholder={row.typicalTo ? rub(row.typicalTo) : ""}
          onChange={(event) => works.patchRow(row.uid, { to: onlyDigits(event.target.value) })}
          className={`${FIELD} text-right tabular-nums ${error ? "ring-2 ring-red-400" : ""}`}
        />
        <button
          type="button"
          onClick={() => works.removeRow(row.uid)}
          aria-label={`Убрать работу: ${row.name}`}
          className="flex size-11 items-center justify-center rounded-lg text-gray-400 transition-colors md:hover:bg-red-50 md:hover:text-red-500"
        >
          <Icon name="close" className="text-xl" />
        </button>
      </div>
      {error || (typical && !row.from) ? (
        <p className={`mt-1 text-xs ${error ? "text-red-500" : "text-neutral-text-secondary"}`}>
          {error ?? `Другие мастера: ${typical}`}
        </p>
      ) : null}
    </div>
  );
}
