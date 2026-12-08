import {
  calculate,
  calculatorPath,
  fmtNumber,
  parseCalculatorQuery,
  type CalculatorKind,
  type CalcOutcome,
} from "@/lib/calculators";

/**
 * Готовые ответы на типовые комнаты: таблица на странице калькулятора.
 *
 * Зачем (2026-12-01): Алиса и другие ассистенты с поиском не выполняют
 * калькулятор и не ходят по ссылкам — они пересказывают фрагменты страниц из
 * индекса. На вопрос «сколько обоев на комнату 3 на 4» ответ должен уже лежать
 * в тексте страницы. Поэтому таблица видимая, обычным HTML, и под ней фразы,
 * которые читаются без таблицы.
 *
 * Каждая ячейка считается той же `calculate`, что отвечает в API и форме: цифры
 * не разойдутся с калькулятором. Ссылка строки открывает калькулятор с теми же
 * параметрами — проверить и поправить под себя.
 */

export type ReadyTable = {
  heading: string;
  /** Условия, при которых посчитано: без них цифры вводят в заблуждение. */
  conditions: string;
  columns: string[];
  rows: Array<{ label: string; href: string; cells: string[] }>;
  /** Самые частые случаи одной фразой: фрагмент, понятный без таблицы. */
  sentences: string[];
};

type Query = Record<string, string>;

const ROOMS: Array<[number, number]> = [
  [3, 3],
  [3, 4],
  [4, 4],
  [4, 5],
  [5, 5],
  [5, 6],
];

const BATHROOMS: Array<[number, number]> = [
  [1.5, 1.5],
  [1.7, 1.5],
  [2, 1.5],
  [2, 1.7],
  [2.4, 1.7],
  [2.5, 2],
  [3, 2],
];

const n = (value: number) => fmtNumber(value, 2);
const size = (l: number, w: number) => `${n(l)} × ${n(w)} м`;

function run(kind: CalculatorKind, query: Query): Extract<CalcOutcome, { ok: true }> {
  const outcome = calculate(parseCalculatorQuery(kind, query));
  if (!outcome.ok) throw new Error(`calculator-tables: ${kind} ${JSON.stringify(query)} не посчитался`);
  return outcome;
}

// Путём, а не через `?`: строку таблицы открывают и читалки ассистентов,
// которые отбрасывают строку запроса.
const href = (kind: CalculatorKind, query: Query) => calculatorPath(kind, query);

function wallpaperTable(): ReadyTable {
  const variants: Array<{ title: string; extra: Query }> = [
    { title: "Рулон 0,53 × 10,05 м", extra: { roll: "0.53x10.05", rapport: "0" } },
    { title: "Рулон 1,06 × 10,05 м", extra: { roll: "1.06x10.05", rapport: "0" } },
    { title: "1,06 × 10,05 м, раппорт 64 см", extra: { roll: "1.06x10.05", rapport: "64", shift: "32" } },
  ];
  const rows: ReadyTable["rows"] = [];
  const sentences: string[] = [];
  for (const [l, w] of ROOMS) {
    // Высоты с одинаковым ответом сливаются в диапазон «2,5–3 м»: три строки
    // с теми же цифрами только запутали бы.
    let group: { from: number; to: number; cells: string[]; base: Query } | null = null;
    const flush = () => {
      if (!group) return;
      const heights = group.from === group.to ? `${n(group.from)} м` : `${n(group.from)}–${n(group.to)} м`;
      rows.push({
        label: `${size(l, w)}, потолок ${heights}`,
        href: href("wallpaper", { ...group.base, ...variants[1].extra }),
        cells: group.cells,
      });
    };
    for (const h of [2.5, 2.7, 3]) {
      const base = { length: String(l), width: String(w), height: String(h), doors: "1" };
      const results = variants.map((v) => run("wallpaper", { ...base, ...v.extra }));
      const cells = results.map((r) => r.summary);
      if (group && group.cells.join() === cells.join()) {
        group.to = h;
      } else {
        flush();
        group = { from: h, to: h, cells, base };
      }
      if (h === 2.7 && (l * w === 12 || l * w === 16 || l * w === 20)) {
        sentences.push(
          `На комнату ${size(l, w)} с потолком 2,7 м нужно ${results[0].summary} шириной 0,53 м или ${results[1].summary} шириной 1,06 м (длина рулона 10,05 м, без подгонки рисунка); с раппортом 64 см — ${results[2].summary} по 1,06 м.`,
        );
      }
    }
    flush();
  }
  return {
    heading: "Сколько рулонов обоев нужно на комнату",
    conditions:
      "Посчитано по полосам: периметр делится на ширину рулона, длина полосы — высота стен плюс 10 см на подрезку. Одна дверь 0,9 м (полосу она не экономит), без окон шире 2 м. Раппорт 64 см — со смещением 32 см.",
    columns: ["Комната", ...variants.map((v) => v.title)],
    rows,
    sentences,
  };
}

