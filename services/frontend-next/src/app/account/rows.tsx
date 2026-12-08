"use client";

/**
 * Строки настроек внутри карточки-секции.
 *
 * Раньше каждый факт об учётной записи был отдельной карточкой: значок 40px,
 * заголовок, строка под ним, серое поле со значением и кнопка справа. Пять
 * фактов — пять карточек и два с половиной экрана прокрутки на телефоне.
 * Здесь карточка группирует, а факт занимает одну строку: подпись слева,
 * значение справа, стрелка у того, что открывается.
 *
 * Строка нажимается целиком, а не значок в её углу: на телефоне мимо неё
 * нечем промахнуться, а отдельная кнопка отобрала бы у подписи полосу шириной
 * в палец. Подсветка приходит на касании, а не на отпускании, и рисуется
 * скруглённым прямоугольником с полями — поэтому разделители стоят
 * отдельными полосками, а не границей у строк: граница проходила бы сквозь
 * эту подсветку.
 */

export function Rows({ children }: { children: React.ReactNode }) {
  return <div className="px-2 pb-2 pt-1 md:px-6 md:pb-4 md:pt-2">{children}</div>;
}

export function RowDivider() {
  return <div className="mx-2 h-px bg-gray-100" />;
}

type Props = {
  label: string;
  /** Строка под подписью. Одна мысль, не длиннее строки на 320px. */
  hint?: string;
  /** Значение справа: адрес, логин, точки пароля. */
  value?: React.ReactNode;
  /** Вместо стрелки: переключатель, плашка «Скоро». */
  right?: React.ReactNode;
  /** Есть — строка открывает шторку и получает стрелку. */
  onClick?: () => void;
  /** Значок слева. Есть только у удаления: остальным его даёт шапка секции. */
  icon?: string;
  danger?: boolean;
  /** Приглушить: настройка объявлена, но сейчас недоступна. */
  muted?: boolean;
  /**
   * Переносить подпись, а не обрезать. Для строк, где справа стоят два
   * тумблера: на 320px подписи остаётся полторы сотни пикселей, и «Дизайнер
   * выбрал моё предложение» многоточием не сказать.
   */
  wrap?: boolean;
};

export function SettingRow({
  label,
  hint,
  value,
  right,
  onClick,
  icon,
  danger = false,
  muted = false,
  wrap = false,
}: Props) {
  const base =
    "flex min-h-[56px] w-full items-center gap-3 rounded-xl px-2 py-2.5 text-left transition-colors duration-fast ease-out";

  const inner = (
    <>
      {icon ? (
        <span
          className={`flex size-9 shrink-0 items-center justify-center rounded-lg ${
            danger ? "bg-red-50 text-red-600" : "bg-[#f0f2f4] text-neutral-text-secondary"
          }`}
        >
          <span className="material-symbols-outlined text-[19px]">{icon}</span>
        </span>
      ) : null}

      <span className="min-w-0 flex-1">
        <span
          className={`block text-[15px] font-bold leading-tight ${wrap ? "" : "truncate"} ${
            danger ? "text-red-600" : "text-neutral-text"
          }`}
        >
          {label}
        </span>
        {hint ? (
          <span className="mt-0.5 block text-xs leading-snug text-neutral-text-secondary">
            {hint}
          </span>
        ) : null}
      </span>

      {/* Значение не шире 60% строки: длинный адрес почты иначе выдавливает
          подпись слева, и обрезается многоточием она, а не он. */}
      {value ? (
        <span className="flex min-w-0 max-w-[60%] items-center justify-end">{value}</span>
      ) : null}
      {right}

      {onClick ? (
        <span className="material-symbols-outlined shrink-0 text-xl text-gray-300">
          chevron_right
        </span>
      ) : null}
    </>
  );

  // Приглушённая строка не только бледнеет, но и перестаёт отвечать: иначе
  // второе нажатие по «Удалить аккаунт» задаёт вопрос об удалении дважды.
  const dim = muted ? "pointer-events-none opacity-40" : "";

  if (!onClick) {
    return <div className={`${base} ${dim}`}>{inner}</div>;
  }

  return (
    <button
      type="button"
      onClick={onClick}
      className={`${base} active:bg-gray-100 md:hover:bg-gray-50 ${dim}`}
    >
      {inner}
    </button>
  );
}

/**
 * Полоса-объяснение внутри карточки, под той строкой, к которой относится.
 *
 * Под строкой, а не в шапке секции и не отдельным баннером сверху: в исходной
 * странице один и тот же текст про восстановление пароля стоял дважды, в
 * блоке почты и в блоке логина, в шестидесяти пикселях друг от друга.
 */
export function RowNote({
  tone = "amber",
  children,
}: {
  tone?: "amber" | "gray";
  children: React.ReactNode;
}) {
  const skin =
    tone === "amber"
      ? "border-amber-200 bg-amber-50 text-amber-800"
      : "border-gray-200 bg-gray-50 text-neutral-text-secondary";

  return (
    <div className={`mx-2 mb-2 flex items-start gap-2 rounded-xl border px-3 py-2.5 ${skin}`}>
      {/* `leading-none` обязателен: `text-base` задаёт и высоту строки 24px,
          она перебивает line-height: 1 из общих стилей значков, и значок в
          коробке 24px стоял на 4px ниже первой строки текста. */}
      <span
        className={`material-symbols-outlined mt-px shrink-0 text-base leading-none ${
          tone === "amber" ? "text-amber-600" : "text-gray-400"
        }`}
      >
        {tone === "amber" ? "warning" : "info"}
      </span>
      <p className="text-[13px] leading-snug">{children}</p>
    </div>
  );
}

/** Значение строки: серый текст, обрезаемый многоточием. */
export function RowValue({
  children,
  tone = "muted",
}: {
  children: React.ReactNode;
  tone?: "muted" | "ink";
}) {
  return (
    <span
      className={`truncate text-sm ${
        tone === "ink" ? "text-neutral-text" : "text-neutral-text-secondary"
      }`}
    >
      {children}
    </span>
  );
}
