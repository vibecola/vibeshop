"use client";

/**
 * Кнопка в подвале шторки: во всю ширину и высотой 48px.
 *
 * Во всю ширину, потому что действие в шторке одно. Закрывают её крестик и
 * жест вниз, а вторая кнопка «Отмена» рядом читалась бы как равный по весу
 * выбор. 48px — та же высота, что у пунктирной «Добавить …» в профиле, и та
 * же, что у остальных кнопок кабинета на телефоне.
 *
 * Отклик на нажатие — сжатие: подтверждение приходит на касании, а не на
 * отпускании.
 */
export function SheetButton({
  onClick,
  busy,
  disabled = false,
  icon,
  danger = false,
  children,
}: {
  onClick: () => void;
  busy: boolean;
  disabled?: boolean;
  icon: string;
  danger?: boolean;
  children: React.ReactNode;
}) {
  const skin = danger
    ? "bg-error-text md:hover:bg-red-700"
    : "bg-primary md:hover:bg-primary-dark";

  return (
    <button
      type="button"
      onClick={onClick}
      disabled={busy || disabled}
      className={`flex h-12 w-full items-center justify-center gap-2 rounded-xl text-[15px] font-bold text-white shadow-sm transition-[scale,background-color] duration-fast ease-out active:scale-[0.98] disabled:pointer-events-none disabled:opacity-50 ${skin}`}
    >
      <span className={`material-symbols-outlined text-xl ${busy ? "animate-spin" : ""}`}>
        {busy ? "progress_activity" : icon}
      </span>
      {children}
    </button>
  );
}
