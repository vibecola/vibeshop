export type CustomSpecs = Partial<Record<"width" | "depth" | "height" | "leadTime", string>>;

const SIZE = /^\d+(?:[.,]\d{1,2})?$/;
const SIZE_ERROR = "Укажите размер больше нуля";
const SECTION = "Характеристики товара";

export const CUSTOM_SPECS = [
  { key: "width", label: "Ширина, см", pattern: SIZE, error: SIZE_ERROR },
  { key: "depth", label: "Глубина, см", pattern: SIZE, error: SIZE_ERROR },
  { key: "height", label: "Высота, см", pattern: SIZE, error: SIZE_ERROR },
  { key: "leadTime", label: "Срок поставки, дней", pattern: /^\d+$/, error: "Укажите число дней больше нуля" },
] as const;

// Описание видно дизайнеру и есть в API всех версий. Характеристики сохраняются
// в конце описания, отдельным блоком, который можно снова открыть в форме.
export function customDescription(description: string, specs?: CustomSpecs): string {
  const rows = CUSTOM_SPECS.flatMap(({ key, label }) => {
    const value = specs?.[key];
    return value ? [`${label}: ${value}`] : [];
  });
  const text = description.trim();
  if (!rows.length) return text;
  const heading = text ? `${text}\n\n${SECTION}` : SECTION;
  return [heading, ...rows].join("\n");
}

export function readCustomDescription(text: string): { description: string; specs?: CustomSpecs } {
  const lines = text.split("\n");
  const heading = lines.lastIndexOf(SECTION);
  if (heading < 0 || heading === lines.length - 1 || (heading > 0 && lines[heading - 1] !== "")) {
    return { description: text };
  }
  const specs: CustomSpecs = {};
  for (const line of lines.slice(heading + 1)) {
    const separator = line.indexOf(": ");
    const field = CUSTOM_SPECS.find(({ label }) => label === line.slice(0, separator));
    const value = line.slice(separator + 2);
    if (!field || specs[field.key] || !field.pattern.test(value)) return { description: text };
    specs[field.key] = value;
  }
  return { description: lines.slice(0, Math.max(0, heading - 1)).join("\n"), specs };
}
