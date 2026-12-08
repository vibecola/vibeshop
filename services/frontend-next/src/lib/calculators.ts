/**
 * Калькуляторы материалов: обои, плитка, пол (ламинат, кварцвинил, паркет),
 * краска. Порт расчёта из мобильного приложения ERA.
 *
 * ИСТОЧНИК ПРАВДЫ — ПРИЛОЖЕНИЕ. Здесь построчно перенесены
 * `era/lib/features/calculators/domain/utils/`: `rounding.dart`,
 * `calculation_formatting.dart`, `wallpaper_calculator.dart`,
 * `sheet_material_calculator.dart`, `paint_calculator.dart`,
 * `material_area_estimator.dart`. Две копии формул расходятся молча, поэтому
 * обе стороны гоняют одни и те же примеры: `tests/fixtures/calculator-vectors.json`
 * здесь и `test/features/calculators/domain/web_calculator_vectors.json` в
 * приложении — один и тот же файл. Ожидания в нём пишет Dart
 * (`UPDATE_WEB_VECTORS=1 flutter test …/web_calculator_vectors_test.dart`), этот
 * порт обязан их повторить (`npm run test:calculators`). Поправили формулу в
 * приложении — перегенерировали файл, скопировали сюда, тест покажет, что
 * портировать.
 *
 * Строки разбивки («Как посчитано») совпадают с приложением дословно: тест
 * сравнивает их, и человек, перешедший с сайта в приложение, видит тот же
 * расчёт. Примечания (`notes`) свои: в приложении они говорят о карточке
 * товара, а на сайте товара нет, размеры вводит человек.
 *
 * Файл без импортов намеренно: его читают `node --test` (снятие типов Node, без
 * сборщика) и страница, и API для ИИ-агентов, и все три разбирают параметры
 * одной функцией `parseCalculatorQuery`.
 */

// ─── Округление ─────────────────────────────────────────────────────────────

/**
 * Округление вверх, которое не считает шум двоичной дроби недостачей.
 * 7 × 1,05 ÷ 1,47 = 5.000000000000001, и голый `Math.ceil` покупал шестую
 * упаковку. Допуск относительный — `rounding.dart`.
 */
export function ceilOf(value: number, tolerance = 1e-9): number {
  return Math.ceil(value - tolerance * scale(value));
}

/** Округление вниз с тем же допуском: 6,6 ÷ 2,2 = 2.9999999999999996 — это три. */
export function floorOf(value: number, tolerance = 1e-9): number {
  return Math.floor(value + tolerance * scale(value));
}

function scale(value: number): number {
  return Math.abs(value) > 1 ? Math.abs(value) : 1;
}

// ─── Формат чисел (CalcFormat) ──────────────────────────────────────────────

/** `18.7` → `18,7`; `19.0` → `19`. Десятичная запятая, без хвостовых нулей. */
export function fmtNumber(value: number, decimals = 2): string {
  if (!Number.isFinite(value)) return "—";
  let text = value.toFixed(decimals);
  if (text.includes(".")) {
    text = text.replace(/0+$/, "").replace(/\.$/, "");
  }
  return text.replace(".", ",");
}

export const fmtArea = (value: number) => `${fmtNumber(value, 2)} м²`;
export const fmtLength = (value: number) => `${fmtNumber(value, 2)} м`;
export const fmtPercent = (fraction: number) => `${fmtNumber(fraction * 100, 1)} %`;

export function pluralWord(count: number, one: string, few: string, many: string): string {
  const mod100 = count % 100;
  if (mod100 >= 11 && mod100 <= 14) return many;
  switch (count % 10) {
    case 1:
      return one;
    case 2:
    case 3:
    case 4:
      return few;
    default:
      return many;
  }
}

export const plural = (count: number, one: string, few: string, many: string) =>
  `${count} ${pluralWord(count, one, few, many)}`;

// ─── Комната ────────────────────────────────────────────────────────────────

export type Opening = { widthM: number; heightM: number; count: number; kind?: "door" | "window" };

/**
 * Комната как в приложении (`RoomEntity`): длина × ширина × высота, или площадь
 * (тогда периметр не выводится и для стен нужен явно).
 */
export type Room = {
  lengthM: number;
  widthM: number;
  heightM: number;
  /** Площадь пола, если человек знает её, а не размеры. */
  areaM2?: number | null;
  perimeterM?: number | null;
  openings: Opening[];
};

/** Типовые проёмы приложения: `RoomOpening.door()` и `.window()`. */
export const DOOR: Opening = { widthM: 0.9, heightM: 2.1, count: 1, kind: "door" };
export const WINDOW: Opening = { widthM: 1.4, heightM: 1.5, count: 1, kind: "window" };
export const DEFAULT_HEIGHT_M = 2.7;

const openingValid = (o: Opening) => o.widthM > 0 && o.heightM > 0 && o.count > 0;
const openingArea = (o: Opening) => o.widthM * o.heightM * o.count;

export function usesAreaMode(room: Room): boolean {
  return room.areaM2 != null;
}

export function floorArea(room: Room): number {
  return usesAreaMode(room) ? (room.areaM2 ?? 0) : room.lengthM * room.widthM;
}

export function perimeter(room: Room): number | null {
  if (room.perimeterM != null) return room.perimeterM;
  if (usesAreaMode(room)) return null;
  if (room.lengthM <= 0 || room.widthM <= 0) return null;
  return 2 * (room.lengthM + room.widthM);
}

export function wallArea(room: Room): number | null {
  const p = perimeter(room);
  if (p == null || room.heightM <= 0) return null;
  return p * room.heightM;
}

export function wallAreaNet(room: Room): number | null {
  const gross = wallArea(room);
  if (gross == null) return null;
  const openings = room.openings.filter(openingValid).reduce((sum, o) => sum + openingArea(o), 0);
  const net = gross - openings;
  return net > 0 ? net : 0;
}

// ─── Результат ──────────────────────────────────────────────────────────────

const r3 = (value: number) => Math.round(value * 1000) / 1000;

export type Surface = "floor" | "walls" | "ceiling";
export type LayoutPattern = "straight" | "diagonal" | "herringbone";
export type CalculatorKind = "wallpaper" | "tile" | "floor" | "paint";

export type CalcLine = { label: string; value: string; total?: boolean };

/**
 * Почему ответа нет. `invalidInput` — какое-то значение не прочиталось: тогда
 * не считаем вовсе. Подставить вместо него значение по умолчанию и ответить
 * значило бы выдать уверенный ответ для другой комнаты (`height=270` в
 * сантиметрах превращался в 2,7 м молча).
 */
export type Blocker = "missingRoom" | "missingPerimeter" | "missingInputs" | "invalidInput";

export type CalcSuccess = {
  ok: true;
  kind: CalculatorKind;
  /**
   * `exact` — посчитаны рулоны, упаковки или банки; `area` — без размеров
   * рулона, упаковки или расхода известна только площадь, как в разделе
   * калькуляторов приложения без товара.
   */
  mode: "exact" | "area";
  surface: Surface;
  /** Площадь поверхности до запаса. */
  surfaceAreaM2: number;
  /** Сколько купить; `null` в режиме `area`. */
  quantity: number | null;
  /** Единица покупки в нужной форме: «рулона», «упаковок». */
  unit: string | null;
  /** Ответ одной строкой: «9 рулонов», «23,1 м² к покрытию». */
  summary: string;
  breakdown: CalcLine[];
  notes: string[];
  /** Те же числа, что в разбивке, но числами: агенту не разбирать «3,52 м». */
  details: Record<string, number>;
  wallpaper?: {
    strips: number;
    stripLengthM: number;
    stripsPerRoll: number;
    rolls: number;
    wallHeightM: number;
  };
};

