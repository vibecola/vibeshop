"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useMemo, useRef } from "react";

/**
 * Отбор списка живёт в адресе, а не в `useState`.
 *
 * Пока фильтры компаний, специалистов, товаров, обращений и модерации лежали в
 * состоянии компонента, возврат из карточки терял поиск, вкладку и страницу;
 * ссылку «на проверке, третья страница» нельзя было переслать; «Назад» в
 * браузере вёл не туда, где были. Заказы и журнал держали отбор в адресе с
 * самого начала (`router.replace` с патчем), этот хук — то же правило для
 * остальных, чтобы каждый экран не писал разбор адреса заново.
 *
 * Как устроено:
 * - `parse` собирает состояние из `URLSearchParams`; отсутствующий или
 *   чужой параметр даёт значение по умолчанию, и это делает `parse`, а не
 *   хук: у каждого списка свои допустимые значения;
 * - `serialize` раскладывает состояние по параметрам; пустая строка и
 *   `undefined` в адрес не попадают, чтобы «фильтр по умолчанию» и «адрес без
 *   параметров» были одним и тем же адресом;
 * - установка идёт через `router.replace`, а не `push`: каждая буква поиска
 *   в истории сделала бы «Назад» бесполезным. Прокрутка не трогается.
 *
 * Функциональная форма установки (`set((prev) => ...)`) считает `prev` по
 * ТЕКУЩЕМУ адресу, а не по замыканию: две правки подряд в одном кадре не
 * потеряют друг друга. Сам `useSearchParams` требует, чтобы страница была
 * динамической; все экраны админки объявлены `force-dynamic`.
 */
export function useUrlQuery<T extends object>(codec: {
  parse: (params: URLSearchParams) => T;
  serialize: (state: T) => Record<string, string | number | boolean | null | undefined>;
}): [T, (next: T | ((prev: T) => T)) => void] {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();

  // Строка адреса целиком — зависимость: разобранный объект пересоздаётся на
  // каждый рендер и в зависимостях дал бы бесконечный цикл.
  const key = searchParams.toString();
  const state = useMemo(() => codec.parse(new URLSearchParams(key)), [key, codec]);

  const latest = useRef({ state, key });
  latest.current = { state, key };

  const set = useCallback(
    (next: T | ((prev: T) => T)) => {
      const value =
        typeof next === "function" ? (next as (prev: T) => T)(latest.current.state) : next;
      // Чужие параметры остаются: на одном адресе бывают два владельца
      // (вкладка платежей и отбор внутри неё), и каждый переписывает только
      // свои ключи — те, что вернул его `serialize`, включая пустые.
      const params = new URLSearchParams(latest.current.key);
      const owned = codec.serialize(value);
      for (const name of Object.keys(owned)) params.delete(name);
      for (const [name, raw] of Object.entries(owned)) {
        if (raw === undefined || raw === null || raw === "" || raw === false) continue;
        params.set(name, String(raw));
      }
      const query = params.toString();
      if (query === latest.current.key) return;
      // Следующая функциональная правка в том же кадре читает уже новый адрес.
      latest.current = { state: value, key: query };
      router.replace(query ? `${pathname}?${query}` : pathname, { scroll: false });
    },
    [codec, pathname, router],
  );

  return [state, set];
}

/** Число из адреса: страница не бывает меньше единицы и не бывает буквами. */
export function pageParam(params: URLSearchParams, name = "page"): number {
  const value = Number(params.get(name));
  return Number.isInteger(value) && value > 1 ? value : 1;
}

/** Одно из перечисленных значений, иначе первое: чужое слово в адресе не роняет экран. */
export function oneOf<const T extends readonly string[]>(
  params: URLSearchParams,
  name: string,
  allowed: T,
  fallback: T[number] = allowed[0],
): T[number] {
  const value = params.get(name);
  return value !== null && (allowed as readonly string[]).includes(value) ? value : fallback;
}
