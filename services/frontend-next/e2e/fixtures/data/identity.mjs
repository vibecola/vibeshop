/**
 * Кто ходит по сайту в прогоне: компания, специалист, админ.
 *
 * Одна личность на все маршруты. Разведя её по файлам разделов, мы получили бы
 * две правды об одной компании — ровно ту вторую копию, от которой в этом
 * сервисе отказываются везде, и тест начал бы сторожить расхождение, которого
 * в проде не бывает.
 *
 * Поля взяты из типов `User`, `Company` и `Specialist` в `src/lib/session.ts`
 * и из `UserResponse` в api-server, а не написаны по виду экрана.
 */

export const COMPANY_ID = 7;
export const SPECIALIST_ID = 3;

/**
 * `name` обязано быть непустым: пустое имя означает «онбординг не пройден», и
 * `requireCompanyUser` уводит на `/company/setup` ещё до любого экрана.
 *
 * `is_verified`/`is_published` — не `null`: `null` там значит «спросить не
 * удалось», и страницы рисуют по нему баннеры о невидимости профиля.
 */
export const company = {
  id: COMPANY_ID,
  name: "Мебельный дом",
  logo: null,
  logo_url: null,
  description: null,
  contacts: [],
  cities: [],
  is_nationwide: false,
  work_days: [],
  is_verified: true,
  is_published: true,
};

/** Компания, не прошедшая онбординг: гейт обязан увести её в мастер настройки. */
export const companyWithoutName = { ...company, name: null };

export const companyUser = {
  id: 42,
  user_type: "company",
  deleted_at: null,
  email: "shop@example.test",
  username: "shop",
};

export const specialistUser = {
  id: 43,
  user_type: "specialist",
  deleted_at: null,
  email: "expert@example.test",
  username: "expert",
};

export const adminUser = {
  id: 1,
  user_type: "admin",
  deleted_at: null,
  email: "admin@example.test",
  username: "admin",
};

/**
 * Аккаунт, удалённый уже после выдачи куки.
 *
 * Не то же самое, что 404 на `/api/users/me`: там сессия ссылается на
 * несуществующего человека и путь один — на вход. Здесь человек есть, и у него
 * своя страница `/account-disabled`.
 */
export const deletedUser = { ...companyUser, deleted_at: "2026-09-01T10:00:00Z" };

/**
 * Карточка специалиста. `full_name` непустое — иначе гейт считает онбординг
 * незавершённым и уводит на `/expert/setup`.
 *
 * `role` здесь `expert`. У `master` часть разделов кабинета закрыта
 * (`MASTER_BLOCKED_ROUTES` в `session.ts`), и это отдельный сценарий.
 */
export const specialist = {
  id: SPECIALIST_ID,
  full_name: "Анна Северова",
  role: "expert",
  avatar: null,
  avatar_thumbnail: null,
  is_verified: true,
  is_published: true,
  cities: [{ id: 1, name: "Санкт-Петербург" }],
};

export const masterSpecialist = { ...specialist, role: "master" };

/** Онбординг не начинался: карточка есть, имени нет. */
export const specialistWithoutName = { ...specialist, full_name: null };

/** Кого отдавать на `/api/users/me` по имени роли из сценария. */
export const usersByRole = {
  company: companyUser,
  specialist: specialistUser,
  admin: adminUser,
};
