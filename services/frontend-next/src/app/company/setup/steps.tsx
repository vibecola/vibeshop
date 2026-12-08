"use client";

import { useRef, useState } from "react";

import { CityPicker } from "@/components/cabinet/CityPicker";
import { Counter, FIELD, Toggle } from "@/components/cabinet/sections";
import { Icon, type IconName } from "@/components/icons";
import { UploadFailed, UploadSpinner } from "@/components/cabinet/UploadStatus";
import { ABOUT_MAX, DAY_PRESETS, NAME_MAX, PHONE_MAX } from "@/lib/company-setup";
import { DAY_NAMES, MAX_CITIES } from "@/lib/company-profile";

import type { SetupController } from "./useCompanySetup";

/**
 * Тела пяти шагов мастера настройки компании.
 *
 * Своих виджетов здесь два: зона логотипа и набор дней недели. Всё остальное —
 * те же компоненты, что стоят на `/profile`: выбор городов, переключатель «по
 * всей России», счётчик символов, общий класс поля. Мастер спрашивает ровно то,
 * что потом правят в профиле, и вторая форма на те же поля означала бы, что
 * добавленный город появляется на одном экране и не появляется на соседнем.
 */

/**
 * Значок шага. Все пять имён есть в карте контуров — значки тут инлайновые.
 *
 * Часть имён отличается от шаблона: `domain`, `add_a_photo` и `map` в карту не
 * входят (генератор берёт только те контуры, что реально используются). Взяты
 * ближайшие по смыслу из уже собранных: у шага о названии тот же `storefront`,
 * которым помечен магазин на всём сайте.
 */
export const STEP_ICONS: Record<number, IconName> = {
  1: "storefront",
  2: "photo_camera",
  3: "edit_note",
  4: "location_city",
  5: "schedule",
};

