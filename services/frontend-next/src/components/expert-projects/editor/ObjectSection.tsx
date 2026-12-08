"use client";

import { useEffect, useState } from "react";

import { FieldError } from "@/components/cabinet/FieldError";
import { InfoPopover } from "@/components/cabinet/InfoPopover";
import { Icon } from "@/components/icons";
import { type City, loadCities } from "@/lib/cities";
import {
  OBJECT_TYPES,
  type PlaceRef,
  type ProjectObjectForm,
  REALIZATIONS,
  loadComplexes,
  objectFieldError,
} from "@/lib/project-object";

/**
 * «Об объекте»: город, ЖК, площадь, комнаты, тип и статус проекта.
 *
 * Всё необязательно. Заполненный проект сам попадает в подборки сайта: «дизайн
 * квартир в ЖК …», «… в Ростове-на-Дону».
 *
 * ЖК выбирается из справочника выбранного города. Смена города сбрасывает ЖК:
 * ЖК из другого города сервер не примет. Своего ЖК в списке нет — значит, его
 * пока нет в справочнике: справочник ведёт администратор.
 */

const SELECT =
  "block min-h-[46px] w-full rounded-lg border-none bg-[#f0f2f4] px-4 py-2.5 text-[15px] text-gray-900 transition-all focus:bg-white focus:ring-2 focus:ring-primary md:min-h-0 md:text-sm dark:bg-gray-800 dark:text-white";
const INPUT = `${SELECT} placeholder:text-gray-500`;
const LABEL = "mb-1.5 block text-sm font-medium text-gray-700 dark:text-gray-300";

type Props = {
  value: ProjectObjectForm;
  onChange: (next: ProjectObjectForm) => void;
  /** Показать ошибку поля: после попытки сохранить, а не на каждом нажатии. */
  showErrors?: boolean;
};

export function ObjectSection({ value, onChange, showErrors = false }: Props) {
  const [cities, setCities] = useState<City[]>([]);
  const [complexes, setComplexes] = useState<PlaceRef[]>([]);

  useEffect(() => {
    let alive = true;
    loadCities().then((list) => {
      if (alive) setCities(list);
    });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    let alive = true;
    if (value.cityId === null) {
      setComplexes([]);
      return;
    }
    loadComplexes(value.cityId).then((list) => {
      if (alive) setComplexes(list);
    });
    return () => {
      alive = false;
    };
  }, [value.cityId]);

  const set = (patch: Partial<ProjectObjectForm>) => onChange({ ...value, ...patch });
  const error = showErrors ? objectFieldError(value) : null;

  return (
    <section className="rounded-xl border border-gray-100 bg-white p-5 shadow-sm md:p-8 dark:border-gray-700 dark:bg-[#1a2632]">
      <div className="mb-5">
        <h2 className="flex items-center gap-2 text-base font-bold text-neutral-text dark:text-white">
          <Icon name="location_on" className="text-[22px] text-primary" />
          Об объекте
          <InfoPopover label="Зачем заполнять сведения об объекте" small>
            По этим полям проект попадает в подборки на сайте. Например, «дизайн
            квартир в ЖК Левобережье». Так вас находят клиенты из того же дома
            и района.
          </InfoPopover>
        </h2>
        <p className="mt-1 text-xs text-gray-400">
          Необязательно. Помогает клиентам найти работу по городу и ЖК.
        </p>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <div>
          <label htmlFor="object-type" className={LABEL}>
            Тип объекта
          </label>
          <select
            id="object-type"
            value={value.objectType}
            onChange={(event) =>
              set({ objectType: event.target.value as ProjectObjectForm["objectType"] })
            }
            className={SELECT}
          >
            <option value="">Не указан</option>
            {OBJECT_TYPES.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="object-realization" className={LABEL}>
            Статус
          </label>
          <select
            id="object-realization"
            value={value.realization}
            onChange={(event) =>
              set({ realization: event.target.value as ProjectObjectForm["realization"] })
            }
            className={SELECT}
          >
            <option value="">Не указан</option>
            {REALIZATIONS.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="object-city" className={LABEL}>
            Город объекта
          </label>
          <select
            id="object-city"
            value={value.cityId ?? ""}
            onChange={(event) => {
              const cityId = event.target.value ? Number(event.target.value) : null;
              // ЖК принадлежит городу: со сменой города прежний ЖК неверен.
              set({ cityId, complexId: cityId === value.cityId ? value.complexId : null });
            }}
            className={SELECT}
          >
            <option value="">Не указан</option>
            {cities.map((city) => (
              <option key={city.id} value={city.id}>
                {city.name}
              </option>
            ))}
          </select>
        </div>

        <div>
            <label htmlFor="object-complex" className={LABEL}>
              Жилой комплекс
            </label>
            <select
              id="object-complex"
              value={value.complexId ?? ""}
              disabled={value.cityId === null}
              onChange={(event) =>
                set({ complexId: event.target.value ? Number(event.target.value) : null })
              }
              className={`${SELECT} disabled:opacity-60`}
            >
              <option value="">
                {value.cityId === null ? "Сначала выберите город" : "Не указан"}
              </option>
              {complexes.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </select>
            {value.cityId !== null && complexes.length === 0 ? (
              <p className="mt-1 text-xs text-gray-400">
                В этом городе ЖК пока нет в списке. Напишите в поддержку, мы добавим.
              </p>
            ) : null}
          </div>

        <div>
          <label htmlFor="object-area" className={LABEL}>
            Площадь, м²
          </label>
          <input
            id="object-area"
            type="text"
            inputMode="decimal"
            autoComplete="off"
            value={value.area}
            placeholder="72,5"
            aria-invalid={error?.field === "area" ? true : undefined}
            aria-describedby={error?.field === "area" ? "object-area-error" : undefined}
            onChange={(event) => set({ area: event.target.value })}
            className={`${INPUT} ${error?.field === "area" ? "ring-2 ring-red-400" : ""}`}
          />
          {error?.field === "area" ? (
            <FieldError id="object-area-error">{error.message}</FieldError>
          ) : null}
        </div>

        <div>
          <label htmlFor="object-rooms" className={LABEL}>
            Комнат
          </label>
          <input
            id="object-rooms"
            type="text"
            inputMode="numeric"
            autoComplete="off"
            value={value.rooms}
            placeholder="2. Студия: 0"
            aria-invalid={error?.field === "rooms" ? true : undefined}
            aria-describedby={error?.field === "rooms" ? "object-rooms-error" : undefined}
            onChange={(event) => set({ rooms: event.target.value })}
            className={`${INPUT} ${error?.field === "rooms" ? "ring-2 ring-red-400" : ""}`}
          />
          {error?.field === "rooms" ? (
            <FieldError id="object-rooms-error">{error.message}</FieldError>
          ) : null}
        </div>
      </div>
    </section>
  );
}
