/**
 * Мастер настройки профиля специалиста — шаги, снимок формы и сохранение.
 *
 * Порт `services/frontend/static/js/expert-setup.js` (801 строка на голом DOM)
 * и `templates/experts/setup.html`. Переносится поведение, а не файл.
 *
 * Своих ручек у мастера нет ни одной: он заполняет ту же карточку специалиста,
 * что и `/expert/profile`, теми же полями и с теми же пределами. Поэтому адреса
 * берутся из `EXPERT_API`, а лимиты, справочники и проверка портрета — из
 * `lib/expert-profile.ts`. Второй набор констант означал бы, что счётчик в
 * мастере обещает 300 символов ФИО, а профиль рядом — 255; ровно так и было в
 * старом шаблоне.
 *
 * Шесть шагов и их номера менять нельзя. По этим номерам api-server считает
 * воронку онбординга (`step: int = Field(..., ge=1, le=6)` в
 * `app/models/onboarding.py`), и админский отчёт сравнивает сегодняшние заходы
 * с прошлогодними. Сдвинув «Фото» с второго места на третье, мы не переставим
 * шаг, а испортим ряд чисел, по которому уже принимали решения.
 */

import { apiFetch, errorFrom } from "./auth-client";
import type { City } from "./cities";
import type { Contact } from "./contacts";
import {
  EXPERT_API,
  collectContacts,
  type SpecialistProfile,
} from "./expert-profile";

/** Что человек набрал в мастере. Поля те же, что в форме профиля. */
export type SetupForm = {
  fullName: string;
  specializationIds: number[];
  /** Строкой: пустое поле — «не указан», а `0` — это ноль лет. */
  experience: string;
  isNationwide: boolean;
  cities: City[];
  phone: string;
  email: string;
  contacts: Contact[];
  about: string;
};

export const EMPTY_SETUP_FORM: SetupForm = {
  fullName: "",
  specializationIds: [],
  experience: "",
  isNationwide: false,
  cities: [],
  phone: "",
  email: "",
  contacts: [],
  about: "",
};

export type StepNumber = 1 | 2 | 3 | 4 | 5 | 6;

export const TOTAL_STEPS = 6;

/**
 * Шаг: короткое имя для полосы прогресса и заголовок вопроса.
 *
 * Коротких имён шесть, и на полосе они больше не подписаны все сразу. Шесть
 * подписей по 16% ширины — это шесть слов в 360 точках: на телефоне читалось
 * «Имя Фото Проф… Лок… Конт… О се…», то есть не читалось. Подписан только
 * текущий шаг, а остальные говорят цветом, что пройдено, а что нет.
 */
export type StepMeta = {
  step: StepNumber;
  /** Подпись под полосой прогресса. */
  name: string;
  /** Вопрос в заголовке карточки. */
  title: string;
  /** Строка под вопросом: зачем это спрашивают. */
  sub: string;
  /** Можно ли пройти мимо. Мимо имени нельзя: без него карточки не существует. */
  optional: boolean;
};

export const SETUP_STEPS: StepMeta[] = [
  {
    step: 1,
    name: "Имя",
    title: "Как вас зовут?",
    sub: "Это имя увидят клиенты в вашей карточке. Настоящее имя вызывает больше доверия.",
    optional: false,
  },
  {
    step: 2,
    name: "Фото",
    title: "Добавьте фото",
    sub: "Профиль с фотографией открывают заметно чаще, чем профиль с серым кружком.",
    optional: true,
  },
  {
    step: 3,
    name: "Профессия",
    title: "Чем вы занимаетесь",
    sub: "По профессии вас находят в поиске. Опыт можно не указывать.",
    optional: true,
  },
  {
    step: 4,
    name: "Города",
    title: "Где вы работаете",
    sub: "Клиенты ищут специалистов рядом с собой.",
    optional: true,
  },
  {
    step: 5,
    name: "Связь",
    title: "Как с вами связаться",
    sub: "Эти данные видны на вашей странице. Хотя бы один способ стоит оставить.",
    optional: true,
  },
  {
    step: 6,
    name: "О себе",
    title: "Расскажите о себе",
    sub: "Пара абзацев о том, что вы делаете и как работаете.",
    optional: true,
  },
];

