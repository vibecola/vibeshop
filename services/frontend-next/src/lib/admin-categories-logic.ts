/**
 * Чистая логика экрана `/admin/categories`: кто уже держит имя категории.
 *
 * Отдельно от `admin-categories.ts` потому, что тот тянет `auth-client` и
 * Typesense, а это проверяет `node --test` без сборки
 * (`tests/admin-categories.test.mjs`). Поэтому импорты здесь только
 * `import type`: Node их стирает, а рантайм-импорт утащил бы весь клиент.
 *
 * Зачем это вообще нужно. Имя категории уникально на весь каталог, и с
 * миграции 167 — без учёта регистра (`uq_categories_name_lower`). До неё
 * «Клей» и «клей» были для базы разными, и этим обходили отказ: так в каталоге
 * появились «клей», «наклейки» и «лепной декор». Держать имя при этом может
 * строка, которой в дереве не видно: ожидающее предложение чужой компании.
 *
 * Проверка здесь предупреждает до отправки, а не заменяет сервер: он отвечает
 * тем же правилом и вдобавок называет держателя словами. Совпадение условий
 * обязательно, иначе форма обещает одно, а сервер делает другое.
 *
 * Надгробия объединения функция не видит: в браузер они не приезжают вовсе.
 * После миграции 167 они и не держат имён, так что видеть их больше незачем.
 */

import type { AdminCategory, CategorySuggestion } from "./admin-categories";

/** Категории хватает имени: путь до неё экран достроит сам. */
type NamedCategory = Pick<AdminCategory, "id" | "name">;

type NamedSuggestion = Pick<CategorySuggestion, "id" | "name" | "company_name" | "created_at">;

export type NameHolder =
  | { kind: "category"; id: number; name: string }
  | {
      kind: "suggestion";
      id: number;
      name: string;
      company: string | null;
      createdAt: string | null;
    };

/** Имя, приведённое к тому виду, в котором его сравнивает человек. */
function normalize(name: string): string {
  return name.trim().toLowerCase();
}

/**
 * Все строки, которые уже носят это имя.
 *
 * Возвращается список, а не первый попавшийся: на проде есть пары вроде
 * ожидающего «Лепной декор» и живого «лепной декор», и назвать человеку одного
 * держателя из двух значит отправить его чинить половину проблемы.
 *
 * `ignoreIds` — то, что не считается конфликтом: сама редактируемая категория и
 * предложение, взамен которого создают новую. Без этого форма ругалась бы на
 * саму себя при сохранении без переименования.
 */
export function findNameHolders(
  name: string,
  categories: NamedCategory[],
  suggestions: NamedSuggestion[],
  ignoreIds: number[] = [],
): NameHolder[] {
  const needle = normalize(name);
  if (!needle) return [];

  const ignored = new Set(ignoreIds);
  const holders: NameHolder[] = [];

  for (const category of categories) {
    if (ignored.has(category.id)) continue;
    if (normalize(category.name) !== needle) continue;
    holders.push({ kind: "category", id: category.id, name: category.name });
  }

  for (const suggestion of suggestions) {
    if (ignored.has(suggestion.id)) continue;
    if (normalize(suggestion.name) !== needle) continue;
    holders.push({
      kind: "suggestion",
      id: suggestion.id,
      name: suggestion.name,
      company: suggestion.company_name,
      createdAt: suggestion.created_at,
    });
  }

  return holders;
}

/**
 * Товары ветки, которых нет на витрине, но которые держат категорию.
 *
 * Дерево показывало одно число — опубликованные товары. Удаление держит другой
 * набор: все живые, включая снятые с публикации. Отсюда «0 тов.» на экране
 * рядом с отказом сервера «в ней есть товары».
 *
 * Отрицательного не бывает: после сохранения экран чинит узел на месте, и пара
 * чисел на мгновение расходится. Отсутствующее число считается нулём, потому
 * что ответ на `POST` и `PATCH` счётчиков не несёт вовсе.
 */
export function hiddenProducts(
  published: number | undefined,
  live: number | undefined,
): number {
  return Math.max(0, (live ?? 0) - (published ?? 0));
}
