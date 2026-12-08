"use client";

import { Icon, type IconName } from "@/components/icons";
import { isIconName } from "@/components/icons/Icon";

/**
 * Пустое состояние и ошибка загрузки — одни на экраны админки.
 *
 * До этого они рисовались двумя стилями: пунктирная рамка у заказов, журнала
 * и справочников, сплошная карточка с тенью у компаний и товаров; у
 * характеристик ошибка была без «Повторить», у реиндекса вместо скелетона
 * стояла строка «Загружаем состояние». Здесь одна рамка (пунктир: это место,
 * где содержимого нет) и у ошибки всегда есть кнопка повтора.
 */
export function AdminEmpty({
  icon = "inbox",
  title,
  text,
  action,
}: {
  /** Имя из карты SVG; чужое имя рисуется лигатурой шрифта, как раньше у справочников. */
  icon?: IconName | string;
  title: string;
  text?: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-neutral-border bg-white px-8 py-14 text-center">
      {isIconName(icon) ? (
        <Icon name={icon} className="text-[40px] text-neutral-text-secondary" />
      ) : (
        <span className="material-symbols-outlined text-[40px] text-neutral-text-secondary">{icon}</span>
      )}
      <p className="text-base font-bold text-neutral-text">{title}</p>
      {text ? <p className="max-w-md text-sm text-neutral-text-secondary">{text}</p> : null}
      {action ? <div className="mt-2">{action}</div> : null}
    </div>
  );
}

export function AdminError({
  text = "Не удалось загрузить.",
  onRetry,
}: {
  text?: string;
  onRetry: () => void;
}) {
  return (
    <div className="flex flex-col items-center gap-3 rounded-xl border border-dashed border-neutral-border bg-white px-8 py-14 text-center">
      <Icon name="cloud_off" className="text-[34px] text-neutral-text-secondary" />
      <p className="text-sm font-medium text-neutral-text">{text}</p>
      <button
        type="button"
        onClick={onRetry}
        className="inline-flex h-10 items-center gap-2 rounded-lg border border-neutral-border bg-white px-4 text-sm font-bold text-neutral-text shadow-sm transition-colors hover:bg-gray-50"
      >
        <Icon name="refresh" className="text-[19px]" />
        Повторить
      </button>
    </div>
  );
}

/** Скелетон списка: несколько строк-заглушек на время первой загрузки. */
export function AdminSkeleton({ rows = 4, height = "h-14" }: { rows?: number; height?: string }) {
  return (
    <div className="flex flex-col gap-2.5" aria-hidden="true">
      {Array.from({ length: rows }, (_, index) => (
        <div
          key={index}
          className={`${height} animate-pulse rounded-xl border border-neutral-border bg-white`}
        />
      ))}
    </div>
  );
}
