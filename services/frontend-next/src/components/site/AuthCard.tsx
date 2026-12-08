import { Icon, type IconName } from "@/components/icons";

/**
 * Карточка страниц восстановления пароля: значок, заголовок, пояснение и тело.
 *
 * Одна на `/forgot-password` и `/recover-password/{token}` — в Jinja шапка была
 * написана дважды и различалась ровно двумя строками текста. У входа карточка
 * своя: вместо шапки там две вкладки, и сводить их в одну рамку значило бы
 * заводить внутри неё развилку «а если вкладки».
 *
 * Отступы на телефоне меньше, чем в оригинале (`p-8` со всех сторон): 32px
 * слева и справа на экране в 360px — это пятая часть ширины, отданная воздуху,
 * а вертикальные 32px как раз тот запас, из-за которого форма переставала
 * помещаться целиком.
 */
export function AuthCard({
  icon,
  title,
  lead,
  children,
}: {
  icon: IconName;
  title: string;
  lead: string;
  children: React.ReactNode;
}) {
  return (
    <div className="overflow-hidden rounded-xl border border-neutral-border bg-neutral-surface shadow-xl dark:border-gray-700 dark:bg-[#1a2632]">
      <div className="border-b border-neutral-border px-5 pt-7 pb-5 sm:px-8 sm:pt-9 sm:pb-6 dark:border-gray-700">
        <div className="mb-1 flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-lg border border-blue-100 bg-blue-50 dark:border-blue-900/50 dark:bg-blue-950/40">
            <Icon name={icon} className="text-[22px] text-primary" />
          </div>
          <h1 className="text-2xl leading-tight font-black tracking-[-0.02em] text-neutral-text dark:text-white">
            {title}
          </h1>
        </div>
        <p className="mt-3 text-sm text-neutral-text-secondary dark:text-gray-400">{lead}</p>
      </div>

      <div className="p-5 sm:p-8">{children}</div>
    </div>
  );
}
