"use client";

/**
 * Анатомия карточки-настройки в кабинете: сама карточка, её шапка, тело,
 * переключатель и класс поля ввода.
 *
 * Жила в `components/company-profile/ui.tsx`, пока экран с настройками был
 * один. Со вторым — `/account` — выбор стал такой: либо аккаунт импортирует
 * файл с чужим именем, либо заводит вторую копию тех же восьми утилит
 * Tailwind. Оба варианта расходятся на первой же правке отступа, поэтому
 * общая часть переехала сюда.
 *
 * С третьим экраном — профилем специалиста — сюда доехало и остальное из того
 * файла: счётчики, карточка-переключатель, пунктирная кнопка «Добавить» и
 * строка-карточка списка. Профиль компании и профиль специалиста заполняют
 * разное, но выглядят одним кабинетом, и две копии этой мелочи означали бы
 * два ответа на вопрос «как выглядит счётчик» уже через одну правку.
 * `company-profile/ui.tsx` остался реэкспортом — импорты его файлов из-за
 * переезда не менялись.
 */

import { Icon, type IconName } from "@/components/icons";

/**
 * Поля ввода в кабинете выглядят одинаково — класс один на всех.
 *
 * Высота на телефоне 46px против 42 в вебе: это нижняя граница уверенного
 * попадания пальцем, и она же держит крупными цифры времени работы. Выше md
 * поле остаётся прежним — там курсор, и лишние четыре пикселя раздувают
 * форму из шести секций.
 */
export const FIELD =
  "block min-h-[46px] w-full rounded-lg border-none bg-[#f0f2f4] px-4 py-2.5 text-[15px] text-gray-900 transition-all placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary md:min-h-0 md:text-sm";

export function Section({
  children,
  className = "",
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <section
      className={`rounded-xl border border-gray-100 bg-white shadow-sm ${className}`}
    >
      {children}
    </section>
  );
}

/**
 * Оттенок значка секции. Смысл у цвета один на весь кабинет: синий — то, что
 * компания про себя рассказывает, зелёный — связь, янтарный — время,
 * красный — то, что нельзя отменить.
 */
const TONES = {
  blue: "border-blue-100 bg-blue-50 text-primary",
  green: "border-emerald-100 bg-emerald-50 text-emerald-600",
  amber: "border-amber-100 bg-amber-50 text-amber-600",
  red: "border-red-100 bg-red-50 text-red-500",
} as const;

export type SectionTone = keyof typeof TONES;

/**
 * Шапка секции: значок, заголовок, строка под ним и место справа под счётчик
 * или кнопку.
 *
 * Полосы-разделителя под шапкой больше нет. На телефоне карточка и есть
 * группировка, а внутренняя полоса во всю ширину читалась как две карточки,
 * слипшиеся по ошибке.
 */
export function SectionHead({
  icon,
  glyph,
  tone = "blue",
  title,
  sub,
  right,
}: {
  /** Имя лигатуры шрифта. Старый путь: у новых секций — `glyph`. */
  icon?: string;
  /**
   * Значок инлайновым SVG (`<Icon name="…" />`). Задан — лигатура не
   * рисуется: шрифт подключён сабсетом, и имени, которого в нём нет, он не
   * нарисует, а выведет словом.
   */
  glyph?: React.ReactNode;
  tone?: SectionTone;
  title: string;
  sub?: string;
  right?: React.ReactNode;
}) {
  return (
    <div className="flex items-start gap-2.5 px-4 pt-4 md:gap-3 md:px-8 md:pt-6">
      <div
        className={`flex size-10 shrink-0 items-center justify-center rounded-lg border ${TONES[tone]}`}
      >
        {glyph ?? <span className="material-symbols-outlined text-[21px]">{icon}</span>}
      </div>
      <div className="min-w-0 flex-1">
        <h2 className="text-[17px] font-bold leading-tight tracking-[-0.01em] text-neutral-text md:text-lg">
          {title}
        </h2>
        {sub ? (
          <p className="mt-0.5 text-[13px] leading-snug text-neutral-text-secondary md:text-sm">
            {sub}
          </p>
        ) : null}
      </div>
      {right ? <div className="shrink-0 pt-0.5">{right}</div> : null}
    </div>
  );
}