// ─── Аналитика онбординга ──────────────────────────────────────

export type OnboardingAction = "started" | "completed" | "skipped" | "abandoned";

/**
 * Отметка о шаге. Ответ не ждём и ошибку глотаем: это счётчик для отчёта, а не
 * часть заполнения профиля, и падать из-за него человеку посреди мастера не за
 * что.
 */
export function trackOnboarding(step: number, action: OnboardingAction): void {
  void apiFetch("/api/onboarding/event", {
    method: "POST",
    body: { step, action },
  }).catch(() => {});
}

// ─── Сохранение ────────────────────────────────────────────────

/**
 * Есть ли карточка на сервере — три ответа, а не два.
 *
 * `loadProfile` из профиля отвечает `null` и на 404, и на молчание сервера:
 * там разницы нет, экран в обоих случаях показывает «не удалось загрузить».
 * Здесь разница решающая. 404 — это нормальное начало мастера, карточку надо
 * создавать; молчание — это неизвестность, и приняв её за 404, мастер отправил
 * бы POST поверх уже существующего профиля. Поэтому у мастера свой опрос.
 */
export type ProfileProbe =
  | { status: "absent" }
  | { status: "found"; profile: SpecialistProfile }
  | { status: "unknown" };

export async function probeProfile(): Promise<ProfileProbe> {
  const response = await apiFetch(EXPERT_API.profile);
  if (!response) return { status: "unknown" };
  if (response.status === 404) return { status: "absent" };
  if (!response.ok) return { status: "unknown" };
  const data = await response.json().catch(() => null);
  if (!data) return { status: "unknown" };
  return { status: "found", profile: data as SpecialistProfile };
}

/**
 * Создать карточку специалиста. Есть только у мастера: профиль правит уже
 * существующую и создавать ничего не умеет.
 *
 * Ответ нужен целиком: в нём приезжает роль (`expert` / `master`), а без неё
 * нельзя спросить справочник специализаций — список без фильтра предложил бы
 * мастеру профессии дизайнера.
 */
export async function createProfile(fullName: string): Promise<SpecialistProfile> {
  const response = await apiFetch(EXPERT_API.profile, {
    method: "POST",
    body: { full_name: fullName },
  });
  if (!response || !response.ok) {
    throw new Error(await errorFrom(response, "Не удалось создать профиль"));
  }
  return (await response.json()) as SpecialistProfile;
}

async function patchProfile(body: Record<string, unknown>, fallback: string): Promise<void> {
  const response = await apiFetch(EXPERT_API.profile, { method: "PATCH", body });
  if (!response || !response.ok) throw new Error(await errorFrom(response, fallback));
}

/**
 * Сохранить один шаг.
 *
 * `saved` — то, что уже лежит на сервере. Сравнение с ним нужно потому, что по
 * мастеру ходят и назад: без него возврат на шаг с городами переписывал бы
 * список теми же городами, а повторная привязка специализации отвечает 409.
 *
 * Ошибку бросаем, а не глотаем, как это делал оригинал. Там любой отказ
 * сервера, кроме шага с именем, уходил в `catch (_) {}`, мастер вёл дальше, и
 * человек узнавал о потерянных городах через неделю — из письма «вас никто не
 * находит». Здесь шаг не пропускает вперёд, а «Пропустить» рядом остаётся: из
 * мастера всегда есть выход, но молчаливой потери набранного нет.
 */