export type CalcBlocked = { ok: false; kind: CalculatorKind; blocker: Blocker };
export type CalcOutcome = CalcSuccess | CalcBlocked;

/** Что сказать, когда площади нет: пустая комната — это пустая комната. */
function blockerForMissingArea(room: Room, surface: Surface): Blocker {
  if (!usesAreaMode(room)) return "missingRoom";
  return surface === "walls" ? "missingPerimeter" : "missingRoom";
}

const SURFACE_LABEL: Record<Surface, string> = {
  floor: "Площадь пола",
  ceiling: "Площадь потолка",
  walls: "Площадь стен",
};

// ─── Обои (WallpaperCalculator) ─────────────────────────────────────────────

/** Подрезка на полосу: 5 см у потолка и 5 см у пола. */
export const TRIM_ALLOWANCE_M = 0.1;
/** Проём экономит полосу, только если он не уже 2 м. */
export const STRIP_SAVING_OPENING_WIDTH_M = 2.0;

export type WallpaperInput = {
  rollWidthM?: number | null;
  rollLengthM?: number | null;
  /** Раппорт, см; `0` — без подгонки рисунка, `null` — не указан. */
  rapportCm?: number | null;
  /** Смещение рисунка, см. */
  shiftCm?: number | null;
};

export function stripLength(heightM: number, repeatCm: number, shiftCm: number): number {
  const trimmed = heightM + TRIM_ALLOWANCE_M;
  if (repeatCm <= 0) return trimmed;
  const repeatM = repeatCm / 100;
  const repeats = ceilOf(trimmed / repeatM);
  return repeats * repeatM + shiftCm / 100;
}

function stripsSavedByOpenings(openings: Opening[], rollWidthM: number): number {
  if (rollWidthM <= 0) return 0;
  let saved = 0;
  for (const o of openings) {
    if (!openingValid(o)) continue;
    if (o.widthM < STRIP_SAVING_OPENING_WIDTH_M) continue;
    saved += floorOf(o.widthM / rollWidthM) * o.count;
  }
  return saved;
}

function splicedRolls(strips: number, stripLengthM: number, rollLengthM: number): number {
  const wholePerStrip = floorOf(stripLengthM / rollLengthM);
  const remainder = stripLengthM - wholePerStrip * rollLengthM;
  if (remainder <= 1e-6) return strips * wholePerStrip;
  const remaindersPerRoll = Math.max(1, floorOf(rollLengthM / remainder));
  return strips * wholePerStrip + ceilOf(strips / remaindersPerRoll);
}

/** Стены под обои: вычтены только проёмы, которые экономят целую полосу. */
export function wallpaperWallArea(room: Room): number | null {
  const gross = wallArea(room);
  if (gross == null) return null;
  let skipped = 0;
  for (const o of room.openings) {
    if (!openingValid(o)) continue;
    if (o.widthM < STRIP_SAVING_OPENING_WIDTH_M) continue;
    skipped += openingArea(o);
  }
  const net = gross - skipped;
  return net > 0 ? net : 0;
}

export function calculateWallpaper(room: Room, input: WallpaperInput): CalcOutcome {
  const rollWidth = input.rollWidthM ?? 0;
  const rollLength = input.rollLengthM ?? 0;
  if (!(rollWidth > 0 && rollLength > 0)) return wallpaperArea(room);

  const p = perimeter(room);
  if (p == null || p <= 0) {
    return { ok: false, kind: "wallpaper", blocker: blockerForMissingArea(room, "walls") };
  }
  if (room.heightM <= 0) return { ok: false, kind: "wallpaper", blocker: "missingRoom" };

  const repeatCm = input.rapportCm ?? 0;
  const shiftCm = repeatCm > 0 ? (input.shiftCm ?? 0) : 0;
  const plain = repeatCm <= 0;

  const stripLengthM = stripLength(room.heightM, repeatCm, shiftCm);
  const grossStrips = ceilOf(p / rollWidth);
  const savedStrips = stripsSavedByOpenings(room.openings, rollWidth);
  const strips = Math.max(1, grossStrips - savedStrips);
  const stripsPerRoll = floorOf(rollLength / stripLengthM);
  const spliced = stripsPerRoll < 1;
  const rolls = spliced
    ? splicedRolls(strips, stripLengthM, rollLength)
    : ceilOf(strips / stripsPerRoll);

  const breakdown: CalcLine[] = [
    { label: "Периметр", value: fmtLength(p) },
    { label: "Высота стен", value: fmtLength(room.heightM) },
    { label: "Ширина рулона", value: fmtLength(rollWidth) },
    {
      label: "Полос нужно",
      value: savedStrips > 0 ? `${grossStrips} − ${savedStrips} за счёт проёмов = ${strips}` : `${strips}`,
    },
    {
      label: "Длина одной полосы",
      value: plain
        ? `${fmtLength(stripLengthM)} (высота + подрезка)`
        : `${fmtLength(stripLengthM)} (подгонка под раппорт ${fmtNumber(repeatCm, 1)} см)`,
    },
    spliced
      ? {
          label: "Полоса длиннее рулона",
          value: `рулон ${fmtLength(rollLength)} → каждая полоса из частей`,
        }
      : { label: "Полос из рулона", value: `${stripsPerRoll} (рулон ${fmtLength(rollLength)})` },
    { label: "Итого", value: plural(rolls, "рулон", "рулона", "рулонов"), total: true },
  ];

  const notes: string[] = [];
  if (spliced) {
    notes.push(
      "Рулон короче высоты стены: каждую полосу придётся собирать из двух частей с горизонтальным швом. Посчитано по целым отрезкам, а не по площади.",
    );
  }
  if (input.rapportCm == null) {
    notes.push(
      "Раппорт не указан, поэтому расчёт как для обоев без подгонки рисунка. Раппорт напечатан на этикетке рулона; на крупном рисунке он добавляет до двух рулонов.",
    );
  }
  if (shiftCm > 0) {
    notes.push(`Рисунок со смещением ${fmtNumber(shiftCm, 1)} см: на каждую полосу заложен сдвиг.`);
  }
  if (room.openings.some((o) => openingValid(o) && o.widthM < STRIP_SAVING_OPENING_WIDTH_M)) {
    notes.push(
      "Двери и окна уже 2 м не уменьшают число рулонов: над дверью и под окном обои всё равно кроятся из целой полосы.",
    );
  }

  return {
    ok: true,
    kind: "wallpaper",
    mode: "exact",
    surface: "walls",
    surfaceAreaM2: p * room.heightM,
    quantity: rolls,
    unit: pluralWord(rolls, "рулон", "рулона", "рулонов"),
    summary: plural(rolls, "рулон", "рулона", "рулонов"),
    breakdown,
    notes,
    details: {
      perimeter_m: r3(p),
      wall_height_m: r3(room.heightM),
      roll_width_m: r3(rollWidth),
      roll_length_m: r3(rollLength),
      strips,
      strip_length_m: r3(stripLengthM),
      strips_per_roll: stripsPerRoll,
      rolls,
    },
    wallpaper: { strips, stripLengthM, stripsPerRoll, rolls, wallHeightM: room.heightM },
  };
}

function wallpaperArea(room: Room): CalcOutcome {
  const area = wallpaperWallArea(room);
  if (area == null || area <= 0) {
    return { ok: false, kind: "wallpaper", blocker: blockerForMissingArea(room, "walls") };
  }
  return {
    ok: true,
    kind: "wallpaper",
    mode: "area",
    surface: "walls",
    surfaceAreaM2: area,
    quantity: null,
    unit: null,
    summary: `${fmtArea(area)} стен`,
    breakdown: [{ label: "Площадь стен", value: fmtArea(area), total: true }],
    details: { wall_area_m2: r3(area) },
    notes: [
      "Чтобы посчитать рулоны, укажите ширину и длину рулона: они напечатаны на этикетке. Обои считаются полосами, а не площадью, поэтому «площадь ÷ площадь рулона» даёт меньше, чем нужно.",
      "Проёмы уже 2 м не вычтены: обои над дверью и под окном всё равно кроятся из целой полосы.",
    ],
  };
}

