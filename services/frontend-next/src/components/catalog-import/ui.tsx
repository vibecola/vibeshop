"use client";

/**
 * Мелкие блоки мастера импорта: полоса прогресса, счётчик, карточка «что
 * изменится» и две кнопки.
 *
 * Пилюля статуса отсюда убрана вместе с админским экраном задач (NEC-544):
 * пульт говорит о состоянии задачи строкой, а не цветным ярлыком, и оставленная
 * без вызова пилюля рано или поздно стала бы вторым способом сказать то же
 * самое. Понадобится — восстанавливается из истории одним `git show`.
 *
 * В db-load.js это были функции, склеивающие строки HTML (`progressBar`,
 * `miniStat`, `impactCard`, `statusPill`, `btnPrimary`, `btnSecondary`) — вместе
 * с ручным экранированием каждой подстановки. Здесь экранирование делает JSX, и
 * `escapeHtml` с `escapeAttr` не нужны вовсе: в подписи попадают имена файлов и
 * тексты ошибок сервера, то есть чужой ввод.
 */

import { Icon, type IconName } from "@/components/icons/Icon";
import { formatNumber } from "@/lib/catalog-import";

type Tone = "primary" | "violet" | "rose";

export function ProgressBar({
  value,
  tone = "primary",
  indeterminate = false,
}: {
  value: number;
  tone?: Tone;
  indeterminate?: boolean;
}) {
  if (indeterminate) {
    return (
      <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100">
        <div className="progress-shimmer h-full w-full rounded-full" />
      </div>
    );
  }
  const toneCls =
    tone === "violet" ? "bg-violet-500" : tone === "rose" ? "bg-rose-500" : "bg-primary";
  return (
    <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100">
      <div
        className={`h-full rounded-full transition-all duration-drift ${toneCls}`}
        style={{ width: `${value}%` }}
      />
    </div>
  );
}

const STAT_COLORS: Record<string, string> = {
  emerald: "text-emerald-700",
  primary: "text-primary",
  rose: "text-rose-600",
  slate: "text-slate-700",
};

export function MiniStat({
  label,
  value,
  accent,
}: {
  label: string;
  value: number | string | null;
  accent: keyof typeof STAT_COLORS;
}) {
  const display = typeof value === "string" ? value : formatNumber(value ?? 0);
  return (
    <div className="rounded-lg border border-neutral-border bg-white px-3 py-2">
      <p className="text-[10px] font-bold uppercase tracking-wider text-neutral-text-secondary">
        {label}
      </p>
      <p className={`text-lg font-bold tabular-nums ${STAT_COLORS[accent] ?? "text-neutral-text"}`}>
        {display}
      </p>
    </div>
  );
}

const IMPACT_TONES = {
  emerald: {
    box: "bg-emerald-50 border-emerald-200",
    icon: "bg-emerald-500 text-white",
    value: "text-emerald-700",
  },
  primary: {
    box: "bg-primary/5 border-primary/20",
    icon: "bg-primary text-white",
    value: "text-primary",
  },
  rose: {
    box: "bg-rose-50 border-rose-200",
    icon: "bg-rose-500 text-white",
    value: "text-rose-700",
  },
  slate: {
    box: "bg-slate-50 border-neutral-border",
    icon: "bg-slate-300 text-white",
    value: "text-slate-500",
  },
} as const;

export function ImpactCard({
  icon,
  tone,
  label,
  value,
  subtitle,
  dim = false,
}: {
  icon: IconName;
  tone: keyof typeof IMPACT_TONES;
  label: string;
  value: number | string;
  subtitle: string;
  dim?: boolean;
}) {
  const tones = IMPACT_TONES[tone];
  const display = typeof value === "string" ? value : formatNumber(value);
  return (
    <div className={`rounded-xl border ${tones.box} px-4 py-4 ${dim ? "opacity-70" : ""}`}>
      <div className="flex items-center gap-2">
        <div className={`flex size-8 items-center justify-center rounded-lg ${tones.icon}`}>
          <Icon name={icon} className="text-[18px]" />
        </div>
        <p className="text-xs font-bold uppercase tracking-wide text-neutral-text-secondary">
          {label}
        </p>
      </div>
      <p className={`mt-2 text-3xl font-bold tabular-nums ${tones.value}`}>{display}</p>
      <p className="mt-0.5 text-xs text-neutral-text-secondary">{subtitle}</p>
    </div>
  );
}

export function BtnPrimary({
  label,
  icon,
  disabled,
  onClick,
}: {
  label: string;
  icon?: IconName;
  disabled?: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onClick}
      className="inline-flex h-10 items-center justify-center gap-2 rounded-lg bg-primary px-4 text-sm font-bold text-white shadow-sm transition-all hover:bg-primary-dark active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-50"
    >
      {icon ? <Icon name={icon} className="text-xl" /> : null}
      <span>{label}</span>
    </button>
  );
}

export function BtnSecondary({
  label,
  icon,
  tone,
  onClick,
}: {
  label: string;
  icon?: IconName;
  tone?: "danger";
  onClick: () => void;
}) {
  const toneCls =
    tone === "danger"
      ? "text-rose-600 border-rose-200 hover:bg-rose-50"
      : "text-neutral-text border-neutral-border hover:bg-gray-50";
  return (
    <button
      type="button"
      onClick={onClick}
      className={`inline-flex h-10 items-center justify-center gap-2 rounded-lg border bg-white px-4 text-sm font-bold shadow-sm transition-all active:scale-[0.98] ${toneCls}`}
    >
      {icon ? <Icon name={icon} className="text-xl" /> : null}
      <span>{label}</span>
    </button>
  );
}
