"use client";

import { CityPicker } from "@/components/cabinet/CityPicker";
import { ContactsSection } from "@/components/cabinet/ContactsSection";
import { Counter, FIELD, Toggle } from "@/components/cabinet/sections";
import { AvatarPicker } from "@/components/expert-profile/AvatarPicker";
import { ChipPicker } from "@/components/expert-profile/ChipPicker";
import { Icon, type IconName } from "@/components/icons";
import {
  ABOUT_MAX,
  EXPERIENCE_MAX,
  FULL_NAME_MAX,
  MAX_CONTACTS,
  MAX_SPECIALIZATIONS,
} from "@/lib/expert-profile";
import type { StepNumber } from "@/lib/expert-setup";

import type { SetupController } from "./useExpertSetup";

/**
 * Тела шести шагов мастера настройки.
 *
 * Ни одного своего поля здесь нет: чипы профессий, выбор городов, список
 * способов связи и круг портрета — те же компоненты, что стоят на
 * `/expert/profile`. Мастер спрашивает ровно то, что потом правят в профиле, и
 * вторая форма на те же поля означала бы, что добавленный мессенджер
 * появляется на одном экране и не появляется на соседнем.
 *
 * Секции при этом стоят без своих карточек (`bare`): карточка здесь одна —
 * сам шаг, а карточка в карточке на телефоне читается как две слипшиеся по
 * ошибке.
 */

/** Значок шага. Все шесть имён есть в карте контуров: значки тут инлайновые. */
export const STEP_ICONS: Record<StepNumber, IconName> = {
  1: "badge",
  2: "photo_camera",
  3: "design_services",
  4: "location_on",
  5: "call",
  6: "edit_note",
};

export function StepBody({ setup }: { setup: SetupController }) {
  switch (setup.step) {
    case 1:
      return <NameStep setup={setup} />;
    case 2:
      return <PhotoStep setup={setup} />;
    case 3:
      return <WorkStep setup={setup} />;
    case 4:
      return <PlacesStep setup={setup} />;
    case 5:
      return <ContactsStep setup={setup} />;
    case 6:
      return <AboutStep setup={setup} />;
  }
}

/** Подсказка под полем: одна строка, значок и текст. */
function Hint({ icon, children }: { icon: IconName; children: React.ReactNode }) {
  return (
    <p className="flex items-start gap-1.5 text-[13px] leading-snug text-neutral-text-secondary">
      <Icon name={icon} className="mt-px shrink-0 text-base" />
      <span>{children}</span>
    </p>
  );
}

function Label({ htmlFor, children }: { htmlFor: string; children: React.ReactNode }) {
  return (
    <label htmlFor={htmlFor} className="block text-[13px] font-bold text-gray-700">
      {children}
    </label>
  );
}

// ─── 1. Имя ─────────────────────────────────────────────────────

function NameStep({ setup }: { setup: SetupController }) {
  const { form, patch, forward } = setup;
  // Счётчик показывается только у предела. «14 / 255» под каждым полем —
  // это шум, который перестают замечать ровно к тому моменту, когда он
  // впервые понадобится. То же правило, что в профиле.
  const nearLimit = form.fullName.length > FULL_NAME_MAX * 0.8;

  return (
    <div className="flex flex-col gap-2.5">
      <Label htmlFor="setup-name">Имя и фамилия</Label>
      <input
        id="setup-name"
        type="text"
        autoFocus
        autoComplete="name"
        maxLength={FULL_NAME_MAX}
        value={form.fullName}
        placeholder="Например: Иван Иванов"
        onChange={(event) => patch({ fullName: event.target.value })}
        // Enter на телефоне это кнопка «готово» над клавиатурой: она обязана
        // делать то же, что кнопка на экране, иначе шаг выглядит зависшим.
        onKeyDown={(event) => {
          if (event.key === "Enter") {
            event.preventDefault();
            void forward();
          }
        }}
        className={`${FIELD} min-h-[52px] text-base font-medium md:min-h-[46px]`}
      />
      {nearLimit ? <Counter value={form.fullName.length} max={FULL_NAME_MAX} /> : null}
      <Hint icon="info">Укажите настоящее имя: так клиенты вам больше доверяют.</Hint>
    </div>
  );
}

// ─── 2. Фото ────────────────────────────────────────────────────

function PhotoStep({ setup }: { setup: SetupController }) {
  return (
    <div className="flex flex-col gap-4">
      <AvatarPicker
        profile={setup.avatarTarget}
        layout="hero"
        showLabel={false}
        hint="JPG, PNG или WebP, до 5 МБ"
      />
      <Hint icon="info">Фото можно добавить позже, в профиле.</Hint>
    </div>
  );
}

// ─── 3. Профессия и опыт ────────────────────────────────────────