// ─── Плитка и пол (SheetMaterialCalculator) ─────────────────────────────────

/** Запас на подрезку по способу укладки (`LayoutPattern.wasteFractionFor`). */
export function wasteFractionFor(pattern: LayoutPattern, kind: "tile" | "floor"): number {
  if (kind === "tile") {
    return pattern === "straight" ? 0.1 : 0.15;
  }
  return pattern === "straight" ? 0.05 : pattern === "diagonal" ? 0.1 : 0.15;
}

export const PATTERN_LABEL: Record<LayoutPattern, string> = {
  straight: "Прямая",
  diagonal: "Диагональ",
  herringbone: "Ёлочка",
};

export type SheetInput = {
  surface: Surface;
  pattern: LayoutPattern;
  /** Запас вручную, %. Без него — по способу укладки. */
  wastePercent?: number | null;
  /** Площадь в упаковке, м². */
  packAreaM2?: number | null;
};

export function surfaceArea(room: Room, surface: Surface): number | null {
  if (surface === "walls") return wallAreaNet(room);
  const area = floorArea(room);
  return area > 0 ? area : null;
}

export function calculateSheet(room: Room, kind: "tile" | "floor", input: SheetInput): CalcOutcome {
  const area = surfaceArea(room, input.surface);
  if (area == null || area <= 0) {
    return { ok: false, kind, blocker: blockerForMissingArea(room, input.surface) };
  }
  const waste =
    input.wastePercent != null ? input.wastePercent / 100 : wasteFractionFor(input.pattern, kind);
  const withWaste = area * (1 + waste);
  const packArea = input.packAreaM2 ?? 0;

  if (!(packArea > 0)) {
    return {
      ok: true,
      kind,
      mode: "area",
      surface: input.surface,
      surfaceAreaM2: area,
      quantity: null,
      unit: null,
      summary: `${fmtArea(withWaste)} с запасом`,
      breakdown: [
        { label: SURFACE_LABEL[input.surface], value: fmtArea(area) },
        { label: "Запас на подрезку", value: fmtPercent(waste) },
        { label: "Нужно покрыть", value: fmtArea(withWaste), total: true },
      ],
      details: { area_m2: r3(area), waste_percent: r3(waste * 100), area_with_waste_m2: r3(withWaste) },
      notes: [
        "Чтобы посчитать упаковки, укажите площадь в упаковке: она напечатана на коробке («В упаковке, м²»). Упаковку придётся добирать целиком.",
        ...sheetNotes(kind, input),
      ],
    };
  }

  const packs = ceilOf(withWaste / packArea);
  const covered = packs * packArea;
  return {
    ok: true,
    kind,
    mode: "exact",
    surface: input.surface,
    surfaceAreaM2: area,
    quantity: packs,
    unit: pluralWord(packs, "упаковка", "упаковки", "упаковок"),
    summary: plural(packs, "упаковка", "упаковки", "упаковок"),
    breakdown: [
      { label: SURFACE_LABEL[input.surface], value: fmtArea(area) },
      { label: "Запас на подрезку", value: `${fmtPercent(waste)} → ${fmtArea(withWaste)}` },
      { label: "В упаковке", value: fmtArea(packArea) },
      { label: "Упаковок", value: `${fmtArea(withWaste)} ÷ ${fmtArea(packArea)} → ${packs}` },
      { label: "Хватит на", value: fmtArea(covered) },
      { label: "Итого", value: plural(packs, "упаковка", "упаковки", "упаковок"), total: true },
    ],
    details: {
      area_m2: r3(area),
      waste_percent: r3(waste * 100),
      area_with_waste_m2: r3(withWaste),
      pack_area_m2: r3(packArea),
      packs,
      covered_area_m2: r3(covered),
    },
    notes: sheetNotes(kind, input),
  };
}

function sheetNotes(kind: "tile" | "floor", input: SheetInput): string[] {
  const notes: string[] = [];
  if (input.wastePercent == null) {
    notes.push(
      kind === "tile"
        ? "Запас для плитки 10 % при прямой укладке и 15 % при диагональной и ёлочкой: обрезки плитки редко идут в дело, часть колется при резке, а докупленная партия отличается тоном."
        : "Запас 5 % при прямой укладке, 10 % по диагонали и 15 % ёлочкой: обрезок ламината начинает следующий ряд, а при диагонали и ёлочке режется каждая доска у стены.",
    );
  }
  if (input.surface === "walls") {
    notes.push("Из площади стен вычтены все двери и окна.");
  }
  return notes;
}

// ─── Краска (PaintCalculator) ───────────────────────────────────────────────

export const DEFAULT_LAYERS = 2;

export type PaintInput = {
  surface: Surface;
  layers: number;
  /** Расход, м² на литр: меньший край диапазона. */
  coverageWorstM2?: number | null;
  /** Больший край, если указан диапазон «8–11». */
  coverageBestM2?: number | null;
  /** Объём банки, л. */
  containerLitres?: number | null;
};

function paintArea(room: Room, surface: Surface): number | null {
  return surface === "walls" ? wallAreaNet(room) : surfaceArea(room, surface);
}

export function calculatePaint(room: Room, input: PaintInput): CalcOutcome {
  if (!(input.layers >= 1)) return { ok: false, kind: "paint", blocker: "missingInputs" };
  const area = paintArea(room, input.surface);
  if (area == null || area <= 0) {
    return { ok: false, kind: "paint", blocker: blockerForMissingArea(room, input.surface) };
  }
  const painted = area * input.layers;
  const areaLabel =
    input.surface === "walls" ? `${fmtArea(area)} (проёмы вычтены)` : fmtArea(area);

  const worst = input.coverageWorstM2 ?? 0;
  const litresPerTin = input.containerLitres ?? 0;
  if (!(worst > 0 && litresPerTin > 0)) {
    return {
      ok: true,
      kind: "paint",
      mode: "area",
      surface: input.surface,
      surfaceAreaM2: area,
      quantity: null,
      unit: null,
      summary: `${fmtArea(painted)} к покраске`,
      breakdown: [
        { label: SURFACE_LABEL[input.surface], value: areaLabel },
        { label: "Слоёв", value: `${input.layers}` },
        { label: "Красим всего", value: fmtArea(painted), total: true },
      ],
      details: { area_m2: r3(area), layers: input.layers, painted_area_m2: r3(painted) },
      notes: [
        "Чтобы посчитать банки, укажите расход (м²/л) и объём банки: они есть на этикетке. Если расход дан диапазоном, впишите его целиком, например 8–11.",
      ],
    };
  }

  const best = input.coverageBestM2 ?? null;
  const isRange = best != null && best !== worst;
  const litres = painted / worst;
  const tins = ceilOf(litres / litresPerTin);

  const notes: string[] = [];
  if (isRange) {
    notes.push(
      `Указан расход ${fmtNumber(worst, 1)}–${fmtNumber(best, 1)} м²/л. Считаем по меньшему: на пористой стене краски уходит больше, а докупленная колеровка может не совпасть по тону.`,
    );
  }
  notes.push("Два слоя предполагает инструкция почти любой водно-дисперсионной краски.");

  return {
    ok: true,
    kind: "paint",
    mode: "exact",
    surface: input.surface,
    surfaceAreaM2: area,
    quantity: tins,
    unit: pluralWord(tins, "банка", "банки", "банок"),
    summary: plural(tins, "банка", "банки", "банок"),
    breakdown: [
      { label: SURFACE_LABEL[input.surface], value: areaLabel },
      { label: "Слоёв", value: `${input.layers}` },
      { label: "Красим всего", value: fmtArea(painted) },
      { label: "Расход", value: `${fmtNumber(worst, 1)} м²/л` },
      { label: "Нужно краски", value: `${fmtNumber(litres, 1)} л` },
      { label: "Объём тары", value: `${fmtNumber(litresPerTin, 2)} л` },
      { label: "Итого", value: plural(tins, "банка", "банки", "банок"), total: true },
    ],
    details: {
      area_m2: r3(area),
      layers: input.layers,
      painted_area_m2: r3(painted),
      coverage_m2_per_l: r3(worst),
      litres: r3(litres),
      can_litres: r3(litresPerTin),
      cans: tins,
    },
    notes,
  };
}

