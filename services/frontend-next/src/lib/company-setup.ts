/**
 * Мастер настройки профиля компании — шаги, снимок формы и сохранение.
 *
 * Порт `services/frontend/static/js/company-setup.js` (901 строка на голом DOM)
 * и `templates/companies/setup.html` (NEC-523). Переносится поведение, а не
 * файл: устройство повторяет мастер специалиста (`lib/expert-setup.ts`), потому
 * что вопрос у них один и тот же — «заполнить карточку по шагам, не потеряв
 * набранное между ними».
 *
 * Своих ручек у мастера нет ни одной: он заполняет ту же карточку компании, что
 * и `/profile`, теми же полями и с теми же пределами. Поэтому адреса, лимиты и
 * проверка логотипа берутся из `lib/company-profile.ts`. Второй набор констант
 * означал бы, что счётчик в мастере обещает одно, а сервер принимает другое, —
 * ровно так и было в старом шаблоне, см. ниже.
 *
 * Пять шагов и их номера менять нельзя. По этим номерам api-server считает
 * воронку онбординга (`step: int = Field(..., ge=1, le=6)` в
 * `app/models/onboarding.py`), и админский отчёт сравнивает сегодняшние заходы
 * с прошлыми. Шестой номер занят экраном «готово»: он тоже отмечается как
 * начатый, ровно как это делал `goToStep(6)` в оригинале.
 *
 * ### Что исправлено против оригинала
 *
 * **Адрес со третьего шага убран.** `CompanyUpdate` на api-server не имеет поля
 * `address` вовсе, а pydantic по умолчанию молча выбрасывает лишнее. То есть
 * подсказки DaData, проверка «выберите адрес из списка» и сам ввод работали
 * вхолостую: адрес не сохранялся никогда. На карточке компании его и негде
 * хранить — адрес принадлежит точке продаж (`companies_branches.address_geo`),
 * а точку заводят в профиле, где к ней привязывают телефоны и город. Мастер
 * сущностей не создаёт.
 *
 * **Название проверяется по серверу: от 3 до 50 символов.** В шаблоне стояло
 * `maxlength="300"`, а проверка была одна — «не пусто». Название в два символа
 * и название в 51 получали 422 с английским текстом pydantic прямо в плашке
 * ошибки. Та же беда, из-за которой лимиты профиля считаются по api-server.
 *
 * **Счётчик «О компании» обещает 500, а не 300.** Сервер принимает 500
 * (`CompanyUpdate.about`), и обрезать человека на 300 незачем.
 *
 * **Телефон уезжает в список телефонов, а не контактом с именем «Телефон».**
 * У компании есть своя сущность телефона (`PUT /companies/{id}/phones`) с
 * привязкой к городу и точке продаж, и профиль показывает номера именно там.
 * Контакт с подписью «Телефон» в списке типов не значится, поэтому в профиле он
 * оказывался в «Другое»: человек искал, где поменять номер, и не находил.
 * Проверка заодно подтянута до серверной — 10–15 цифр вместо семи, иначе
 * короткий номер принимался формой и отвергался сервером.
 */

import { apiFetch, errorFrom } from "./auth-client";
import type { City } from "./cities";
import {
  companyBase,
  type CompanyProfile,
  type Phone,
} from "./company-profile";

/** Что человек набрал в мастере. Поля те же, что в форме профиля. */
export type SetupForm = {
  name: string;
  phone: string;
  about: string;
  isNationwide: boolean;
  cities: City[];
  /** Рабочие дни: 0 — понедельник, 6 — воскресенье. Те же номера, что у сервера. */
  workDays: number[];
  /** «ЧЧ:ММ» либо пустая строка. Пустое поле — «не указано», а не полночь. */
  workFrom: string;
  workTo: string;
};

/**
 * Умолчание графика: Пн-Пт с 9 до 18, как в оригинале.
 *
 * Проставлено заранее, а не оставлено пустым, потому что шаг необязательный:
 * пустой график человек пропустит не глядя, а предзаполненный он либо
 * подтвердит, либо поправит. Карточке компании график нужен обеими руками —
 * по нему приложение решает, показывать ли кнопку звонка.
 */
export const DEFAULT_WORK_DAYS = [0, 1, 2, 3, 4];
export const DEFAULT_WORK_FROM = "09:00";
export const DEFAULT_WORK_TO = "18:00";

export const EMPTY_SETUP_FORM: SetupForm = {
  name: "",
  phone: "",
  about: "",
  isNationwide: false,
  cities: [],
  workDays: DEFAULT_WORK_DAYS,
  workFrom: DEFAULT_WORK_FROM,
  workTo: DEFAULT_WORK_TO,
};