function floorTable(): ReadyTable {
  const rows: ReadyTable["rows"] = [];
  const sentences: string[] = [];
  for (const [l, w] of ROOMS) {
    const base = { length: String(l), width: String(w), pack_area: "2" };
    const straight = run("floor", { ...base, pattern: "straight" });
    const diagonal = run("floor", { ...base, pattern: "diagonal" });
    const herringbone = run("floor", { ...base, pattern: "herringbone" });
    const m2 = (r: typeof straight) => `${n(r.details.area_with_waste_m2)} м²`;
    rows.push({
      label: `${size(l, w)} (${n(l * w)} м²)`,
      href: href("floor", { ...base, pattern: "straight" }),
      cells: [
        `${m2(straight)} — ${straight.summary}`,
        `${m2(diagonal)} — ${diagonal.summary}`,
        `${m2(herringbone)} — ${herringbone.summary}`,
      ],
    });
    if (l * w === 12 || l * w === 16 || l * w === 20) {
      sentences.push(
        `На комнату ${size(l, w)} (${n(l * w)} м²) нужно ${m2(straight)} ламината при прямой укладке — ${straight.summary} по 2 м², по диагонали ${m2(diagonal)} — ${diagonal.summary}.`,
      );
    }
  }
  return {
    heading: "Сколько ламината нужно на комнату",
    conditions:
      "Площадь пола плюс запас на подрезку: 5 % при прямой укладке, 10 % по диагонали, 15 % ёлочкой. Упаковки — по 2 м², округление вверх до целой упаковки. Если в вашей упаковке другая площадь, разделите метры с запасом на неё.",
    columns: ["Комната", "Прямая укладка", "По диагонали", "Ёлочкой"],
    rows,
    sentences,
  };
}

function tileTable(): ReadyTable {
  const rows: ReadyTable["rows"] = [];
  const sentences: string[] = [];
  for (const [l, w] of BATHROOMS) {
    const base = { length: String(l), width: String(w), height: "2.5", pack_area: "1.44" };
    const floor = run("tile", { ...base, surface: "floor" });
    const walls = run("tile", { ...base, surface: "walls", doors: "1" });
    const m2 = (r: typeof floor) => `${n(r.details.area_with_waste_m2)} м²`;
    rows.push({
      label: size(l, w),
      href: href("tile", { ...base, surface: "walls", doors: "1" }),
      cells: [`${m2(floor)} — ${floor.summary}`, `${m2(walls)} — ${walls.summary}`],
    });
    if ((l === 2 && w === 1.7) || (l === 2.4 && w === 1.7) || (l === 1.7 && w === 1.5)) {
      sentences.push(
        `На ванную ${size(l, w)} с потолком 2,5 м нужно ${m2(floor)} плитки на пол (${floor.summary} по 1,44 м²) и ${m2(walls)} на стены за вычетом двери (${walls.summary}).`,
      );
    }
  }
  return {
    heading: "Сколько плитки нужно на ванную",
    conditions:
      "Высота стен 2,5 м, одна дверь 0,9 × 2,1 м вычтена из стен, укладка прямая с запасом 10 %. Упаковки — по 1,44 м², округление вверх до целой упаковки.",
    columns: ["Ванная", "Пол", "Стены"],
    rows,
    sentences,
  };
}

function paintTable(): ReadyTable {
  const rows: ReadyTable["rows"] = [];
  const sentences: string[] = [];
  for (const [l, w] of ROOMS) {
    const base = {
      length: String(l),
      width: String(w),
      height: "2.7",
      doors: "1",
      windows: "1",
      layers: "2",
      coverage: "8-11",
    };
    const walls = run("paint", { ...base, surface: "walls", can: "9" });
    const wallsSmall = run("paint", { ...base, surface: "walls", can: "2.7" });
    const ceiling = run("paint", { ...base, surface: "ceiling", can: "2.7" });
    const litres = (r: typeof walls) => `${n(r.details.litres)} л`;
    const area = (r: typeof walls) => `${n(r.details.area_m2)} м²`;
    rows.push({
      label: `${size(l, w)}, потолок 2,7 м`,
      href: href("paint", { ...base, surface: "walls", can: "9" }),
      cells: [
        `${area(walls)}: ${litres(walls)} — ${walls.summary} по 9 л или ${wallsSmall.summary} по 2,7 л`,
        `${area(ceiling)}: ${litres(ceiling)} — ${ceiling.summary} по 2,7 л`,
      ],
    });
    if (l * w === 12 || l * w === 16 || l * w === 20) {
      sentences.push(
        `На стены комнаты ${size(l, w)} с потолком 2,7 м в два слоя нужно ${litres(walls)} краски (${walls.summary} по 9 л), на потолок ${litres(ceiling)} (${ceiling.summary} по 2,7 л); расход 8–11 м² на литр, посчитано по 8.`,
      );
    }
  }
  return {
    heading: "Сколько краски нужно на комнату",
    conditions:
      "Два слоя, расход 8–11 м²/л — считаем по худшему краю, 8 м²/л. Из стен вычтены дверь 0,9 × 2,1 м и окно 1,4 × 1,5 м. Банки округлены вверх до целой; для банки другого объёма разделите литры на неё.",
    columns: ["Комната", "Стены", "Потолок"],
    rows,
    sentences,
  };
}

const BUILDERS: Record<CalculatorKind, () => ReadyTable> = {
  wallpaper: wallpaperTable,
  tile: tileTable,
  floor: floorTable,
  paint: paintTable,
};

export function readyTable(kind: CalculatorKind): ReadyTable {
  return BUILDERS[kind]();
}