export function StepBody({ setup }: { setup: SetupController }) {
  switch (setup.step) {
    case 1:
      return <NameStep setup={setup} />;
    case 2:
      return <LogoStep setup={setup} />;
    case 3:
      return <AboutStep setup={setup} />;
    case 4:
      return <PlacesStep setup={setup} />;
    case 5:
      return <HoursStep setup={setup} />;
    default:
      return null;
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

/** Ошибка под полем. Красное вместе со значком: цвет один не читается дальтоником. */
function FieldError({ children }: { children: React.ReactNode }) {
  return (
    <p role="alert" className="flex items-start gap-1.5 text-[13px] font-medium text-red-500">
      <Icon name="error" className="mt-px shrink-0 text-base" />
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

// ─── 1. Название и телефон ──────────────────────────────────────

function NameStep({ setup }: { setup: SetupController }) {
  const { form, patch, forward, nameError, phoneError } = setup;
  // Счётчик показывается только у предела. «14 / 50» под каждым полем — это шум,
  // который перестают замечать ровно к тому моменту, когда он впервые
  // понадобится. То же правило, что в профиле.
  const nearLimit = form.name.length > NAME_MAX * 0.8;

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-col gap-2.5">
        <Label htmlFor="setup-company-name">
          Название компании <span className="text-red-500">*</span>
        </Label>
        <input
          id="setup-company-name"
          type="text"
          autoFocus
          autoComplete="organization"
          maxLength={NAME_MAX}
          value={form.name}
          placeholder="Например: Мебельный дом"
          aria-invalid={!!nameError}
          onChange={(event) => {
            patch({ name: event.target.value });
            setup.clearNameError();
          }}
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
        {nameError ? <FieldError>{nameError}</FieldError> : null}
        {nearLimit ? <Counter value={form.name.length} max={NAME_MAX} /> : null}
        <Hint icon="info">Укажите имя бренда: покупатели ищут именно его.</Hint>
      </div>

      <div className="flex flex-col gap-2.5">
        <Label htmlFor="setup-company-phone">
          Телефон <span className="font-normal text-neutral-text-secondary">(необязательно)</span>
        </Label>
        <div className="relative">
          <Icon
            name="call"
            className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-lg text-gray-400"
          />
          <input
            id="setup-company-phone"
            type="tel"
            inputMode="tel"
            autoComplete="tel"
            maxLength={PHONE_MAX}
            value={form.phone}
            placeholder="+7 (999) 123-45-67"
            aria-invalid={!!phoneError}
            onChange={(event) => {
              patch({ phone: event.target.value });
              setup.clearPhoneError();
            }}
            className={`${FIELD} min-h-[52px] pl-10 tabular-nums md:min-h-[46px]`}
          />
        </div>
        {phoneError ? <FieldError>{phoneError}</FieldError> : null}
        <Hint icon="info">Это общий номер компании. Номера точек продаж заводят в профиле.</Hint>
      </div>
    </div>
  );
}

// ─── 2. Логотип ─────────────────────────────────────────────────

/**
 * Зона логотипа: квадрат превью, подпись и скрытое поле файла.
 *
 * Перетаскивание оставлено, но оно здесь второе по важности: мастер проходят с
 * телефона, где перетаскивать нечем. Поэтому вся зона это одна кнопка, а не
 * рамка с кнопкой внутри: на 320 точках отдельная кнопка «выбрать» отняла бы у
 * подписи половину строки.
 */
function LogoStep({ setup }: { setup: SetupController }) {
  const { shownLogo, logoName, pickLogo, clearLogo, hasLogo, logoUploading, logoUploadError, retryLogoUpload } =
    setup;
  const inputRef = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);

  function open() {
    inputRef.current?.click();
  }

  return (
    <div className="flex flex-col gap-4">
      <button
        type="button"
        onClick={open}
        onDragOver={(event) => {
          event.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(event) => {
          event.preventDefault();
          setOver(false);
          const file = event.dataTransfer.files[0];
          // Негодный файл теперь называют словами: проверку делает `pickLogo`.
          if (file) pickLogo(file);
        }}
        className={`flex w-full items-center gap-4 rounded-2xl border-2 border-dashed p-4 text-left transition-colors duration-fast ease-out ${
          over ? "border-primary bg-primary/5" : "border-gray-300 bg-[#f8fafc] md:hover:border-primary"
        }`}
      >
        <span className="relative flex size-16 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm md:size-20">
          {shownLogo ? (
            // Обычный `img`, а не `next/image`: адрес приходит из object URL
            // выбранного файла, и оптимизатору с ним делать нечего.
            // eslint-disable-next-line @next/next/no-img-element
            <img src={shownLogo} alt="" className="size-full object-contain p-1.5" />
          ) : (
            <Icon name="image" className="text-[32px] text-gray-300" />
          )}
          <UploadSpinner active={logoUploading} />
        </span>

        <span className="min-w-0 flex-1">
          {hasLogo ? (
            <>
              <span className="flex items-center gap-1.5 text-sm font-bold text-neutral-text">
                {logoUploadError ? (
                  <>
                    <Icon name="warning" className="shrink-0 text-base text-red-500" />
                    Логотип не загрузился
                  </>
                ) : logoUploading ? (
                  "Загружаем логотип…"
                ) : (
                  <>
                    <Icon name="check_circle" className="shrink-0 text-base text-emerald-500" />
                    Логотип готов
                  </>
                )}
              </span>
              <span className="mt-0.5 block truncate text-xs text-neutral-text-secondary">
                {logoName ?? "Загружен ранее"}
              </span>
              <span className="mt-1 inline-flex items-center gap-1 text-xs font-bold text-primary">
                <Icon name="swap_horiz" className="text-[13px]" />
                Выбрать другой
              </span>
            </>
          ) : (
            <>
              <span className="block text-sm font-bold text-neutral-text">Нажмите, чтобы выбрать</span>
              <span className="mt-0.5 block text-xs text-neutral-text-secondary">
                Или перетащите файл сюда.
              </span>
              <span className="mt-1.5 block text-[11px] text-gray-400">
                JPG, PNG или WebP, до 2 МБ, квадратом.
              </span>
            </>
          )}
        </span>
      </button>

      {/* «Повторить» под зоной, а не в ней: вся зона — кнопка выбора файла. */}
      <UploadFailed error={logoUploadError} onRetry={retryLogoUpload} align="start" />

      <input
        ref={inputRef}
        type="file"
        accept="image/jpeg,image/png,image/webp"
        className="hidden"
        onChange={(event) => {
          const file = event.target.files?.[0];
          if (file) pickLogo(file);
          // Сброс значения: без него второй выбор того же файла не даёт события.
          event.target.value = "";
        }}
      />

      {/* «Убрать» отменяет выбор файла, а не удаляет загруженный логотип:
          удаление живёт в профиле, где рядом стоит вся карточка. Поэтому
          кнопка появляется только под свежевыбранным файлом. */}
      {logoName ? (
        <button
          type="button"
          onClick={clearLogo}
          className="self-start text-[13px] font-bold text-neutral-text-secondary transition-colors duration-fast ease-out md:hover:text-red-500"
        >
          Убрать выбранный файл
        </button>
      ) : null}

      <Hint icon="info">Логотип можно добавить позже, в профиле.</Hint>
    </div>
  );
}

// ─── 3. О компании ──────────────────────────────────────────────

function AboutStep({ setup }: { setup: SetupController }) {
  const { form, patch } = setup;

  return (
    <div className="flex flex-col gap-2.5">
      <Label htmlFor="setup-company-about">Краткое описание</Label>
      <textarea
        id="setup-company-about"
        rows={5}
        maxLength={ABOUT_MAX}
        value={form.about}
        placeholder="Например: Продаём кухни и корпусную мебель с 2011 года. Свой цех, замер и сборка по городу."
        onChange={(event) => patch({ about: event.target.value })}
        className={`${FIELD} resize-none py-3 leading-relaxed`}
      />
      <Counter value={form.about.length} max={ABOUT_MAX} />
      <Hint icon="lightbulb">Чем занимаетесь, с чего начали, в чём сильны.</Hint>
      <Hint icon="info">Профиль можно дополнить в любое время.</Hint>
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
          Работаем по всей России
        </p>
        <Toggle
          checked={form.isNationwide}
          onChange={(isNationwide) => patch({ isNationwide })}
          label="Работаем по всей России"
        />
      </div>

      <CityPicker
        cities={form.cities}
        allCities={allCities}
        disabled={form.isNationwide}
        limit={MAX_CITIES}
        emptyText="Город не выбран. Добавьте те, куда возите товар."
        onAdd={(city) => patch({ cities: [...form.cities, city] })}
        onRemove={(cityId) => patch({ cities: form.cities.filter((city) => city.id !== cityId) })}
      />
    </div>
  );
}

// ─── 5. Время работы ────────────────────────────────────────────

function HoursStep({ setup }: { setup: SetupController }) {
  const { form, patch, hoursError } = setup;

  function toggleDay(day: number) {
    patch({
      workDays: form.workDays.includes(day)
        ? form.workDays.filter((item) => item !== day)
        : [...form.workDays, day].sort((a, b) => a - b),
    });
  }

  const hasHours = form.workFrom !== "" || form.workTo !== "";

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-2.5">
        <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1.5">
          <p className="text-[13px] font-bold text-gray-700">Дни недели</p>
          <div className="flex items-center gap-2 text-xs">
            {DAY_PRESETS.map((preset) => (
              <button
                key={preset.id}
                type="button"
                onClick={() => patch({ workDays: [...preset.days] })}
                className={`font-bold transition-colors duration-fast ease-out ${
                  preset.id === "clear"
                    ? "text-neutral-text-secondary md:hover:text-neutral-text"
                    : "text-primary md:hover:text-primary-dark"
                }`}
              >
                {preset.label}
              </button>
            ))}
          </div>
        </div>

        {/* Кнопка дня — 44 в высоту: на 320 точках семь кнопок по 30 пикселей
            промахиваются мимо соседа. Ширина растяжимая, чтобы ряд занимал
            строку целиком и не оставлял хвост. */}
        <div className="flex flex-wrap gap-2">
          {DAY_NAMES.map((day, index) => {
            const active = form.workDays.includes(index);
            return (
              <button
                key={day}
                type="button"
                aria-pressed={active}
                onClick={() => toggleDay(index)}
                className={`h-11 min-w-[44px] flex-1 rounded-xl px-3 text-[13px] transition-colors duration-fast ease-out ${
                  active
                    ? "bg-primary font-bold text-white shadow-sm"
                    : "bg-[#f0f2f4] font-medium text-neutral-text-secondary md:hover:bg-primary/10 md:hover:text-primary"
                }`}
              >
                {day}
              </button>
            );
          })}
        </div>
      </div>

      <div className="flex flex-col gap-2.5">
        <p className="text-[13px] font-bold text-gray-700">Рабочие часы</p>
        <div className="flex flex-wrap items-center gap-3">
          <input
            type="time"
            aria-label="Начало рабочего дня"
            value={form.workFrom}
            onChange={(event) => patch({ workFrom: event.target.value })}
            className={`${FIELD} w-36 font-medium tabular-nums`}
          />
          <span className="text-sm font-medium text-gray-500">до</span>
          <input
            type="time"
            aria-label="Конец рабочего дня"
            value={form.workTo}
            onChange={(event) => patch({ workTo: event.target.value })}
            className={`${FIELD} w-36 font-medium tabular-nums`}
          />
          {hasHours ? (
            <button
              type="button"
              onClick={() => patch({ workFrom: "", workTo: "" })}
              className="flex items-center gap-1 text-sm text-gray-400 transition-colors duration-fast ease-out md:hover:text-red-500"
            >
              <Icon name="close" className="text-base" />
              Сбросить
            </button>
          ) : null}
        </div>
        {hoursError ? <FieldError>{hoursError}</FieldError> : null}
      </div>

      <Hint icon="info">Расписание можно изменить в любое время.</Hint>
    </div>
  );
}
