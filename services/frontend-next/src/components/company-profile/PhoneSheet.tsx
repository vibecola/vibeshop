"use client";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { branchLabel, type Branch, type City, type PhoneRow } from "@/lib/company-profile";

import { FIELD } from "@/components/cabinet/sections";

/**
 * Телефон на телефоне: номер, подпись и то, где номер показывать.
 *
 * Привязка нарисована списком, а не `<select>` с тремя группами: в списке
 * видно всё сразу — и общий номер компании, и адрес точки под её названием, —
 * а в родном выпадающем списке iOS адрес обрезается на середине, и две точки
 * на одной улице становятся неразличимы.
 *
 * Правки уходят в форму сразу, отдельной кнопки «Сохранить» здесь нет: этой
 * формой распоряжается полоса внизу страницы, и вторая кнопка сохранения на
 * шторке обещала бы, что номер уже уехал на сервер. Поэтому же удаление не
 * переспрашивает: оно правит состояние формы, и «Отмена» в полосе его вернёт,
 * в отличие от удаления точки продаж, которое уходит на сервер сразу.
 */

type Props = {
  open: boolean;
  onClose: () => void;
  phone: PhoneRow | null;
  branches: Branch[];
  /** Города, в которых нет точек: уровня «город» для остальных не существует. */
  cities: City[];
  onChange: (patch: Partial<PhoneRow>) => void;
  onDelete: () => void;
};

export function PhoneSheet({
  open,
  onClose,
  phone,
  branches,
  cities,
  onChange,
  onDelete,
}: Props) {
  const selected = phone?.branch_id
    ? `branch:${phone.branch_id}`
    : phone?.city_id
      ? `city:${phone.city_id}`
      : "company";

  function cityNameOf(branch: Branch): string {
    return cities.find((city) => city.id === branch.city_id)?.name ?? branch.city_name ?? "";
  }

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title="Телефон"
      subtitle="Где показывать этот номер"
      footer={
        <button
          type="button"
          onClick={onClose}
          className="h-12 w-full rounded-xl bg-primary text-[15px] font-bold text-white transition-[scale,background-color] duration-fast ease-out active:scale-[0.98] md:hover:bg-blue-600"
        >
          Готово
        </button>
      }
    >
      <div className="flex flex-col gap-4">
        <div>
          <label
            htmlFor="phone-value"
            className="mb-1.5 block text-[13px] font-bold text-gray-700"
          >
            Номер <span className="text-red-500">*</span>
          </label>
          <div className="relative">
            <span className="material-symbols-outlined pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-lg text-gray-400">
              call
            </span>
            <input
              id="phone-value"
              type="tel"
              maxLength={30}
              value={phone?.value ?? ""}
              placeholder="+7 (999) 123-45-67"
              onChange={(event) => onChange({ value: event.target.value })}
              className={`${FIELD} pl-10 font-bold tabular-nums`}
            />
          </div>
        </div>

        <div>
          <label
            htmlFor="phone-name"
            className="mb-1.5 block text-[13px] font-bold text-gray-700"
          >
            Подпись
          </label>
          <input
            id="phone-name"
            type="text"
            maxLength={100}
            value={phone?.name ?? ""}
            placeholder="Напр.: отдел продаж"
            onChange={(event) => onChange({ name: event.target.value })}
            className={FIELD}
          />
        </div>

        <div>
          <span className="mb-2 block text-[13px] font-bold text-gray-700">
            Где показывать
          </span>
          <div className="flex flex-col gap-2">
            <BindOption
              icon="domain"
              title="Вся компания"
              sub="Общий номер, виден везде"
              active={selected === "company"}
              onSelect={() => onChange({ branch_id: null, city_id: null })}
            />

            {branches.length ? (
              <p className="px-0.5 pt-1 text-xs font-bold uppercase tracking-wider text-gray-400">
                Точки продаж
              </p>
            ) : null}
            {branches.map((branch) => (
              <BindOption
                key={branch.id}
                icon="store"
                title={branchLabel(branch)}
                sub={branch.name?.trim() ? (branch.address ?? "") : cityNameOf(branch)}
                active={selected === `branch:${branch.id}`}
                onSelect={() => onChange({ branch_id: branch.id, city_id: null })}
              />
            ))}

            {cities.length ? (
              <p className="px-0.5 pt-1 text-xs font-bold uppercase tracking-wider text-gray-400">
                Города без точек продаж
              </p>
            ) : null}
            {cities.map((city) => (
              <BindOption
                key={city.id}
                icon="location_on"
                title={city.name}
                active={selected === `city:${city.id}`}
                onSelect={() => onChange({ branch_id: null, city_id: city.id })}
              />
            ))}
          </div>
        </div>

        <button
          type="button"
          onClick={() => {
            onDelete();
            onClose();
          }}
          className="flex h-12 w-full items-center justify-center gap-2 rounded-xl border border-red-200 bg-white text-[15px] font-bold text-red-500 transition-[scale,background-color] duration-fast ease-out active:scale-[0.98] md:hover:bg-red-50"
        >
          <span className="material-symbols-outlined text-[19px]">delete</span>
          Удалить номер
        </button>
      </div>
    </BottomSheet>
  );
}

function BindOption({
  icon,
  title,
  sub,
  active,
  onSelect,
}: {
  icon: string;
  title: string;
  sub?: string;
  active: boolean;
  onSelect: () => void;
}) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onSelect}
      className={`flex min-h-[52px] w-full items-center gap-2.5 rounded-xl border px-3 py-2 text-left transition-[scale,border-color,background-color] duration-fast ease-out active:scale-[0.985] ${
        active
          ? "border-primary bg-primary/[0.06]"
          : "border-gray-200 bg-white md:hover:border-gray-300"
      }`}
    >
      <span
        className={`material-symbols-outlined shrink-0 text-xl ${
          active ? "text-primary" : "text-gray-400"
        }`}
      >
        {icon}
      </span>
      <span className="min-w-0 flex-1">
        <span className="block text-[15px] font-bold leading-tight text-neutral-text">
          {title}
        </span>
        {sub ? (
          <span className="mt-0.5 block truncate text-xs text-neutral-text-secondary">
            {sub}
          </span>
        ) : null}
      </span>
      {active ? (
        <span className="material-symbols-outlined shrink-0 text-xl text-primary">
          check
        </span>
      ) : null}
    </button>
  );
}