// ─── Параметры адреса: страница, API и агенты ───────────────────────────────

/**
 * Один набор параметров на всё: форма на странице пишет их в адрес, страница
 * по ним считает на сервере (результат в HTML без JavaScript), API отдаёт по ним
 * JSON. Поэтому ИИ-агент может просто открыть
 * `/calculators/wallpaper?length=4&width=3&height=2.7&roll=1.06x10.05&rapport=64`
 * и прочитать ответ — тот же, что увидит человек по этой ссылке.
 *
 * Разбор прощает то, как пишут люди и агенты, но не угадывает:
 * - единицы при числе понимаются и пересчитываются («270см» в высоте — 2,7 м,
 *   «2.5l», «7%», «1,44 м²»), десятичная запятая равна точке;
 * - синонимы имён (`room_length`, `roll_width`, `coats`) и значений («стены»,
 *   `wall`, «ёлочка») сводятся к основным;
 * - значение, которое не прочиталось, — ошибка, и тогда не считаем вовсе
 *   (`evaluate`); неизвестный параметр называется в ответе (`ignored`);
 * - то, что не задано и взято по умолчанию (высота 2,7 м, два слоя), названо в
 *   `assumptions`: агент должен знать, на чём стоит ответ.
 */

type Unit = "m" | "cm" | "m2" | "l" | "percent" | "count";

export type ParamSpec = {
  name: string;
  /** Подпись поля формы: ей называем ошибку человеку. */
  label: string;
  type: "number" | "integer" | "string";
  description: string;
  example?: string;
  enum?: string[];
  aliases?: string[];
};

const ROOM_PARAMS: ParamSpec[] = [
  {
    name: "length",
    label: "Длина",
    type: "number",
    description: "Длина комнаты, м",
    example: "4",
    aliases: ["room_length", "length_m", "l"],
  },
  {
    name: "width",
    label: "Ширина",
    type: "number",
    description: "Ширина комнаты, м",
    example: "3",
    aliases: ["room_width", "width_m", "w"],
  },
  {
    name: "height",
    label: "Высота потолка",
    type: "number",
    description: `Высота стен (потолка), м; если не задана, берётся ${fmtNumber(DEFAULT_HEIGHT_M)} м, и это сказано в assumptions`,
    example: "2.7",
    aliases: ["room_height", "ceiling_height", "wall_height", "height_m", "h"],
  },
  {
    name: "area",
    label: "Площадь пола",
    type: "number",
    description: "Площадь пола, м², вместо длины и ширины. Для стен тогда нужен perimeter",
    example: "18",
    aliases: ["floor_area", "room_area", "area_m2"],
  },
  {
    name: "perimeter",
    label: "Периметр стен",
    type: "number",
    description: "Периметр стен, м",
    example: "17",
    aliases: ["perimeter_m"],
  },
  {
    name: "doors",
    label: "Дверей",
    type: "integer",
    description: "Число дверей 0,9 × 2,1 м",
    example: "1",
    aliases: ["door"],
  },
  {
    name: "windows",
    label: "Окон",
    type: "integer",
    description: "Число окон 1,4 × 1,5 м",
    example: "1",
    aliases: ["window"],
  },
  {
    name: "openings",
    label: "Другие проёмы",
    type: "string",
    description:
      "Проёмы своих размеров через точку с запятой: ширина x высота [x количество], м. Например 0.8x2x2;2.4x2.1",
    example: "0.8x2x2;2.4x2.1",
  },
];

export const CALCULATOR_PARAMS: Record<CalculatorKind, ParamSpec[]> = {
  wallpaper: [
    ...ROOM_PARAMS,
    {
      name: "roll",
      label: "Размер рулона",
      type: "string",
      description:
        "Размер рулона: ширина x длина, м (порядок не важен). Без него ответ в м² стен, а не в рулонах. Можно и двумя параметрами roll_width, roll_length",
      example: "1.06x10.05",
      aliases: ["roll_size"],
    },
    {
      name: "rapport",
      label: "Раппорт",
      type: "string",
      description:
        "Раппорт рисунка, см, как на этикетке: 64 или 64/32 (второе число — смещение); 0 — без подгонки",
      example: "64",
      aliases: ["repeat", "pattern_repeat"],
    },
    {
      name: "shift",
      label: "Смещение",
      type: "number",
      description: "Смещение рисунка, см (стыковка со сдвигом), если не передано в rapport",
      example: "32",
      aliases: ["offset", "drop"],
    },
  ],
  tile: [
    ...ROOM_PARAMS,
    {
      name: "surface",
      label: "Что облицовываем",
      type: "string",
      description: "Что облицовываем (по умолчанию floor)",
      enum: ["floor", "walls"],
      example: "walls",
    },
    {
      name: "pattern",
      label: "Способ укладки",
      type: "string",
      description: "Укладка: прямая (запас 10 %), диагональ и ёлочка (15 %); по умолчанию straight",
      enum: ["straight", "diagonal", "herringbone"],
      example: "straight",
      aliases: ["layout"],
    },
    {
      name: "waste",
      label: "Свой запас",
      type: "number",
      description: "Свой запас на подрезку, % (вместо запаса по укладке)",
      example: "12",
      aliases: ["waste_percent", "reserve"],
    },
    {
      name: "pack_area",
      label: "В упаковке",
      type: "number",
      description: "Площадь в упаковке, м². Без неё ответ в м² с запасом",
      example: "1.44",
      aliases: ["pack", "pack_m2", "box_area"],
    },
  ],
  floor: [
    ...ROOM_PARAMS,
    {
      name: "pattern",
      label: "Способ укладки",
      type: "string",
      description: "Укладка: прямая (запас 5 %), диагональ (10 %), ёлочка (15 %); по умолчанию straight",
      enum: ["straight", "diagonal", "herringbone"],
      example: "straight",
      aliases: ["layout"],
    },
    {
      name: "waste",
      label: "Свой запас",
      type: "number",
      description: "Свой запас на подрезку, % (вместо запаса по укладке)",
      example: "7",
      aliases: ["waste_percent", "reserve"],
    },
    {
      name: "pack_area",
      label: "В упаковке",
      type: "number",
      description: "Площадь в упаковке, м². Без неё ответ в м² с запасом",
      example: "1.96",
      aliases: ["pack", "pack_m2", "box_area"],
    },
  ],
  paint: [
    ...ROOM_PARAMS,
    {
      name: "surface",
      label: "Что красим",
      type: "string",
      description: "Что красим (по умолчанию walls)",
      enum: ["walls", "ceiling", "floor"],
      example: "walls",
    },
    {
      name: "layers",
      label: "Слоёв",
      type: "integer",
      description: `Слоёв (по умолчанию ${DEFAULT_LAYERS})`,
      example: "2",
      aliases: ["coats"],
    },
    {
      name: "coverage",
      label: "Расход",
      type: "string",
      description:
        "Расход с этикетки, м² на литр: число или диапазон «8-11» (считаем по меньшему). Не литры на м²",
      example: "8-11",
      aliases: ["spreading_rate", "coverage_m2_per_l"],
    },
    {
      name: "can",
      label: "Объём банки",
      type: "number",
      description: "Объём банки, л",
      example: "9",
      aliases: ["can_volume", "volume", "tin", "container"],
    },
  ],
};