export async function saveStep(
  step: StepNumber,
  form: SetupForm,
  saved: SetupForm,
): Promise<void> {
  switch (step) {
    case 1:
      // Шаг 1 сохраняется отдельно (`createProfile` либо PATCH): до него
      // карточки может не быть вовсе. Имя без изменений не переписываем: возврат
      // на первый шаг и «Далее» — обычное движение по мастеру, а не правка.
      if (form.fullName.trim() !== saved.fullName.trim()) {
        await patchProfile({ full_name: form.fullName.trim() }, "Не удалось сохранить имя");
      }
      return;

    case 2:
      // Портрет уезжает файлом, и делает это экран: FormData собирается там,
      // где лежит выбранный файл.
      return;

    case 3: {
      // Ручки «поставить список» у сервера нет, есть привязать и отвязать по
      // одной. Отвязываем раньше, чем привязываем: лимит в три специализации
      // считается на сервере, и замена третьей на другую иначе упирается в него
      // на середине. То же правило, что в сохранении профиля.
      const removed = saved.specializationIds.filter((id) => !form.specializationIds.includes(id));
      const added = form.specializationIds.filter((id) => !saved.specializationIds.includes(id));
      for (const id of removed) {
        const response = await apiFetch(EXPERT_API.specialization(id), { method: "DELETE" });
        if (!response || (!response.ok && response.status !== 204)) {
          throw new Error(await errorFrom(response, "Не удалось изменить профессию"));
        }
      }
      for (const id of added) {
        const response = await apiFetch(EXPERT_API.specialization(id), {
          method: "POST",
          body: {},
        });
        if (!response || !response.ok) {
          throw new Error(await errorFrom(response, "Не удалось изменить профессию"));
        }
      }
      if (form.experience !== saved.experience) {
        await patchProfile(
          { experience_years: form.experience === "" ? null : Number(form.experience) },
          "Не удалось сохранить опыт работы",
        );
      }
      return;
    }

    case 4: {
      if (form.isNationwide !== saved.isNationwide) {
        await patchProfile({ is_nationwide: form.isNationwide }, "Не удалось сохранить географию");
      }
      if (!sameCityIds(form.cities, saved.cities)) {
        const response = await apiFetch(EXPERT_API.cities, {
          method: "PUT",
          body: { city_ids: form.cities.map((city) => city.id) },
        });
        if (!response || !response.ok) {
          throw new Error(await errorFrom(response, "Не удалось сохранить города"));
        }
      }
      return;
    }

    case 5: {
      if (form.phone.trim() !== saved.phone.trim() || form.email.trim() !== saved.email.trim()) {
        await patchProfile(
          { phone_number: form.phone.trim(), email: form.email.trim() },
          "Не удалось сохранить телефон и почту",
        );
      }
      const next = collectContacts(form.contacts);
      const before = collectContacts(saved.contacts);
      if (!sameContactList(next, before)) {
        const response = await apiFetch(EXPERT_API.contacts, {
          method: "PUT",
          body: { contacts: next },
        });
        if (!response || !response.ok) {
          throw new Error(await errorFrom(response, "Не удалось сохранить способы связи"));
        }
      }
      return;
    }

    case 6:
      if (form.about.trim() !== saved.about.trim()) {
        await patchProfile({ about: form.about.trim() }, "Не удалось сохранить описание");
      }
      return;
  }
}

function sameCityIds(left: City[], right: City[]): boolean {
  if (left.length !== right.length) return false;
  const ids = new Set(right.map((city) => city.id));
  return left.every((city) => ids.has(city.id));
}

function sameContactList(left: Contact[], right: Contact[]): boolean {
  return (
    left.length === right.length &&
    left.every((item, index) => item.name === right[index].name && item.value === right[index].value)
  );
}

/**
 * Заполнен ли шаг. От этого зависит только подпись кнопки: «Далее» у шага, где
 * что-то набрано, и «Пропустить» у пустого.
 *
 * Кнопка «Далее» больше не гаснет на пустом шаге, и это осознанная правка.
 * В оригинале на четырёх шагах из шести главная кнопка была выключена до
 * первого ввода, а рядом стояла живая «Пропустить» — то есть выключенной
 * оказывалась ровно та кнопка, на которую человек смотрит. Выключенная кнопка
 * ничего не объясняет, а объяснять тут нечего: шаг и правда необязательный.
 */
export function stepFilled(step: StepNumber, form: SetupForm, hasAvatar: boolean): boolean {
  switch (step) {
    case 1:
      return form.fullName.trim().length > 0;
    case 2:
      return hasAvatar;
    case 3:
      return form.specializationIds.length > 0 || form.experience.trim() !== "";
    case 4:
      return form.isNationwide || form.cities.length > 0;
    case 5:
      return (
        form.phone.trim() !== "" ||
        form.email.trim() !== "" ||
        collectContacts(form.contacts).length > 0
      );
    case 6:
      return form.about.trim() !== "";
  }
}