/** Тело секции под шапкой. Отступы в одном месте — иначе их шесть. */
export function SectionBody({
  children,
  className = "",
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={`px-4 pb-4 pt-3 md:px-8 md:pb-7 md:pt-5 ${className}`}>{children}</div>
  );
}

export function Toggle({
  checked,
  onChange,
  label,
  disabled = false,
  color = "primary",
}: {
  checked: boolean;
  onChange: (value: boolean) => void;
  label: string;
  disabled?: boolean;
  color?: "green" | "primary";
}) {
  return (
    <label className="relative inline-flex shrink-0 cursor-pointer items-center">
      <input
        type="checkbox"
        className="peer sr-only"
        checked={checked}
        disabled={disabled}
        aria-label={label}
        onChange={(event) => onChange(event.target.checked)}
      />
      <div
        className={`h-6 w-11 rounded-full bg-gray-200 transition-all duration-slow after:absolute after:left-[2px] after:top-[2px] after:size-5 after:rounded-full after:border after:border-gray-300 after:bg-white after:transition-all after:duration-slow after:content-[''] peer-checked:after:translate-x-full peer-checked:after:border-white peer-focus:outline-none peer-focus:ring-2 peer-focus:ring-primary/50 ${
          color === "green" ? "peer-checked:bg-emerald-500" : "peer-checked:bg-primary"
        }`}
      />
    </label>
  );
}

/** Счётчик в углу шапки: «3 / 10». */
export function SectionCount({ value, max }: { value: number; max: number }) {
  return (
    <span className="text-xs font-bold tabular-nums text-gray-400">
      {value} / {max}
    </span>
  );
}

/**
 * Переключатель с подписью и объяснением слева — «Видимость профиля» и
 * «Письма о новых заказах».
 *
 * Одна строка: значок, что происходит сейчас, тумблер. Подписи «Опубликован»
 * рядом с тумблером больше нет — состояние говорит сам заголовок, цвет значка
 * и цвет тумблера, а четвёртым словом об одном и том же на 320px не остаётся
 * места ни для чего другого.
 *
 * `readOnlyLabel` превращает карточку в табличку: тумблер сменяется словом, и
 * нажать нечего. Так админка показывает публикацию профиля специалиста —
 * `SpecialistUpdate` её не принимает, ей распоряжается сам человек. Отдельной
 * карточкой это было бы второй правдой об одном и том же состоянии: разъехались
 * бы они на первой же правке отступа.
 *
 * Значок — инлайновый SVG, не лигатура шрифта: шрифт подключён сабсетом, и
 * имя, которого в сабсете нет («gpp_maybe» у непроверенного специалиста),
 * выходило на экран словом. Проп называется `offIcon`, а не `iconOff`: имена
 * в карту контуров собирает генератор по ключам, оканчивающимся на `Icon`.
 */
export function ToggleSection({
  checked,
  onChange,
  title,
  icon,
  offIcon,
  hint,
  readOnlyLabel,
}: {
  checked: boolean;
  onChange?: (value: boolean) => void;
  title: string;
  icon: IconName;
  offIcon: IconName;
  hint: string;
  /** Задан — карточка только показывает состояние этим словом. */
  readOnlyLabel?: string;
}) {
  return (
    <Section className="p-3.5 md:p-8">
      <div className="flex items-center gap-3">
        <div
          className={`flex size-10 shrink-0 items-center justify-center rounded-lg border ${
            checked ? "border-emerald-100 bg-emerald-50" : "border-gray-200 bg-gray-50"
          }`}
        >
          <Icon
            name={checked ? icon : offIcon}
            className={`text-[22px] ${checked ? "text-emerald-600" : "text-gray-400"}`}
          />
        </div>
        <div className="min-w-0 flex-1">
          <h2 className="text-[15px] font-bold leading-tight text-neutral-text md:text-base">
            {title}
          </h2>
          <p className="mt-0.5 text-[13px] leading-snug text-neutral-text-secondary md:text-sm">
            {hint}
          </p>
        </div>
        {readOnlyLabel ? (
          <span
            className={`shrink-0 rounded-full border px-2.5 py-1 text-xs font-bold ${
              checked
                ? "border-emerald-100 bg-emerald-50 text-emerald-700"
                : "border-gray-200 bg-gray-50 text-gray-500"
            }`}
          >
            {readOnlyLabel}
          </span>
        ) : (
          <Toggle
            checked={checked}
            onChange={onChange ?? (() => undefined)}
            label={title}
            color="green"
          />
        )}
      </div>
    </Section>
  );
}