export const CALCULATOR_KINDS: CalculatorKind[] = ["wallpaper", "tile", "floor", "paint"];

export function isCalculatorKind(value: string): value is CalculatorKind {
  return (CALCULATOR_KINDS as string[]).includes(value);
}

/**
 * Адреса, которые естественно попробовать: `/calculators/api/laminate`,
 * `/calculators/oboi`. Ведут на основной вид (страница — постоянным
 * редиректом, API — тем же ответом).
 */
const KIND_ALIASES: Record<string, CalculatorKind> = {
  wallpapers: "wallpaper",
  oboi: "wallpaper",
  tiles: "tile",
  plitka: "tile",
  ceramic: "tile",
  laminate: "floor",
  laminat: "floor",
  parquet: "floor",
  parket: "floor",
  vinyl: "floor",
  "quartz-vinyl": "floor",
  flooring: "floor",
  kraska: "paint",
  paints: "paint",
};

export function resolveCalculatorKind(value: string): CalculatorKind | null {
  const key = value.toLowerCase();
  if (isCalculatorKind(key)) return key;
  return KIND_ALIASES[key] ?? null;
}

const VALUE_ALIASES: Record<string, Record<string, string>> = {
  surface: {
    wall: "walls",
    стены: "walls",
    стена: "walls",
    пол: "floor",
    потолок: "ceiling",
  },
  pattern: {
    прямая: "straight",
    direct: "straight",
    диагональ: "diagonal",
    диагональная: "diagonal",
    ёлочка: "herringbone",
    елочка: "herringbone",
    chevron: "herringbone",
    шеврон: "herringbone",
  },
};

/** Служебные параметры чужих систем: не считаются «неизвестными». */
const SERVICE_PARAM = /^(utm_|_rsc$|yclid$|gclid$|fbclid$|ysclid$|ref$|from$|format$)/;

export type ParsedQuery = {
  kind: CalculatorKind;
  room: Room;
  wallpaper: WallpaperInput;
  sheet: SheetInput;
  paint: PaintInput;
  /** Был ли в адресе хоть один параметр расчёта. */
  touched: boolean;
  /** Параметры под основными именами, как их прочитали (строки). */
  params: Record<string, string>;
  /** Значения, которые не удалось прочитать: имя параметра → что с ним не так. */
  errors: Record<string, string>;
  /** Параметры, которых этот калькулятор не знает. */
  ignored: string[];
  /**
   * Что не задано и взято по умолчанию. `param` — какой параметр: форма
   * показывает только то, чего человек не видит на экране (высоту, проёмы), а
   * выбранный по умолчанию переключатель и так виден.
   */
  assumptions: Array<{ param: string; text: string }>;
};

type Query = Record<string, string | string[] | undefined>;

function firstValue(value: string | string[] | undefined): string | undefined {
  const text = Array.isArray(value) ? value[0] : value;
  const trimmed = text?.trim();
  return trimmed ? trimmed : undefined;
}

const SUFFIXES: Record<Unit, Array<[RegExp, number]>> = {
  m: [
    [/^$/, 1],
    [/^(м|m|метр[а-я]*|meters?|metres?)$/, 1],
    [/^(см|cm)$/, 0.01],
    [/^(мм|mm)$/, 0.001],
  ],
  cm: [
    [/^$/, 1],
    [/^(см|cm)$/, 1],
    [/^(мм|mm)$/, 0.1],
    [/^(м|m)$/, 100],
  ],
  m2: [
    [/^$/, 1],
    [/^(м2|м²|m2|m²|кв\.?м\.?|sq\.?m|sqm)$/, 1],
  ],
  l: [
    [/^$/, 1],
    [/^(л|l|литр[а-я]*|liters?|litres?)$/, 1],
  ],
  percent: [
    [/^$/, 1],
    [/^(%|процент[а-я]*)$/, 1],
  ],
  count: [
    [/^$/, 1],
    [/^(шт\.?|pcs)$/, 1],
  ],
};

/**
 * Число с необязательной единицей: «2,7», «2.7 м», «270см», «2.5l», «7%».
 * Возвращает значение в единицах `unit` или `null`, если не прочиталось.
 * Хвостовая точка или запятая («2,») — это число, которое ещё набирают.
 */
export function parseQuantity(text: string, unit: Unit): number | null {
  const compact = text
    .toLowerCase()
    .replace(/[\s  ]+/g, "")
    .replace(",", ".");
  const match = /^(\d+\.?\d*|\.\d+)(.*)$/.exec(compact);
  if (!match) return null;
  const value = Number(match[1]);
  if (!Number.isFinite(value)) return null;
  for (const [suffix, factor] of SUFFIXES[unit]) {
    if (suffix.test(match[2])) return value * factor;
  }
  return null;
}

/** Число в метрах, с единицей или без. */
export function parseDecimal(text: string): number | null {
  return parseQuantity(text, "m");
}

/** «1.06x10.05», «1,06 × 10,05 м», «106x1005см» → размеры в метрах. */
export function parseDims(text: string): number[] | null {
  const parts = text.split(/\s*[xх×*]\s*/i);
  const values = parts.map((part) => parseQuantity(part, "m"));
  return values.every((v): v is number => v != null && v > 0) ? values : null;
}

/** «8-11», «8–11 м²/л», «10» → меньший и больший край. */
export function parseRange(text: string): { worst: number; best: number | null } | null {
  const cleaned = text
    .toLowerCase()
    .replace(/\s*(м2|м²|m2|m²|sq\.?m)\s*\/\s*(л|l|литр)\s*$/, "")
    .trim();
  const parts = cleaned.split(/\s*(?:-|–|—|…|\.\.\.?)\s*/).filter(Boolean);
  if (parts.length === 0 || parts.length > 2) return null;
  const values = parts.map((part) => parseQuantity(part, "count"));
  if (!values.every((v): v is number => v != null && v > 0)) return null;
  const worst = Math.min(...values);
  const best = values.length === 2 ? Math.max(...values) : null;
  return { worst, best: best === worst ? null : best };
}

/** Приводит имена параметров к основным; неизвестные — в `ignored`. */
function canonicalParams(kind: CalculatorKind, query: Query) {
  const byName = new Map<string, string>();
  for (const spec of CALCULATOR_PARAMS[kind]) {
    byName.set(spec.name, spec.name);
    for (const alias of spec.aliases ?? []) byName.set(alias, spec.name);
  }
  const params: Record<string, string> = {};
  const viaAlias = new Set<string>();
  const ignored: string[] = [];
  let rollWidth: string | undefined;
  let rollLength: string | undefined;

  for (const [rawKey, rawValue] of Object.entries(query)) {
    const value = firstValue(rawValue);
    if (value == null) continue;
    const key = rawKey.toLowerCase();
    if (kind === "wallpaper" && (key === "roll_width" || key === "roll_width_m")) {
      rollWidth = value;
      continue;
    }
    if (kind === "wallpaper" && (key === "roll_length" || key === "roll_length_m")) {
      rollLength = value;
      continue;
    }
    const name = byName.get(key);
    if (name == null) {
      if (!SERVICE_PARAM.test(key)) ignored.push(rawKey);
      continue;
    }
    // Основное имя важнее синонима, если пришли оба.
    if (name === key) {
      params[name] = value;
      viaAlias.delete(name);
    } else if (params[name] == null || viaAlias.has(name)) {
      params[name] = value;
      viaAlias.add(name);
    }
  }
  if (params.roll == null && (rollWidth != null || rollLength != null)) {
    if (rollWidth != null && rollLength != null) params.roll = `${rollWidth}x${rollLength}`;
    else ignored.push(rollWidth != null ? "roll_width (нет roll_length)" : "roll_length (нет roll_width)");
  }
  return { params, ignored };
}