/** Пять шагов мастера плюс экран «готово». */
export type StepNumber = 1 | 2 | 3 | 4 | 5 | 6;

/** Шагов, которые заполняют, пять. Шестой — поздравление, его не заполняют. */
export const TOTAL_STEPS = 5;

/** Экран «готово». Номер занят в воронке наравне с остальными. */
export const DONE_STEP: StepNumber = 6;

export type StepMeta = {
  step: StepNumber;
  /** Подпись под полосой прогресса. */
  name: string;
  /** Вопрос в заголовке карточки. */
  title: string;
  /** Строка под вопросом: зачем это спрашивают. */
  sub: string;
  /** Можно ли пройти мимо. Мимо названия нельзя: без него компании не существует. */
  optional: boolean;
};

/**
 * Подписи шагов.
 *
 * Числа из старого текста убраны: «+73% к откликам», «до 3× больше откликов» и
 * «телефон увеличивает доверие на 40%» ничем не подтверждены, а на экране
 * выглядят как измеренный результат. Смысл фразы сохранён, обещание снято, —
 * то же решение, что при переносе мастера специалиста.
 */
export const SETUP_STEPS: StepMeta[] = [
  {
    step: 1,
    name: "Название",
    title: "Как вас найдут клиенты?",
    sub: "Название и телефон: это минимум, чтобы открыть магазин.",
    optional: false,
  },
  {
    step: 2,
    name: "Логотип",
    title: "Добавьте логотип",
    sub: "Карточку со знаком узнают в списке быстрее, чем карточку с пустым квадратом.",
    optional: true,
  },
  {
    step: 3,
    name: "О компании",
    title: "Расскажите о себе",
    sub: "Пара фраз о том, чем занимаетесь и в чём сильны.",
    optional: true,
  },
  {
    step: 4,
    name: "География",
    title: "Где вы работаете?",
    sub: "Чем точнее география, тем ближе к делу будут заявки.",
    optional: true,
  },
  {
    step: 5,
    name: "Время работы",
    title: "Когда вам писать?",
    sub: "Клиенты увидят график и не станут беспокоить ночью.",
    optional: true,
  },
];

// ─── Пределы полей ─────────────────────────────────────────────

/**
 * Название: те же 3 и 50, что стоят в `CompanyCreate` и `CompanyUpdate`.
 *
 * Нижняя граница здесь важнее верхней. Верхнюю ловит `maxLength` у поля, а
 * нижнюю до этой правки не ловил никто: «АБ» уходило на сервер и возвращалось
 * английским текстом про `string_too_short`.
 */
export const NAME_MIN = 3;
export { NAME_MAX, ABOUT_MAX } from "./company-profile";

/** Предел `CompanyPhoneItem.value` на сервере. */
export const PHONE_MAX = 30;

// ─── Проверки ──────────────────────────────────────────────────

/** Символы, которые сервер принимает в номере (`_PHONE_ALLOWED_RE`). */
const PHONE_ALLOWED = /^[\d\s()+\-.]+$/;

/**
 * Проверка названия. `null` — годится, строка — что показать человеку.
 *
 * Считается по обрезанному значению: сервер обрезает пробелы сам, и «  АБ  »
 * длиной шесть символов для него всё равно короткое.
 */
export function validateName(value: string): string | null {
  const trimmed = value.trim();
  if (!trimmed) return "Введите название компании";
  if (trimmed.length < NAME_MIN) return `Название короче ${NAME_MIN} символов`;
  return null;
}

/**
 * Проверка телефона. Пустое поле — не ошибка: номер необязательный.
 *
 * Границы 10 и 15 цифр взяты у `CompanyPhoneItem._validate_phone`. В оригинале
 * здесь стояло семь, и семизначный номер форма пропускала, а сервер отвергал:
 * человек видел отказ уже после того, как шаг доложил об успехе.
 */
export function validatePhone(value: string): string | null {
  const trimmed = value.trim();
  if (!trimmed) return null;
  if (!PHONE_ALLOWED.test(trimmed)) return "Введите корректный номер телефона";
  const digits = trimmed.replace(/\D/g, "");
  if (digits.length < 10) return "Номер слишком короткий";
  if (digits.length > 15) return "Номер слишком длинный";
  return null;
}

/** Время окончания должно быть позже начала. Одно из двух пустое — проверять нечего. */
export function validateWorkHours(from: string, to: string): string | null {
  if (!from || !to) return null;
  return from < to ? null : "Время окончания должно быть позже времени начала";
}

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

// ─── Загрузка ──────────────────────────────────────────────────

