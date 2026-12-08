/**
 * Координаты точки продаж, введённые руками.
 *
 * Нужны там, где DaData знает адрес, но не знает, где он стоит (`qc_geo: 5`):
 * придорожные «тер автодорога …, 2-й км, д 28», дома, которых нет в ФИАС.
 * Карты в кабинете нет — бесплатный JS API Яндекса не разрешён за закрытой
 * регистрацией, — поэтому человек берёт точку в Яндекс Картах сам и вставляет
 * сюда то, что там удобнее скопировать: пару чисел из карточки места или
 * ссылку. Город сервер выводит из точки, как и для точки из подсказки.
 *
 * Порядок в паре — «широта, долгота», как их показывает карточка Яндекса. В
 * ссылках Яндекса наоборот (`pt=`/`ll=` — долгота первой), Google пишет
 * `@широта,долгота`. Файл без рантайм-импортов: тест берёт его Node напрямую.
 */

export type ParsedCoordinates =
  | { ok: true; lat: number; lon: number; swapped: boolean }
  | { ok: false; error: string };

const NUMBER = String.raw`-?\d{1,3}(?:\.\d+)?`;
const PAIR = new RegExp(String.raw`^(${NUMBER})\s*[,;\s]\s*(${NUMBER})$`);
const COMMA_DECIMAL_PAIR = /^(-?\d{1,3},\d+)[\s;]+(-?\d{1,3},\d+)$/;

/** Грубая рамка России: отличает перепутанный порядок от настоящей точки. */
function inRussia(lat: number, lon: number): boolean {
  return lat >= 41 && lat <= 82 && ((lon >= 19 && lon <= 180) || lon <= -169);
}

function valid(lat: number, lon: number): boolean {
  return Number.isFinite(lat) && Number.isFinite(lon) && Math.abs(lat) <= 90 && Math.abs(lon) <= 180;
}

function pairFromUrl(text: string): [number, number] | "short" | null {
  let url: URL;
  try {
    url = new URL(text);
  } catch {
    return null;
  }
  const host = url.hostname.toLowerCase();
  if (host.includes("yandex") || host === "ya.ru") {
    // `whatshere[point]` — точка, по которой нажали; `pt` — метка; `ll` —
    // только центр карты, поэтому последний.
    for (const key of ["whatshere[point]", "pt", "ll"]) {
      const value = url.searchParams.get(key);
      const match = value?.match(new RegExp(String.raw`^(${NUMBER}),(${NUMBER})`));
      if (match) return [Number(match[2]), Number(match[1])];
    }
    return url.pathname.includes("/-/") ? "short" : null;
  }
  if (host.includes("google") || host.endsWith("goo.gl")) {
    const at = decodeURIComponent(url.pathname).match(new RegExp(String.raw`@(${NUMBER}),(${NUMBER})`));
    if (at) return [Number(at[1]), Number(at[2])];
    const q = (url.searchParams.get("q") ?? url.searchParams.get("query") ?? "").trim();
    const match = q.match(PAIR);
    if (match) return [Number(match[1]), Number(match[2])];
    return host.endsWith("goo.gl") || url.pathname.startsWith("/maps/app") ? "short" : null;
  }
  return null;
}

function pairFromText(text: string): [number, number] | null {
  const cleaned = text.replace(/[°]/g, "").replace(/\s+/g, " ").trim();
  const dotted = cleaned.match(PAIR);
  if (dotted) return [Number(dotted[1]), Number(dotted[2])];
  // «47,290363 39,527542» — десятичная запятая, пары разделены пробелом.
  const comma = cleaned.match(COMMA_DECIMAL_PAIR);
  if (comma) return [Number(comma[1].replace(",", ".")), Number(comma[2].replace(",", "."))];
  return null;
}

/** `null` — поле пустое, ругать ещё не за что. */
export function parseCoordinates(input: string): ParsedCoordinates | null {
  const text = input.trim();
  if (!text) return null;

  const fromUrl = /^https?:\/\//i.test(text) ? pairFromUrl(text) : null;
  if (fromUrl === "short") {
    return {
      ok: false,
      error: "В короткой ссылке нет координат. Скопируйте числа из карточки места.",
    };
  }
  const pair = fromUrl ?? pairFromText(text);
  if (!pair) {
    return { ok: false, error: "Не удалось разобрать. Нужно два числа: широта и долгота." };
  }

  const [lat, lon] = pair;
  if (valid(lat, lon) && inRussia(lat, lon)) return { ok: true, lat, lon, swapped: false };
  // Порядок перепутан, если только наоборот точка и попадает в Россию:
  // «39.52, 47.29» как широта-долгота — это Иран, наоборот — Ростов.
  if (valid(lon, lat) && inRussia(lon, lat)) return { ok: true, lat: lon, lon: lat, swapped: true };
  if (!valid(lat, lon)) {
    return { ok: false, error: "Широта — от −90 до 90, долгота — от −180 до 180." };
  }
  return { ok: false, error: "Точка вне России. Проверьте координаты." };
}

/** Ссылка на ту же точку в Яндекс Картах — посмотреть, туда ли она попала. */
export function mapLink(lat: number, lon: number): string {
  return `https://yandex.ru/maps/?pt=${lon},${lat}&z=17&l=map`;
}