type Limits = { unit: Unit; min: number; max: number; allowZero: boolean };

/** Пределы здравого смысла: комната не бывает 400 м длиной — это сантиметры. */
const LIMITS: Record<string, Limits> = {
  length: { unit: "m", min: 0, max: 100, allowZero: false },
  width: { unit: "m", min: 0, max: 100, allowZero: false },
  height: { unit: "m", min: 0, max: 10, allowZero: false },
  area: { unit: "m2", min: 0, max: 5000, allowZero: false },
  perimeter: { unit: "m", min: 0, max: 500, allowZero: false },
  doors: { unit: "count", min: 0, max: 50, allowZero: true },
  windows: { unit: "count", min: 0, max: 50, allowZero: true },
  shift: { unit: "cm", min: 0, max: 300, allowZero: true },
  waste: { unit: "percent", min: 0, max: 100, allowZero: true },
  pack_area: { unit: "m2", min: 0, max: 50, allowZero: false },
  layers: { unit: "count", min: 1, max: 10, allowZero: false },
  can: { unit: "l", min: 0, max: 1000, allowZero: false },
};

/**
 * Разбирает параметры адреса в вход калькулятора. Ничего не досочиняет:
 * неизвестный размер рулона остаётся неизвестным, и ответ честно сводится к
 * площади, как в приложении без товара.
 */
export function parseCalculatorQuery(kind: CalculatorKind, query: Query): ParsedQuery {
  const { params, ignored } = canonicalParams(kind, query);
  const errors: Record<string, string> = {};
  const assumptions: ParsedQuery["assumptions"] = [];
  const touched = Object.keys(params).length > 0;

  const num = (name: string, integer = false): number | null => {
    const text = params[name];
    if (text == null) return null;
    const limits = LIMITS[name];
    const value = parseQuantity(text, limits.unit);
    if (value == null || (integer && !Number.isInteger(value))) {
      errors[name] = integer ? "ожидается целое число" : "ожидается число";
      return null;
    }
    if (value === 0 && !limits.allowZero) {
      errors[name] = "ожидается число больше нуля";
      return null;
    }
    if (value < limits.min || value > limits.max) {
      const cm = value / 100;
      errors[name] =
        limits.unit === "m" && cm > 0 && cm <= limits.max
          ? `${fmtNumber(value)} м — слишком много; если это сантиметры, укажите ${fmtNumber(cm)} (м) или «${text} см»`
          : `ожидается от ${fmtNumber(limits.min)} до ${fmtNumber(limits.max)}`;
      return null;
    }
    return value;
  };
  const choice = <T extends string>(name: string, options: readonly T[], fallback: T): T => {
    const text = params[name];
    if (text == null) return fallback;
    const key = text.toLowerCase();
    const value = VALUE_ALIASES[name]?.[key] ?? key;
    if ((options as readonly string[]).includes(value)) {
      params[name] = value;
      return value as T;
    }
    errors[name] = `одно из: ${options.join(", ")}`;
    return fallback;
  };

  const openings: Opening[] = [];
  const doors = num("doors", true);
  if (doors) openings.push({ ...DOOR, count: doors });
  const windows = num("windows", true);
  if (windows) openings.push({ ...WINDOW, count: windows });
  if (params.openings != null) {
    // Проёмы делит «;»: запятая занята десятичной дробью («2,4x2,1»).
    for (const item of params.openings.split(/\s*;\s*/).filter(Boolean)) {
      const dims = parseDims(item);
      const valid =
        dims != null &&
        dims.length >= 2 &&
        dims.length <= 3 &&
        dims[0] <= 20 &&
        dims[1] <= 20 &&
        (dims[2] == null || (Number.isInteger(dims[2]) && dims[2] <= 50));
      if (!valid) {
        errors.openings = "ожидается ширина x высота [x количество] в метрах, проёмы через «;»";
        continue;
      }
      openings.push({ widthM: dims[0], heightM: dims[1], count: dims[2] ?? 1 });
    }
  }

  const height = num("height");
  const room: Room = {
    lengthM: num("length") ?? 0,
    widthM: num("width") ?? 0,
    heightM: height ?? DEFAULT_HEIGHT_M,
    areaM2: num("area"),
    perimeterM: num("perimeter"),
    openings,
  };

  const wallpaper: WallpaperInput = {};
  if (kind === "wallpaper") {
    if (params.roll != null) {
      const dims = parseDims(params.roll);
      if (dims == null || dims.length !== 2) {
        errors.roll = "ожидается ширина x длина рулона в метрах, например 1.06x10.05";
      } else {
        // Ширину и длину не путаем: рулон всегда длиннее, чем шире.
        const rollWidth = Math.min(dims[0], dims[1]);
        const rollLength = Math.max(dims[0], dims[1]);
        if (rollWidth > 3 || rollLength > 100) {
          errors.roll = "рулон шире 3 м или длиннее 100 м: нужны метры, например 1.06x10.05";
        } else {
          wallpaper.rollWidthM = rollWidth;
          wallpaper.rollLengthM = rollLength;
        }
      }
    }
    if (params.rapport != null) {
      // «64/32» — так раппорт и смещение печатают на этикетке.
      const [repeatText, shiftText] = params.rapport.split(/\s*\/\s*/);
      const repeat = parseQuantity(repeatText ?? "", "cm");
      const labelShift = shiftText != null ? parseQuantity(shiftText, "cm") : null;
      if (repeat == null || repeat > 300 || (shiftText != null && (labelShift == null || labelShift > 300))) {
        errors.rapport = "ожидается раппорт в сантиметрах: 64 или 64/32";
      } else {
        wallpaper.rapportCm = repeat;
        if (labelShift != null) wallpaper.shiftCm = labelShift;
      }
    }
    const shift = num("shift");
    if (shift != null) wallpaper.shiftCm = shift;
  }

  const sheetKind = kind === "tile" || kind === "floor";
  const sheet: SheetInput = {
    surface: kind === "tile" ? choice("surface", ["floor", "walls"] as const, "floor") : "floor",
    pattern: sheetKind
      ? choice("pattern", ["straight", "diagonal", "herringbone"] as const, "straight")
      : "straight",
    wastePercent: sheetKind ? num("waste") : null,
    packAreaM2: sheetKind ? num("pack_area") : null,
  };

  const paint: PaintInput = { surface: "walls", layers: DEFAULT_LAYERS };
  if (kind === "paint") {
    paint.surface = choice("surface", ["walls", "ceiling", "floor"] as const, "walls");
    paint.layers = num("layers", true) ?? DEFAULT_LAYERS;
    if (params.coverage != null) {
      const range = parseRange(params.coverage);
      if (range == null) errors.coverage = "ожидается число или диапазон м²/л, например 8-11";
      else if (range.worst > 100) errors.coverage = "больше 100 м²/л не бывает: нужен расход в м² на литр";
      else {
        paint.coverageWorstM2 = range.worst;
        paint.coverageBestM2 = range.best;
      }
    }
    paint.containerLitres = num("can");
  }

  // Что не задано и взято по умолчанию — только там, где это влияет на ответ.
  if (touched) {
    const walls = usesWalls(kind, sheet, paint);
    if (walls && height == null) {
      assumptions.push({ param: "height", text: `Высота стен не указана: взята ${fmtNumber(DEFAULT_HEIGHT_M)} м.` });
    }
    if (walls && params.doors == null && params.windows == null && params.openings == null) {
      assumptions.push({ param: "openings", text: "Двери и окна не указаны: стены считаются без проёмов." });
    }
    if (kind === "tile" && params.surface == null) {
      assumptions.push({ param: "surface", text: "Поверхность не указана: считаем пол." });
    }
    if (kind === "paint" && params.surface == null) {
      assumptions.push({ param: "surface", text: "Поверхность не указана: считаем стены." });
    }
    if (kind === "paint" && params.layers == null) {
      assumptions.push({ param: "layers", text: `Число слоёв не указано: взято ${DEFAULT_LAYERS}.` });
    }
    if (sheetKind && params.pattern == null && params.waste == null) {
      assumptions.push({ param: "pattern", text: "Способ укладки не указан: взята прямая." });
    }
  }

  return { kind, room, wallpaper, sheet, paint, touched, params, errors, ignored, assumptions };
}

