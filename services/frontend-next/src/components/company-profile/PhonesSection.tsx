"use client";

import { useEffect, useState } from "react";

import { usePhone } from "@/components/cabinet/usePhone";
import { useToast } from "@/components/ui/Toast";
import {
  branchLabel,
  MAX_PHONES,
  type Branch,
  type City,
  type PhoneRow,
} from "@/lib/company-profile";

import { PhoneSheet } from "./PhoneSheet";
import { FIELD, Section, SectionBody, SectionHead } from "@/components/cabinet/sections";
import { AddButton, ListRow, RowMeta, SectionCount } from "./ui";

/**
 * Телефоны. Уезжают на сервер целиком по кнопке «Сохранить» — ручка
 * `PUT /companies/{id}/phones` заменяет список, а не правит по одному.
 *
 * Привязка номера — три уровня: вся компания, город или точка продаж. Города,
 * в которых есть точки, из выбора убраны: номер «на город», где стоит точка,
 * сервер всё равно свёл бы к этой точке, и выбор был бы обманом.
 *
 * Дерево на телефоне и на широком экране разное, и это не стили. Ниже 768px
 * номер — строка-карточка, а правка уезжает в шторку: развёрнутая строка формы
 * это номер, подпись и привязка в столбик, по 200 пикселей на номер, и тридцать
 * номеров превращают секцию в отдельный экран прокрутки. Выше 768px ширины
 * хватает на всё сразу, и прятать поля за нажатием значило бы добавить админу
 * по два нажатия на каждый номер. Медиазапросом это не сделать: CSS умеет
 * прятать, но не переносить, а две копии полей — это два поля ввода на одно
 * значение.
 */

type Props = {
  phones: PhoneRow[];
  onChange: (phones: PhoneRow[]) => void;
  branches: Branch[];
  cities: City[];
  /** Генератор ключей строк: живёт во владельце формы, чтобы не сбрасываться. */
  nextUid: () => string;
};

