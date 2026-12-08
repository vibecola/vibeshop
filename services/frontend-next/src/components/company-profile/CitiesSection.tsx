"use client";

import { MAX_CITIES, type Branch, type City } from "@/lib/company-profile";

import { CityPicker } from "@/components/cabinet/CityPicker";
import { Section, SectionBody, SectionHead, Toggle } from "@/components/cabinet/sections";
import { SectionCount } from "./ui";

/**
 * География работы: «по всей России» и список городов.
 *
 * Сам выбор (поиск, подсказки, чипы) переехал в
 * `components/cabinet/CityPicker`: тот же вопрос задаёт профиль специалиста, и
 * вторая строка поиска разошлась бы с первой порогом подсказок и высотой чипа.
 * Здесь осталось то, что есть только у компании: лимит городов, отметка «в
 * городе есть точки продаж» и запрет убирать такой город.
 *
 * Город с точками продаж убрать нельзя — иначе точка осталась бы в городе,
 * которого у компании нет, и её телефоны повисли бы в воздухе. Об этом
 * сообщает тост, а не молчаливый отказ: кнопка есть, и человек должен узнать,
 * почему она не сработала.
 *
 * Тумблер «по всей России» стоит полосой внутри карточки, над городами, а не
 * в шапке справа: он отвечает за список под ним, а из шапки он относился к
 * заголовку секции и на телефоне переносился под него отдельной строкой,
 * теряя связь и с тем и с другим.
 */

type Props = {
  cities: City[];
  allCities: City[];
  branches: Branch[];
  isNationwide: boolean;
  onNationwideChange: (value: boolean) => void;
  onAdd: (city: City) => void;
  onRemove: (cityId: number) => void;
};

export function CitiesSection({
  cities,
  allCities,
  branches,
  isNationwide,
  onNationwideChange,
  onAdd,
  onRemove,
}: Props) {
  return (
    <Section>
      <SectionHead
        icon="location_on"
        title="География работы"
        sub="Города, в которых компания принимает заказы."
        right={isNationwide ? null : <SectionCount value={cities.length} max={MAX_CITIES} />}
      />
      <SectionBody className="flex flex-col gap-3">
        <div className="flex items-center gap-3 rounded-xl border border-gray-100 bg-gray-50 px-3 py-2.5">
          <div className="min-w-0 flex-1">
            <p className="text-sm font-bold text-neutral-text">Работаем по всей России</p>
            <p className="mt-0.5 text-xs leading-snug text-neutral-text-secondary">
              Тогда города выбирать не нужно
            </p>
          </div>
          <Toggle
            checked={isNationwide}
            onChange={onNationwideChange}
            label="Работа по всей России"
          />
        </div>

        <CityPicker
          cities={cities}
          allCities={allCities}
          onAdd={onAdd}
          onRemove={onRemove}
          disabled={isNationwide}
          limit={MAX_CITIES}
          placeholder="Добавить город"
          emptyText="Города не выбраны. Пока их нет, компанию не найдут по городу."
          badge={(city) =>
            branches.some((branch) => branch.city_id === city.id) ? (
              <span
                title="В городе есть точки продаж"
                className="material-symbols-outlined text-[15px] opacity-70"
              >
                store
              </span>
            ) : null
          }
        />
      </SectionBody>
    </Section>
  );
}