function WorkStep({ setup }: { setup: SetupController }) {
  const { form, patch, specializations } = setup;

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-2.5">
        <div className="flex items-baseline justify-between gap-3">
          <p className="text-[15px] font-bold leading-tight text-neutral-text">Профессия</p>
          <span className="text-xs font-bold tabular-nums text-gray-400">
            {form.specializationIds.length} / {MAX_SPECIALIZATIONS}
          </span>
        </div>
        <ChipPicker
          options={specializations}
          selected={form.specializationIds}
          onChange={(specializationIds) => patch({ specializationIds })}
          max={MAX_SPECIALIZATIONS}
          searchPlaceholder="Найти профессию"
          emptyText="Список профессий не загрузился. Профессию можно выбрать позже, в профиле."
        />
      </div>

      <div className="flex flex-col gap-2.5">
        <Label htmlFor="setup-experience">Опыт работы</Label>
        <div className="relative max-w-[200px]">
          <input
            id="setup-experience"
            type="number"
            inputMode="numeric"
            min={0}
            max={EXPERIENCE_MAX}
            value={form.experience}
            placeholder="0"
            onChange={(event) => {
              const raw = event.target.value;
              if (raw === "") {
                patch({ experience: "" });
                return;
              }
              const years = Number.parseInt(raw, 10);
              if (Number.isNaN(years)) return;
              patch({ experience: String(Math.max(0, Math.min(EXPERIENCE_MAX, years))) });
            }}
            className={`${FIELD} pr-14 text-base font-medium tabular-nums`}
          />
          <span className="pointer-events-none absolute right-4 top-1/2 -translate-y-1/2 text-sm text-neutral-text-secondary">
            лет
          </span>
        </div>
        <Hint icon="history">Сколько лет вы работаете по специальности.</Hint>
      </div>
    </div>
  );
}

// ─── 4. География ───────────────────────────────────────────────

function PlacesStep({ setup }: { setup: SetupController }) {
  const { form, patch, allCities } = setup;

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center gap-3 rounded-xl bg-[#f0f2f4] p-3.5">
        <Icon name="location_city" className="shrink-0 text-[22px] text-primary" />
        <p className="min-w-0 flex-1 text-[15px] font-bold leading-tight text-neutral-text">
          Работаю по всей России
        </p>
        <Toggle
          checked={form.isNationwide}
          onChange={(isNationwide) => patch({ isNationwide })}
          label="Работаю по всей России"
        />
      </div>

      <CityPicker
        cities={form.cities}
        allCities={allCities}
        disabled={form.isNationwide}
        onAdd={(city) => patch({ cities: [...form.cities, city] })}
        onRemove={(cityId) => patch({ cities: form.cities.filter((city) => city.id !== cityId) })}
        emptyText="Город не выбран. Добавьте те, куда готовы выезжать."
      />
    </div>
  );
}

// ─── 5. Контакты ────────────────────────────────────────────────

function ContactsStep({ setup }: { setup: SetupController }) {
  const { form, patch } = setup;

  return (
    <div className="flex flex-col gap-5">
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <div className="flex flex-col gap-2">
          <Label htmlFor="setup-phone">Телефон</Label>
          <div className="relative">
            <Icon
              name="call"
              className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-lg text-gray-400"
            />
            <input
              id="setup-phone"
              type="tel"
              inputMode="tel"
              autoComplete="tel"
              maxLength={30}
              value={form.phone}
              placeholder="+7 (999) 123-45-67"
              onChange={(event) => patch({ phone: event.target.value })}
              className={`${FIELD} pl-10 tabular-nums`}
            />
          </div>
        </div>

        <div className="flex flex-col gap-2">
          <Label htmlFor="setup-email">Почта</Label>
          <div className="relative">
            <Icon
              name="mail"
              className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-lg text-gray-400"
            />
            <input
              id="setup-email"
              type="email"
              inputMode="email"
              autoComplete="email"
              maxLength={320}
              value={form.email}
              placeholder="mail@example.com"
              onChange={(event) => patch({ email: event.target.value })}
              className={`${FIELD} pl-10`}
            />
          </div>
        </div>
      </div>

      <div className="border-t border-gray-100 pt-4">
        <ContactsSection
          bare
          contacts={form.contacts}
          onContactsChange={(contacts) => patch({ contacts })}
          max={MAX_CONTACTS}
          title="Другие способы связи"
          sub="Telegram, WhatsApp, ВКонтакте, свой сайт."
          emptyText="Пока ничего не добавлено."
          addLabel="Добавить способ связи"
        />
      </div>
    </div>
  );
}

// ─── 6. О себе ──────────────────────────────────────────────────

/**
 * Подсказки, о чём писать. В оригинале это были четыре серых чипа, похожих на
 * кнопки: их пробовали нажимать. Здесь это строка примеров, а не элементы
 * управления.
 */
const ABOUT_TOPICS = "Опыт, подход к работе, ключевые навыки, чем гордитесь.";

function AboutStep({ setup }: { setup: SetupController }) {
  const { form, patch } = setup;

  return (
    <div className="flex flex-col gap-2.5">
      <Label htmlFor="setup-about">Коротко о себе</Label>
      <textarea
        id="setup-about"
        rows={6}
        maxLength={ABOUT_MAX}
        value={form.about}
        placeholder="Например: 7 лет делаю ремонт под ключ. Беру сложные объекты: от планировки до сдачи. Работаю по Москве и области."
        onChange={(event) => patch({ about: event.target.value })}
        className={`${FIELD} resize-none py-3 leading-relaxed`}
      />
      <Counter value={form.about.length} max={ABOUT_MAX} />
      <Hint icon="lightbulb">{ABOUT_TOPICS}</Hint>
      <Hint icon="info">Профиль можно дополнить в любое время.</Hint>
    </div>
  );
}
