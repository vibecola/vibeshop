import { DASH, num } from "@/lib/format";
import {
  QUALITY_FAIR_FROM,
  QUALITY_GOOD_FROM,
  QUALITY_TONE_LABELS,
  qualityTone,
  type QualityTone,
} from "@/lib/admin-catalog-overview-logic";

/**
 * Балл заполненности числом с точкой тона.
 *
 * Цвет несёт точка, а не текст: число остаётся цветом текста и читается при
 * любом зрении. Слово тона стоит в подсказке и в легенде под таблицей.
 */

export const TONE_COLOR: Record<QualityTone, string> = {
  weak: "var(--color-quality-weak)",
  fair: "var(--color-quality-fair)",
  good: "var(--color-quality-good)",
};

export function QualityBadge({ score }: { score: number | null }) {
  const tone = qualityTone(score);
  if (score === null || tone === null) {
    return <span className="text-neutral-text-secondary">{DASH}</span>;
  }
  return (
    <span
      className="inline-flex items-center gap-1.5 whitespace-nowrap tabular-nums text-neutral-text"
      title={`${QUALITY_TONE_LABELS[tone]}: ${num(Math.round(score))} из 100`}
    >
      <span className="size-2 shrink-0 rounded-full" style={{ background: TONE_COLOR[tone] }} />
      {num(Math.round(score))}
    </span>
  );
}

/** Печатается только под таблицей, где на экране есть хотя бы одна точка. */
export function QualityLegend() {
  const items: { tone: QualityTone; text: string }[] = [
    { tone: "weak", text: `${QUALITY_TONE_LABELS.weak}: меньше ${QUALITY_FAIR_FROM}` },
    { tone: "fair", text: `${QUALITY_TONE_LABELS.fair}: от ${QUALITY_FAIR_FROM} до ${QUALITY_GOOD_FROM}` },
    { tone: "good", text: `${QUALITY_TONE_LABELS.good}: от ${QUALITY_GOOD_FROM}` },
  ];
  return (
    <p className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-neutral-text-secondary">
      <span>Балл из 100.</span>
      {items.map((item) => (
        <span key={item.tone} className="inline-flex items-center gap-1.5">
          <span className="size-2 rounded-full" style={{ background: TONE_COLOR[item.tone] }} />
          {item.text}
        </span>
      ))}
    </p>
  );
}