function usesWalls(kind: CalculatorKind, sheet: SheetInput, paint: PaintInput): boolean {
  return (
    kind === "wallpaper" ||
    (kind === "tile" && sheet.surface === "walls") ||
    (kind === "paint" && paint.surface === "walls")
  );
}

export function calculate(parsed: ParsedQuery): CalcOutcome {
  switch (parsed.kind) {
    case "wallpaper":
      return calculateWallpaper(parsed.room, parsed.wallpaper);
    case "tile":
    case "floor":
      return calculateSheet(parsed.room, parsed.kind, parsed.sheet);
    case "paint":
      return calculatePaint(parsed.room, parsed.paint);
  }
}

/**
 * Расчёт для страницы и API: значение, которое не прочиталось, — не повод
 * подставить своё и ответить. Сначала исправить ввод.
 */
export function evaluate(parsed: ParsedQuery): CalcOutcome {
  if (Object.keys(parsed.errors).length > 0) {
    return { ok: false, kind: parsed.kind, blocker: "invalidInput" };
  }
  return calculate(parsed);
}

/** Что попросить, когда считать не из чего. Агенту — с именами параметров. */
export function blockerMessage(outcome: CalcBlocked, audience: "agent" | "person" = "agent"): string {
  const agent = audience === "agent";
  switch (outcome.blocker) {
    case "missingRoom":
      return agent
        ? "Введите размеры комнаты: длину и ширину (length, width) или площадь (area)."
        : "Введите длину и ширину комнаты или её площадь.";
    case "missingPerimeter":
      return agent
        ? "По площади пола не узнать длину стен. Укажите периметр комнаты (perimeter) или длину и ширину."
        : "По площади пола не узнать длину стен. Укажите периметр или переключитесь на длину и ширину.";
    case "missingInputs":
      return "Не хватает данных для расчёта: проверьте число слоёв.";
    case "invalidInput":
      return agent
        ? "Не все параметры прочитались, расчёт не выполнен: исправьте значения из errors."
        : "Исправьте отмеченные поля: пока в них ошибка, расчёт не показываем.";
  }
}

const PATTERN_WORD: Record<LayoutPattern, string> = {
  straight: "прямая",
  diagonal: "по диагонали",
  herringbone: "ёлочкой",
};

const SURFACE_WORD: Record<Surface, string> = { walls: "стены", ceiling: "потолок", floor: "пол" };

function openingText(o: Opening): string {
  const size = `${fmtNumber(o.widthM)} × ${fmtNumber(o.heightM)} м`;
  if (o.kind === "door") return `${plural(o.count, "дверь", "двери", "дверей")} ${size}`;
  if (o.kind === "window") return `${plural(o.count, "окно", "окна", "окон")} ${size}`;
  return o.count > 1 ? `${plural(o.count, "проём", "проёма", "проёмов")} ${size}` : `проём ${size}`;
}

/**
 * С какими данными посчитано, одной строкой: «Комната 4 × 3 м, высота 2,7 м;
 * рулон 1,06 × 10,05 м, раппорт 64 см». Пересказ HTML в текст выбрасывает
 * значения полей, и без этой строки ни агент, ни человек с распечаткой не
 * сверят, о какой комнате ответ.
 */
export function describeInput(parsed: ParsedQuery): string {
  const { room, kind } = parsed;
  const parts: string[] = [];
  if (room.areaM2 != null) {
    parts.push(`площадь пола ${fmtArea(room.areaM2)}`);
    if (room.perimeterM != null) parts.push(`периметр ${fmtLength(room.perimeterM)}`);
  } else if (room.lengthM > 0 || room.widthM > 0) {
    parts.push(`комната ${fmtNumber(room.lengthM)} × ${fmtNumber(room.widthM)} м`);
    if (room.perimeterM != null) parts.push(`периметр ${fmtLength(room.perimeterM)}`);
  }
  if (usesWalls(kind, parsed.sheet, parsed.paint)) {
    parts.push(`высота ${fmtLength(room.heightM)}`);
    if (room.openings.length > 0) parts.push(room.openings.map(openingText).join(", "));
  }

  const material: string[] = [];
  if (kind === "wallpaper") {
    const w = parsed.wallpaper;
    material.push(
      w.rollWidthM != null && w.rollLengthM != null
        ? `рулон ${fmtNumber(w.rollWidthM)} × ${fmtNumber(w.rollLengthM)} м`
        : "размер рулона не указан",
    );
    if (w.rapportCm != null) {
      const shift = w.shiftCm ?? 0;
      material.push(
        w.rapportCm > 0
          ? `раппорт ${fmtNumber(w.rapportCm, 1)} см${shift > 0 ? ` со смещением ${fmtNumber(shift, 1)} см` : ""}`
          : "без подгонки рисунка",
      );
    }
  } else if (kind === "tile" || kind === "floor") {
    const s = parsed.sheet;
    if (kind === "tile") material.push(SURFACE_WORD[s.surface]);
    material.push(
      s.wastePercent != null ? `запас ${fmtNumber(s.wastePercent, 1)} %` : `укладка ${PATTERN_WORD[s.pattern]}`,
    );
    material.push(s.packAreaM2 != null ? `в упаковке ${fmtArea(s.packAreaM2)}` : "площадь упаковки не указана");
  } else {
    const p = parsed.paint;
    material.push(SURFACE_WORD[p.surface], plural(p.layers, "слой", "слоя", "слоёв"));
    material.push(
      p.coverageWorstM2 != null
        ? `расход ${fmtNumber(p.coverageWorstM2, 1)}${p.coverageBestM2 != null ? `–${fmtNumber(p.coverageBestM2, 1)}` : ""} м²/л`
        : "расход не указан",
    );
    material.push(p.containerLitres != null ? `банка ${fmtNumber(p.containerLitres)} л` : "объём банки не указан");
  }
  const text = [parts.join(", "), material.join(", ")].filter(Boolean).join("; ");
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : "";
}

// ─── Параметры в пути: `/calculators/tile/4/3/surface-walls` ────────────────

