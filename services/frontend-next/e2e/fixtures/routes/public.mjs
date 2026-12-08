/**
 * Публичные сущности за короткими ссылками и партнёрский счётчик.
 *
 * Сюда ходит СЕРВЕР, а не браузер: карточку для превью в мессенджере собирает
 * `generateMetadata`, и до браузера дело не доходит вовсе. Значит и проверять
 * её надо ответом сервера — так эти маршруты и используются.
 *
 * `is_published: false` тут не косметика: непубличная сущность обязана
 * притворяться отсутствующей. Разворачивать имя и фото скрытой компании в чужом
 * чате мы не должны, и `loadPublicEntity` отсекает её раньше метаданных.
 */

const published = {
  id: 101,
  name: "Стол дубовый «Ясень»",
  price: 1_890_000,
  unit: "шт",
  old_price: null,
  images: [],
  company: { name: "Мебельный дом" },
  is_published: true,
  is_active: true,
};

const hidden = { ...published, id: 102, name: "Скрытый стол", is_published: false };

const article = {
  id: 5,
  title: "Как выбрать столешницу",
  slug: "stoleshnica",
  cover_url: null,
  is_published: true,
};

/** Коды, на которые фикстура отвечает. Всё прочее — 404, как и настоящий сервер. */
const FOUND = "found";
const HIDDEN = "hidden";

export function handle({ path, method, json, state }) {
  if (method === "POST" && path === "/api/am-click") {
    // Партнёрский счётчик. Редирект обязан уходить и без него: наш аптайм не
    // должен становиться аптаймом чужих креативов.
    if (state.referral === "down") return json(503, { detail: "нет связи" });
    return json(200, { company_name: "Мебельный дом" });
  }

  if (method !== "GET") return false;

  const entity = /^\/api\/(products|companies|specialists|interiors|videos)\/([^/]+)$/.exec(path);
  if (entity) {
    const [, , code] = entity;
    if (code === HIDDEN) return json(200, hidden);
    if (code !== FOUND) return json(404, { detail: "нет такого" });
    return json(200, published);
  }

  const found = /^\/api\/articles\/([^/]+)$/.exec(path);
  if (found) {
    if (found[1] === "unavailable") return json(503, { detail: "нет связи" });
    if (found[1] !== FOUND) return json(404, { detail: "нет такой" });
    return json(200, article);
  }

  return false;
}