/**
 * Есть ли карточка компании — три ответа, а не два.
 *
 * `loadCompanyProfile` из профиля отвечает `null` и на 404, и на молчание
 * сервера: там разницы нет, экран в обоих случаях показывает «не удалось
 * загрузить». Здесь разница решающая. 404 — нормальное начало мастера,
 * компанию надо создавать; молчание — неизвестность, и приняв её за 404,
 * мастер отправил бы POST поверх уже существующей компании и получил бы отказ
 * на ровном месте. Оригинал ровно так и делал: весь опрос стоял в
 * `catch (_) {}`, и таймаут читался как «компании нет».
 */
export type CompanyProbe =
  | { status: "absent" }
  | { status: "found"; company: CompanyProfile }
  | { status: "unknown" };

export async function probeCompany(): Promise<CompanyProbe> {
  const response = await apiFetch(companyBase("me"));
  if (!response) return { status: "unknown" };
  if (response.status === 404) return { status: "absent" };
  if (!response.ok) return { status: "unknown" };
  const data = await response.json().catch(() => null);
  if (!data) return { status: "unknown" };
  return { status: "found", company: data as CompanyProfile };
}

/** Снимок формы из ответа сервера. Пустое значение — пустая строка, не null. */
export function formFrom(company: CompanyProfile): SetupForm {
  const days = company.work_days;
  const from = trimTime(company.work_hours_from);
  const to = trimTime(company.work_hours_to);
  // График, которого на сервере ещё нет, показываем умолчанием: шаг
  // необязательный, и пустые поля человек пропустит не глядя. А вот
  // сохранённый график подставляем как есть, включая пустые часы: подменив их
  // на 9-18, мы предложили бы подтвердить то, что человек уже стёр.
  const scheduled = (days && days.length > 0) || from !== "" || to !== "";

  return {
    name: company.name || "",
    phone: generalPhone(company.phones ?? [])?.value ?? "",
    about: company.about || "",
    isNationwide: !!company.is_nationwide,
    cities: (company.cities ?? []).map((city) => ({ id: city.id, name: city.name })),
    workDays: scheduled ? (days ?? []) : DEFAULT_WORK_DAYS,
    workFrom: scheduled ? from : DEFAULT_WORK_FROM,
    workTo: scheduled ? to : DEFAULT_WORK_TO,
  };
}

/** «ЧЧ:ММ» из «ЧЧ:ММ:СС», которое приезжает от api-server. */
function trimTime(value: string | null): string {
  return value ? String(value).slice(0, 5) : "";
}

/**
 * Общий номер компании: тот, что не привязан ни к точке продаж, ни к городу.
 *
 * Мастер правит именно его. Номера с привязкой заводят в профиле, где рядом
 * стоит сама привязка, и трогать их отсюда нельзя: у мастера одно поле, а
 * привязанных номеров может быть тридцать.
 */
function generalPhone(phones: Phone[]): Phone | null {
  return phones.find((phone) => !phone.branch_id && !phone.city_id) ?? null;
}

// ─── Сохранение ────────────────────────────────────────────────

/**
 * Создать компанию. Ответ — только `{"company_id": id}`, карточки в нём нет,
 * поэтому после создания её перечитывают отдельно.
 *
 * `is_nationwide` здесь не шлём, хотя `CompanyCreate` его принимает: география
 * спрашивается на четвёртом шаге, и ответить за человека на первом значило бы
 * записать в карточку то, чего он не выбирал.
 */
export async function createCompany(name: string): Promise<void> {
  const response = await apiFetch("/api/companies", {
    method: "POST",
    body: { name: name.trim() },
  });
  if (!response || !response.ok) {
    throw new Error(await errorFrom(response, "Не удалось создать профиль компании"));
  }
}

async function patchCompany(body: Record<string, unknown>, fallback: string): Promise<void> {
  const response = await apiFetch(companyBase("me"), { method: "PATCH", body });
  if (!response || !response.ok) throw new Error(await errorFrom(response, fallback));
}

/**
 * Переименовать существующую компанию. Первый шаг вызывает её вместо
 * `createCompany`, когда человек вернулся в мастер к уже заполненной карточке.
 */
export async function renameCompany(name: string): Promise<void> {
  await patchCompany({ name: name.trim() }, "Не удалось сохранить название");
}

/**
 * Сохранить телефон с первого шага, не тронув остальные номера.
 *
 * Ручка заменяет список целиком, а у компании, вернувшейся в мастер, номеров
 * может быть много: отправив один, мастер стёр бы номер отдела продаж и номера
 * точек. Поэтому список пересобирается — общий номер заменяется или
 * дописывается, привязанные проходят насквозь. Пустое поле убирает общий номер
 * и только его.
 */