/** Счётчик символов под полем. */
export function Counter({ value, max }: { value: number; max: number }) {
  return (
    <div className="mt-1.5 flex justify-end">
      <span
        className={`text-xs font-medium tabular-nums ${
          value > max ? "text-red-500" : "text-gray-400"
        }`}
      >
        {value} / {max}
      </span>
    </div>
  );
}

/**
 * Строка-карточка, открывающая шторку: точка продаж и телефон.
 *
 * Нажимается вся строка, а не значок карандаша в углу: на телефоне в неё и так
 * нечем попасть мимо, а отдельная кнопка правки отбирала бы у подписи полосу
 * шириной в палец. Отклик на нажатие — сжатие: подтверждение приходит на
 * касании, а не на отпускании.
 */
export function ListRow({
  icon,
  tone = "gray",
  onClick,
  label,
  children,
}: {
  icon: string;
  tone?: "gray" | "green";
  onClick: () => void;
  /** Что откроется: читается только с экрана диктора. */
  label: string;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={label}
      className="flex w-full items-start gap-2.5 rounded-xl border border-gray-200 bg-white p-3 text-left transition-[scale,border-color] duration-fast ease-out active:scale-[0.985] md:hover:border-gray-300"
    >
      <div
        className={`flex size-9 shrink-0 items-center justify-center rounded-lg ${
          tone === "green" ? "bg-emerald-50 text-emerald-600" : "bg-[#f0f2f4] text-neutral-text-secondary"
        }`}
      >
        <span className="material-symbols-outlined text-[19px]">{icon}</span>
      </div>
      <div className="min-w-0 flex-1">{children}</div>
      <span className="material-symbols-outlined mt-1.5 shrink-0 text-xl text-gray-300">
        chevron_right
      </span>
    </button>
  );
}

/** Строка «к чему привязано» под названием в `ListRow`. */
export function RowMeta({
  icon,
  text,
  className = "text-gray-400",
}: {
  icon: string;
  text: string;
  className?: string;
}) {
  // `span`, а не `p`: строка живёт внутри `ListRow`, а это кнопка, и блочный
  // элемент в ней невалиден.
  return (
    <span className={`mt-1.5 flex items-center gap-1 text-xs leading-snug ${className}`}>
      <span className="material-symbols-outlined shrink-0 text-[14px]">{icon}</span>
      <span className="min-w-0 truncate">{text}</span>
    </span>
  );
}

/**
 * Пунктирная кнопка «Добавить …» во всю ширину под списком.
 *
 * Во всю ширину, а не в углу шапки: на телефоне добавляют, дочитав список до
 * конца, и кнопка обязана стоять там, где список кончился.
 */
export function AddButton({
  onClick,
  disabled,
  children,
}: {
  onClick: () => void;
  disabled?: boolean;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className="flex h-12 w-full items-center justify-center gap-2 rounded-xl border border-dashed border-gray-300 bg-white text-[15px] font-bold text-primary transition-[scale,background-color] duration-fast ease-out active:scale-[0.985] disabled:cursor-not-allowed disabled:border-gray-200 disabled:text-gray-400 md:hover:bg-primary/5"
    >
      <span className="material-symbols-outlined text-xl">add</span>
      {children}
    </button>
  );
}