/**
 * Тот же расчёт без `?` в адресе (2026-12-03). Алиса открывает страницы
 * читалкой, которая отбрасывает строку запроса: `/calculators/tile?length=4…`
 * приходил к ней пустой формой, а JSON — пустотой. Ей нужен путь, по которому
 * сервер уже посчитал и вписал ответ в HTML.
 *
 * Сегменты после вида калькулятора:
 * - голые числа — длина, ширина, высота по порядку: `/tile/4/3`, `/wallpaper/4/3/2.7`;
 *   единицы при числе понимаются так же, как в `?` («270см»);
 * - размеры через «x» — то же одним сегментом: `/wallpaper/4x3x2.7`;
 * - `имя-значение` (или `имя=значение`, `имя:значение`) — любой параметр
 *   под основным именем или синонимом: `pack_area-1.44`, `coverage-8-11`,
 *   `roll-1.06x10.05`. Делит первый разделитель, так что диапазон `8-11` цел;
 * - значение перечисления без имени: `walls`, `diagonal`, «стены», «ёлочка».
 * Чего разбор не понял, попадает в `ignored`, как неизвестный `?`-параметр:
 * не угадываем.
 *
 * Параметры `?` тоже читаются (путь важнее), так что старые ссылки работают.
 */
const PATH_SLOTS = ["length", "width", "height"] as const;
const NAMED_SEGMENT = /^([a-z][a-z0-9_]*)[-=:](.+)$/i;
const DIMS_SEGMENT = /^[\d.,]+[^xх×*]*([xх×*][\d.,]+[^xх×*]*)+$/i;

/** Сегмент пути как написан: Next отдаёт его то раскодированным, то нет. */
function decodeSegment(segment: string): string {
  try {
    return decodeURIComponent(segment).trim();
  } catch {
    return segment.trim();
  }
}

/** Сегменты пути → параметры под теми именами, что поймёт `parseCalculatorQuery`. */
export function queryFromPath(
  kind: CalculatorKind,
  segments: readonly string[],
): { query: Record<string, string>; unread: string[] } {
  const specs = CALCULATOR_PARAMS[kind];
  const canonical = new Map<string, string>();
  for (const spec of specs) {
    canonical.set(spec.name, spec.name);
    for (const alias of spec.aliases ?? []) canonical.set(alias, spec.name);
  }
  if (kind === "wallpaper") {
    for (const name of ["roll_width", "roll_width_m", "roll_length", "roll_length_m"]) canonical.set(name, name);
  }

  const query: Record<string, string> = {};
  const positional: string[] = [];
  const unread: string[] = [];
  for (const raw of segments) {
    const segment = decodeSegment(raw);
    if (!segment) continue;
    const named = NAMED_SEGMENT.exec(segment);
    if (named && canonical.has(named[1].toLowerCase())) {
      query[named[1].toLowerCase()] = named[2];
      continue;
    }
    const word = segment.toLowerCase();
    const choice = specs.find(
      (spec) => spec.enum != null && (spec.enum.includes(word) || spec.enum.includes(VALUE_ALIASES[spec.name]?.[word] ?? "")),
    );
    if (choice) {
      query[choice.name] = segment;
      continue;
    }
    if (DIMS_SEGMENT.test(segment)) {
      positional.push(...segment.split(/\s*[xх×*]\s*/i));
      continue;
    }
    if (/^[\d.,]/.test(segment)) {
      positional.push(segment);
      continue;
    }
    unread.push(segment);
  }

  // Позиции занимают то, что не названо по имени: `/4/3/height-3` — не ошибка.
  const taken = new Set(Object.keys(query).map((key) => canonical.get(key)));
  const free = PATH_SLOTS.filter((slot) => !taken.has(slot));
  positional.forEach((value, index) => {
    const slot = free[index];
    if (slot) query[slot] = value;
    else unread.push(`${value} (лишний размер: по порядку идут только длина, ширина, высота)`);
  });
  return { query, unread };
}

/** Разбор адреса с путём: путь важнее `?`, непонятые сегменты — в `ignored`. */
export function parseCalculatorPath(
  kind: CalculatorKind,
  segments: readonly string[],
  search: Query = {},
): ParsedQuery {
  const { query, unread } = queryFromPath(kind, segments);
  const parsed = parseCalculatorQuery(kind, { ...search, ...query });
  return unread.length > 0 ? { ...parsed, ignored: [...parsed.ignored, ...unread] } : parsed;
}

/**
 * Адрес расчёта путём: `/calculators/tile/2.4/1.7/2.5/surface-walls/doors-1`.
 * Длина, ширина и высота — позициями (высота только после обеих), остальное —
 * `имя-значение` в порядке `CALCULATOR_PARAMS`. Десятичная запятая становится
 * точкой: в адресе запятая — `%2C`. Раппорт «64/32» делится на `rapport` и
 * `shift`: косая черта разрезала бы путь.
 */
export function calculatorPath(kind: CalculatorKind, params: Record<string, string>): string {
  const clean = (value: string) => value.trim().replace(/(\d),(\d)/g, "$1.$2");
  const rest: Record<string, string> = {};
  for (const [key, value] of Object.entries(params)) {
    if (value != null && value.trim()) rest[key] = clean(value);
  }
  const segments: string[] = [];
  if (rest.length != null && rest.width != null) {
    segments.push(rest.length, rest.width);
    delete rest.length;
    delete rest.width;
    if (rest.height != null) {
      segments.push(rest.height);
      delete rest.height;
    }
  }
  if (rest.rapport?.includes("/")) {
    const [repeat, shift] = rest.rapport.split(/\s*\/\s*/);
    rest.rapport = repeat;
    if (rest.shift == null && shift) rest.shift = shift;
  }
  for (const spec of CALCULATOR_PARAMS[kind]) {
    const value = rest[spec.name];
    if (value != null) segments.push(`${spec.name}-${value}`);
  }
  return `/calculators/${kind}${segments.map((segment) => `/${encodeURIComponent(segment)}`).join("")}`;
}

const MATERIAL_WORD: Record<CalculatorKind, string> = {
  wallpaper: "Обоев",
  tile: "Плитки",
  floor: "Напольного покрытия",
  paint: "Краски",
};

/**
 * Ответ словами для начала страницы: «Плитки нужно: 14 упаковок. Посчитано для:
 * …». Его читают те, кто берёт со страницы только текст (читалки ассистентов,
 * превью ссылок), поэтому всё нужное — в нём: ответ, исходные данные, что
 * взято по умолчанию, а при неудаче — какой параметр поправить. Пусто, пока в
 * адресе нет ни одного параметра.
 */
export function answerText(parsed: ParsedQuery, outcome: CalcOutcome): string[] {
  if (!parsed.touched && parsed.ignored.length === 0) return [];
  const lines: string[] = [];
  if (outcome.ok) {
    lines.push(`${MATERIAL_WORD[parsed.kind]} нужно: ${outcome.summary}.`);
    const input = describeInput(parsed);
    if (input) lines.push(`Посчитано для: ${input.charAt(0).toLowerCase()}${input.slice(1)}.`);
    lines.push(...parsed.assumptions.map((item) => item.text));
    if (outcome.mode === "area") {
      lines.push(
        parsed.kind === "wallpaper"
          ? "Чтобы получить число рулонов, добавьте в адрес размер рулона: /roll-1.06x10.05."
          : parsed.kind === "paint"
            ? "Чтобы получить число банок, добавьте в адрес расход и объём банки: /coverage-8-11/can-9."
            : "Чтобы получить число упаковок, добавьте в адрес площадь упаковки: /pack_area-1.44.",
      );
    }
  } else {
    lines.push(
      outcome.blocker === "invalidInput"
        ? "Расчёт не выполнен: не все значения в адресе прочитались."
        : blockerMessage(outcome),
    );
    for (const [name, reason] of Object.entries(parsed.errors)) {
      lines.push(`${name} = «${parsed.params[name] ?? ""}»: ${reason}.`);
    }
  }
  if (parsed.ignored.length > 0) lines.push(`Не поняли в адресе: ${parsed.ignored.join(", ")}.`);
  return lines;
}