export async function savePhone(phone: string, existing: Phone[]): Promise<void> {
  const value = phone.trim();
  const bound = existing.filter((item) => item.branch_id || item.city_id);
  const phones: Phone[] = value
    ? [{ value, name: null, branch_id: null, city_id: null }, ...bound]
    : bound;

  const response = await apiFetch(`${companyBase("me")}/phones`, {
    method: "PUT",
    body: { phones },
  });
  if (!response || !response.ok) {
    throw new Error(await errorFrom(response, "Не удалось сохранить телефон"));
  }
}

/**
 * Сохранить один шаг.
 *
 * `saved` — то, что уже лежит на сервере. Сравнение с ним нужно потому, что по
 * мастеру ходят и назад: без него возврат на шаг с городами переписывал бы
 * список теми же городами, а лишний PATCH на каждое «Далее» превращал бы
 * прогулку по шагам в поток записей.
 *
 * Ошибку бросаем, а не глотаем, как это делал оригинал. Там всё, кроме первого
 * шага, стояло в `catch (_) {}`: сервер отказывал, мастер вёл дальше, и человек
 * узнавал о потерянных городах через неделю. Здесь шаг не пропускает вперёд, а
 * «Пропустить» рядом остаётся: из мастера всегда есть выход, но молчаливой
 * потери набранного нет.
 *
 * Первый и второй шаги сюда не попадают: у первого своя развилка (создание
 * компании либо PATCH, потом телефон), у второго файл, который живёт на экране.
 */
export async function saveStep(
  step: StepNumber,
  form: SetupForm,
  saved: SetupForm,
): Promise<void> {
  switch (step) {
    case 3:
      if (form.about.trim() !== saved.about.trim()) {
        await patchCompany({ about: form.about.trim() }, "Не удалось сохранить описание");
      }
      return;

    case 4: {
      const body: Record<string, unknown> = {};
      if (form.isNationwide !== saved.isNationwide) body.is_nationwide = form.isNationwide;
      if (!sameCityIds(form.cities, saved.cities)) {
        body.city_ids = form.cities.map((city) => city.id);
      }
      if (Object.keys(body).length > 0) {
        await patchCompany(body, "Не удалось сохранить географию работы");
      }
      return;
    }

    case 5: {
      if (sameHours(form, saved)) return;
      // Поле `from` у сервера объявлено псевдонимом (`from_` с alias "from" и
      // populate_by_name), поэтому имя в теле именно такое.
      await patchCompany(
        {
          work_hours: {
            days: form.workDays,
            from: form.workFrom || null,
            to: form.workTo || null,
          },
        },
        "Не удалось сохранить график работы",
      );
      return;
    }

    default:
      return;
  }
}

function sameCityIds(left: City[], right: City[]): boolean {
  if (left.length !== right.length) return false;
  const ids = new Set(right.map((city) => city.id));
  return left.every((city) => ids.has(city.id));
}

function sameHours(left: SetupForm, right: SetupForm): boolean {
  const days = (form: SetupForm) => [...form.workDays].sort((a, b) => a - b).join(",");
  return (
    days(left) === days(right) &&
    left.workFrom === right.workFrom &&
    left.workTo === right.workTo
  );
}

/**
 * Заполнен ли шаг. От этого зависит только отметка в воронке: «completed» у
 * шага, где что-то набрано, и «skipped» у пустого.
 *
 * Кнопка «Далее» на пустом шаге больше не гаснет, и это осознанная правка. В
 * оригинале на трёх шагах из пяти главная кнопка была выключена до первого
 * ввода, а рядом стояла живая «Заполню позже» — то есть выключенной оказывалась
 * ровно та кнопка, на которую человек смотрит. Выключенная кнопка ничего не
 * объясняет, а объяснять тут нечего: шаг и правда необязательный.
 */
export function stepFilled(step: StepNumber, form: SetupForm, hasLogo: boolean): boolean {
  switch (step) {
    case 1:
      return form.name.trim().length > 0;
    case 2:
      return hasLogo;
    case 3:
      return form.about.trim() !== "";
    case 4:
      return form.isNationwide || form.cities.length > 0;
    case 5:
      return form.workDays.length > 0 || form.workFrom !== "" || form.workTo !== "";
    default:
      return true;
  }
}

/**
 * Пресеты дней недели. Те же четыре кнопки, что стояли в шаблоне: они
 * закрывают почти все графики, а остальное набирают вручную.
 */
export const DAY_PRESETS = [
  { id: "weekdays", label: "Пн-Пт", days: [0, 1, 2, 3, 4] },
  { id: "weekdays-sat", label: "Пн-Сб", days: [0, 1, 2, 3, 4, 5] },
  { id: "everyday", label: "Ежедневно", days: [0, 1, 2, 3, 4, 5, 6] },
  { id: "clear", label: "Сбросить", days: [] },
] as const;