export function PhonesSection({ phones, onChange, branches, cities, nextUid }: Props) {
  const toast = useToast();
  const narrow = usePhone();
  const [openUid, setOpenUid] = useState<string | null>(null);
  const [sheetOpen, setSheetOpen] = useState(false);

  const citiesWithoutBranches = cities.filter(
    (city) => !branches.some((branch) => branch.city_id === city.id),
  );

  /**
   * Привязка, потерявшая смысл, сбрасывается на «вся компания».
   *
   * Город могли убрать из географии, а в городе — завести точку продаж, и
   * тогда уровня «город» для него больше нет. Такой `city_id` в выборе не
   * соответствует ни одному варианту: поле показалось бы пустым, а на
   * сохранении уехало бы прежнее значение — то есть экран врал бы о том, что
   * будет сохранено. Та же нормализация была в renderPhones оригинала.
   */
  useEffect(() => {
    const fixed = phones.map((phone) => {
      const branchGone =
        phone.branch_id !== null &&
        !branches.some((branch) => branch.id === phone.branch_id);
      const cityGone =
        phone.city_id !== null &&
        !citiesWithoutBranches.some((city) => city.id === phone.city_id);
      if (!branchGone && !cityGone) return phone;
      return {
        ...phone,
        branch_id: branchGone ? null : phone.branch_id,
        city_id: cityGone ? null : phone.city_id,
      };
    });
    if (fixed.some((phone, index) => phone !== phones[index])) onChange(fixed);
  });

  function cityName(cityId: number): string {
    return cities.find((city) => city.id === cityId)?.name ?? "";
  }

  function update(uid: string, patch: Partial<PhoneRow>) {
    onChange(phones.map((phone) => (phone.uid === uid ? { ...phone, ...patch } : phone)));
  }

  function remove(uid: string) {
    onChange(phones.filter((phone) => phone.uid !== uid));
  }

  function add() {
    if (phones.length >= MAX_PHONES) {
      toast(`Достигнут лимит ${MAX_PHONES} телефонов.`, "error");
      return;
    }
    const uid = nextUid();
    onChange([...phones, { uid, value: "", name: "", branch_id: null, city_id: null }]);
    // На телефоне новый номер сразу открывает шторку: пустая строка-карточка
    // без полей не сообщает, что с ней делать дальше.
    if (narrow) {
      setOpenUid(uid);
      setSheetOpen(true);
    }
  }

  function bindValue(phone: PhoneRow): string {
    if (phone.branch_id) return `branch:${phone.branch_id}`;
    if (phone.city_id) return `city:${phone.city_id}`;
    return "company";
  }

  function changeBind(uid: string, raw: string) {
    if (raw.startsWith("branch:")) {
      update(uid, { branch_id: Number(raw.slice(7)), city_id: null });
    } else if (raw.startsWith("city:")) {
      update(uid, { branch_id: null, city_id: Number(raw.slice(5)) });
    } else {
      update(uid, { branch_id: null, city_id: null });
    }
  }

  /** К чему привязан номер — одной строкой со своим значком и цветом. */
  function hint(phone: PhoneRow) {
    if (phone.branch_id) {
      const branch = branches.find((item) => item.id === phone.branch_id);
      return {
        text: branch ? branchLabel(branch) : "Точка продаж",
        icon: "store",
        color: "text-primary",
      };
    }
    if (phone.city_id) {
      return {
        text: `Город: ${cityName(phone.city_id)}`,
        icon: "location_on",
        color: "text-emerald-600",
      };
    }
    return { text: "Общий номер компании", icon: "domain", color: "text-gray-400" };
  }

  const openPhone = phones.find((phone) => phone.uid === openUid) ?? null;

  return (
    <Section>
      <SectionHead
        icon="call"
        tone="green"
        title="Телефоны"
        sub="Номер можно привязать к компании, городу или точке продаж."
        right={<SectionCount value={phones.length} max={MAX_PHONES} />}
      />
      <SectionBody className="flex flex-col gap-2.5">
        {narrow
          ? phones.map((phone) => {
              const info = hint(phone);
              return (
                <ListRow
                  key={phone.uid}
                  icon="call"
                  tone="green"
                  onClick={() => {
                    setOpenUid(phone.uid);
                    setSheetOpen(true);
                  }}
                  label={`Изменить номер ${phone.value || "без номера"}`}
                >
                  <span
                    className={`block text-base font-bold leading-tight tabular-nums ${
                      phone.value ? "text-neutral-text" : "text-gray-400"
                    }`}
                  >
                    {phone.value || "Номер не заполнен"}
                  </span>
                  {phone.name?.trim() ? (
                    <span className="mt-0.5 block text-[13px] leading-snug text-neutral-text-secondary">
                      {phone.name}
                    </span>
                  ) : null}
                  <RowMeta icon={info.icon} text={info.text} className={info.color} />
                </ListRow>
              );
            })
          : phones.map((phone) => {
              const info = hint(phone);
              return (
                <div
                  key={phone.uid}
                  className="flex flex-col gap-3 rounded-xl border border-gray-200 bg-[#fdfdfe] p-4 md:flex-row md:items-start"
                >
                  <div className="flex min-w-0 flex-1 flex-col gap-2 sm:flex-row sm:items-start">
                    <div className="relative min-w-0 flex-1">
                      <span className="material-symbols-outlined pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-xl text-gray-400">
                        call
                      </span>
                      <input
                        type="tel"
                        maxLength={30}
                        value={phone.value}
                        placeholder="+7 (999) 123-45-67"
                        aria-label="Номер телефона"
                        onChange={(event) => update(phone.uid, { value: event.target.value })}
                        className={`${FIELD} pl-10 pr-4`}
                      />
                    </div>
                    <input
                      type="text"
                      maxLength={100}
                      value={phone.name ?? ""}
                      placeholder="Подпись: Отдел продаж"
                      aria-label="Подпись номера"
                      onChange={(event) => update(phone.uid, { name: event.target.value })}
                      className={`${FIELD} min-w-0 flex-1`}
                    />
                  </div>

                  <div className="flex min-w-0 flex-1 items-start gap-2">
                    <div className="min-w-0 flex-1">
                      <select
                        value={bindValue(phone)}
                        aria-label="Привязка номера"
                        onChange={(event) => changeBind(phone.uid, event.target.value)}
                        className={`${FIELD} cursor-pointer`}
                      >
                        <optgroup label="Компания">
                          <option value="company">Вся компания (общий номер)</option>
                        </optgroup>
                        {citiesWithoutBranches.length ? (
                          <optgroup label="Города (без точек продаж)">
                            {citiesWithoutBranches.map((city) => (
                              <option key={city.id} value={`city:${city.id}`}>
                                г. {city.name}
                              </option>
                            ))}
                          </optgroup>
                        ) : null}
                        {branches.length ? (
                          <optgroup label="Точки продаж">
                            {branches.map((branch) => (
                              <option key={branch.id} value={`branch:${branch.id}`}>
                                {branchLabel(branch)}
                                {branch.city_id
                                  ? ` — ${cityName(branch.city_id) || branch.city_name || ""}`
                                  : ""}
                              </option>
                            ))}
                          </optgroup>
                        ) : null}
                      </select>
                      <p className={`mt-1.5 flex items-center gap-1 text-xs ${info.color}`}>
                        <span className="material-symbols-outlined text-[14px]">
                          {info.icon}
                        </span>
                        <span>{info.text}</span>
                      </p>
                    </div>
                    <button
                      type="button"
                      title="Удалить"
                      aria-label="Удалить номер"
                      onClick={() => remove(phone.uid)}
                      className="flex size-10 shrink-0 items-center justify-center rounded-lg text-gray-400 transition-colors hover:bg-red-50 hover:text-red-500"
                    >
                      <span className="material-symbols-outlined text-xl">delete</span>
                    </button>
                  </div>
                </div>
              );
            })}

        {phones.length === 0 ? (
          <p className="text-sm leading-snug text-neutral-text-secondary">
            Номеров пока нет. Добавьте общий номер компании или номер точки продаж.
          </p>
        ) : null}

        <AddButton onClick={add} disabled={phones.length >= MAX_PHONES}>
          Добавить телефон
        </AddButton>
      </SectionBody>

      {narrow ? (
        <PhoneSheet
          open={sheetOpen}
          onClose={() => setSheetOpen(false)}
          phone={openPhone}
          branches={branches}
          cities={citiesWithoutBranches}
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
