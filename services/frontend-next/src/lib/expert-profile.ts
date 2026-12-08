/**
 * Профиль специалиста — типы, адреса ручек и приведение карточки к форме.
 *
 * Порт `services/frontend/static/js/expert-profile.js` (1291 строка на голом
 * DOM). Переносится поведение, а не файл: там снимок данных лежал в
 * `window.__currentExpert__`, который заполнял auth-guard, а «есть изменения»
 * считалось по десятку `has*Changes()` над узлами DOM. Здесь снимок — обычное
 * состояние React (`baseline`), а сравнение идёт по двум объектам одного типа.
 *
 * Модель сохранения от оригинала сохранена целиком, и она неоднородна:
 * api-server принимает профиль пятью разными ручками (сам профиль, города,
 * специализации, сегменты, контакты, образование, аватар), и запрос уходит
 * только туда, где что-то изменилось. Иначе сохранение имени переписывало бы
 * все списки разом, а лишний PUT контактов — это удаление и повторная вставка
 * строк в базе.
 *
 * Пределы полей взяты по api-server (`SpecialistSelfUpdate`, сервис
 * специалистов), а не по старому шаблону: там счётчик обещал 200 символов ФИО
 * и 60 лет опыта, тогда как сервер принимает 255 и 100. Счётчик обязан обещать
 * ровно то, что будет принято, — та же причина, по которой пересчитаны лимиты
 * профиля компании.
 *
 * Типы держатся в синхроне с `SpecialistDetailResponse` из
 * api-server/app/models/specialists.py: поле, помеченное там `| None`, обязано
 * быть `| null` здесь, иначе пустое значение молча превратится в осмысленное.
 */

import { apiFetch, errorFrom } from "./auth-client";
import type { City } from "./cities";
import type { Contact } from "./contacts";

export type { City } from "./cities";
export { loadCities } from "./cities";
// Способ связи описан один раз на весь кабинет: та же секция формы, тот же
// справочник типов и та же проверка значений, что у компании.
export type { Contact } from "./contacts";

/** `full_name` в `SpecialistSelfUpdate`: min_length=1, max_length=255. */
export const FULL_NAME_MAX = 255;
/** `about`: max_length=1000. */
export const ABOUT_MAX = 1000;
/** `experience_years`: ge=0, le=100. */
export const EXPERIENCE_MAX = 100;
/** «Нельзя добавить более 3 специализаций» — проверка в сервисе специалистов. */
export const MAX_SPECIALIZATIONS = 3;
/** Контактов сервер принимает не больше трёх — там же. */
export const MAX_CONTACTS = 3;
/** `_MAX_AVATAR_SIZE` в сервисе специалистов. */
export const AVATAR_MAX_BYTES = 5 * 1024 * 1024;
/** `_ALLOWED_AVATAR_TYPES` — что сервер примет как аватар. */
const AVATAR_MIME = ["image/jpeg", "image/png", "image/webp"];
/**
 * Что можно выбрать в диалоге файлов. Шире, чем принимает сервер, намеренно:
 * MPO — обычный снимок с двойной камеры телефона, и до отправки он всё равно
 * перекодируется в JPEG (`normalizeImageOrientation`). Отказать человеку в его
 * же фотографии из-за расширения значило бы отказать без причины.
 */
export const AVATAR_ACCEPT = "image/jpeg,image/png,image/webp,image/mpo,image/x-mpo,.mpo";

/** Уровни образования — значения `DegreeType` на сервере, кириллицей. */
export const DEGREES = [
  { value: "среднее_профессиональное", label: "Среднее профессиональное" },
  { value: "бакалавр", label: "Бакалавр" },
  { value: "специалист", label: "Специалист" },
  { value: "магистр", label: "Магистр" },
  { value: "аспирантура", label: "Аспирантура" },
  { value: "курсы", label: "Курсы" },
] as const;

export type Specialization = { id: number; name: string; role: string };

export type Segment = { id: number; slug: string; name: string };

export type EducationEntry = {
  institution: string;
  degree: string | null;
  graduation_year: number | null;
};

/**
 * Карточка специалиста, какой её отдаёт `/api/specialists/me`.
 *
 * Списки внутри неё приезжают заполненными (`get_by_id` собирает
 * специализации, сегменты, города, контакты и образование одним заходом),
 * поэтому отдельного запроса за контактами здесь нет — в оригинале он был, и
 * это был лишний поход за тем, что уже лежало в ответе.
 */
export type SpecialistProfile = {
  id: number;
  role: string;
  /**
   * Учётная запись за карточкой. Приезжает только в ответе админу: обычная
   * ручка отдаёт публичный вид, без логина и почты для входа (`include_login`
   * в `get_specialist`). В кабинете эти три поля всегда `undefined`, и админский
   * блок ими же и отличает «данных нет» от «поле пустое».
   */
  user_id?: number | null;
  login?: string | null;
  login_email?: string | null;
  full_name: string;
  about: string | null;
  experience_years: number | null;
  phone_number: string | null;
  email: string | null;
  avatar: string | null;
  avatar_thumbnail: string | null;
  is_verified: boolean;
  is_published: boolean;
  is_nationwide: boolean;
  call_time_from: string | null;
  call_time_to: string | null;
  specializations: Specialization[];
  segments: Segment[];
  cities: City[];
  contacts: Contact[];
  education: EducationEntry[];
};

/** Строка образования в форме: `uid` живёт только в браузере. */
export type EducationRow = {
  uid: string;
  institution: string;
  degree: string;
  /** Год строкой: поле ввода пустое — это «не указан», а не ноль. */
  year: string;
};

/**
 * Снимок формы, с которым сравнивается текущее состояние.
 *
 * Отдельный тип, а не сама карточка: сравнивать надо ровно те поля, которые
 * форма умеет менять, и приводить их к одному виду (время — «ЧЧ:ММ», пустая
 * строка вместо null, год строкой). Иначе `null` против `""` каждый раз
 * читался бы как несохранённое изменение — и кнопка «Сохранить» горела бы на
 * только что открытой странице.
 */
export type ExpertForm = {
  fullName: string;
  about: string;
  /** Строкой: пустое поле — это «не указан», а `0` — это ноль лет. */
  experience: string;
  phone: string;
  email: string;
  callFrom: string;
  callTo: string;
  isPublished: boolean;
  isNationwide: boolean;
  /**
   * Роль и верификация правятся только из админки: `SpecialistSelfUpdate` их
   * не принимает, и в кабинете эти поля даже не показываются. Лежат они всё
   * равно в общей форме, а не рядом с ней: снимок `baseline` обязан описывать
   * весь экран целиком, иначе «есть несохранённые изменения» перестало бы
   * замечать половину правок админа.
   */
  role: string;
  isVerified: boolean;
  specializationIds: number[];
  segmentIds: number[];
  cities: City[];
  contacts: Contact[];
  education: EducationRow[];
};

/** «ЧЧ:ММ» из «ЧЧ:ММ:СС», которое приезжает от api-server. */
function trimTime(value: string | null): string {
  return value ? String(value).slice(0, 5) : "";
}

export function formFrom(
  profile: SpecialistProfile,
  nextUid: () => string,
): ExpertForm {
  return {
    fullName: profile.full_name || "",
    about: profile.about || "",
    experience:
      profile.experience_years === null || profile.experience_years === undefined
        ? ""
        : String(profile.experience_years),
    phone: profile.phone_number || "",
    email: profile.email || "",
    callFrom: trimTime(profile.call_time_from),
    callTo: trimTime(profile.call_time_to),
    isPublished: profile.is_published === true,
    isNationwide: !!profile.is_nationwide,
    role: profile.role || "",
    isVerified: !!profile.is_verified,
    specializationIds: (profile.specializations ?? []).map((item) => item.id),
    segmentIds: (profile.segments ?? []).map((item) => item.id),
    cities: (profile.cities ?? []).map((city) => ({ id: city.id, name: city.name })),
    contacts: (profile.contacts ?? []).map((contact) => ({
      name: contact.name || "",
      value: contact.value || "",
    })),
    education: (profile.education ?? []).map((entry) => ({
      uid: nextUid(),
      institution: entry.institution || "",
      degree: entry.degree || "",
      year: entry.graduation_year ? String(entry.graduation_year) : "",
    })),
  };
}

/** Списки id сравниваются как множества: порядок задаёт сервер, не человек. */
function sameIds(left: number[], right: number[]): boolean {
  if (left.length !== right.length) return false;
  const sortedLeft = [...left].sort((a, b) => a - b);
  const sortedRight = [...right].sort((a, b) => a - b);
  return sortedLeft.every((id, index) => id === sortedRight[index]);
}

export function sameCities(left: City[], right: City[]): boolean {
  return sameIds(
    left.map((city) => city.id),
    right.map((city) => city.id),
  );
}

export function sameSpecializations(left: ExpertForm, right: ExpertForm): boolean {
  return sameIds(left.specializationIds, right.specializationIds);
}

export function sameSegments(left: ExpertForm, right: ExpertForm): boolean {
  return sameIds(left.segmentIds, right.segmentIds);
}

/**
 * Что уедет в контактах: строка без имени или без значения не контакт, а
 * начатая и брошенная строка. Так же считал `collectCustomContacts`.
 */
export function collectContacts(contacts: Contact[]): Contact[] {
  return contacts
    .map((contact) => ({ name: contact.name.trim(), value: contact.value.trim() }))
    .filter((contact) => contact.name && contact.value);
}

/**
 * Что уедет в образовании. Сервер требует непустое `institution`, поэтому
 * строка без заведения отбрасывается целиком: в оригинале хватало одной
 * степени, и такая запись улетала в 422.
 */
export function collectEducation(rows: EducationRow[]): EducationEntry[] {
  return rows
    .map((row) => ({
      institution: row.institution.trim(),
      degree: row.degree || null,
      graduation_year: row.year.trim() ? Number.parseInt(row.year, 10) : null,
    }))
    .filter((row) => row.institution)
    .map((row) => ({
      ...row,
      graduation_year: Number.isFinite(row.graduation_year as number)
        ? row.graduation_year
        : null,
    }));
}

export function sameContacts(left: Contact[], right: Contact[]): boolean {
  const a = collectContacts(left);
  const b = collectContacts(right);
  return (
    a.length === b.length &&
    a.every((item, index) => item.name === b[index].name && item.value === b[index].value)
  );
}

export function sameEducation(left: EducationRow[], right: EducationRow[]): boolean {
  const a = collectEducation(left);
  const b = collectEducation(right);
  return (
    a.length === b.length &&
    a.every(
      (item, index) =>
        item.institution === b[index].institution &&
        item.degree === b[index].degree &&
        item.graduation_year === b[index].graduation_year,
    )
  );
}

/** Всё, что копится до кнопки «Сохранить», кроме аватара: он живёт файлом. */
export function formsEqual(left: ExpertForm, right: ExpertForm): boolean {
  return (
    left.fullName.trim() === right.fullName.trim() &&
    left.about.trim() === right.about.trim() &&
    left.experience === right.experience &&
    left.phone.trim() === right.phone.trim() &&
    left.email.trim() === right.email.trim() &&
    left.callFrom === right.callFrom &&
    left.callTo === right.callTo &&
    left.isPublished === right.isPublished &&
    left.isNationwide === right.isNationwide &&
    left.role === right.role &&
    left.isVerified === right.isVerified &&
    sameSpecializations(left, right) &&
    sameSegments(left, right) &&
    sameCities(left.cities, right.cities) &&
    sameContacts(left.contacts, right.contacts) &&
    sameEducation(left.education, right.education)
  );
}

/** Что не примет сервер: сообщение до отправки честнее, чем 400 после. */
export function validateAvatar(file: File): string | null {
  if (file.size > AVATAR_MAX_BYTES) return "Файл слишком большой. Максимум 5 МБ.";
  const isMpo =
    /\.mpo$/i.test(file.name || "") ||
    file.type === "image/mpo" ||
    file.type === "image/x-mpo";
  // Пустой `type` бывает у файлов из некоторых файловых менеджеров Android:
  // проверять там нечего, а отказ по пустой строке отнял бы у человека
  // обычную фотографию.
  if (file.type && !isMpo && !AVATAR_MIME.includes(file.type)) {
    return "Подойдёт JPG, PNG или WebP.";
  }
  return null;
}

// ─── Запросы ───────────────────────────────────────────────────

/**
 * Чью карточку правят: `me` — свою из кабинета, номер — чужую из админки.
 *
 * Тот же приём, что у профиля компании (`CompanyScope`), и по той же причине:
 * экран один, а открывают его двое. Вторая копия формы разъехалась бы с первой
 * на первой же правке лимита.
 */
export type SpecialistScope = number | "me";

/**
 * Адреса ручек профиля, записанные один раз.
 *
 * Заполняют карточку специалиста три экрана: `/expert/profile`, онбординг
 * `/expert/setup` и админский `/admin/specialists/{id}/edit`. Ручки у них одни
 * и те же, и адрес, записанный дважды, расходится при первой же его смене —
 * ровно та причина, по которой сюда уехал справочник городов (`lib/cities.ts`).
 * Сообщения об ошибках при этом остаются у вызывающего: у профиля они про «не
 * удалось сохранить города», у мастера — про шаг, и общего текста у них нет.
 *
 * Пять из шести адресов отличаются одним сегментом, `me` против номера.
 * Специализации — исключение: у сервера это не `/specialists/…`, а отдельная
 * пара ручек в роутере специализаций, и у админской версии свой префикс.
 * Старый админский редактор звал несуществующий
 * `/api/specialists/{id}/specializations/{id}` и молча проглатывал 404 внутри
 * `Promise.all` без проверки ответа: специализации в админке не менялись вовсе,
 * а экран об этом не говорил.
 */
export function expertApi(scope: SpecialistScope) {
  const base = `/api/specialists/${scope}`;
  return {
    profile: base,
    cities: `${base}/cities`,
    segments: `${base}/segments`,
    contacts: `${base}/contacts`,
    education: `${base}/education`,
    avatar: `${base}/avatar`,
    specialization: (id: number) =>
      scope === "me"
        ? `/api/specializations/me/${id}`
        : `/api/specializations/specialists/${scope}/${id}`,
  };
}

/** Кабинетные адреса под прежним именем: их зовёт ещё и `/expert/setup`. */
export const EXPERT_API = expertApi("me");

/** Портрет и кружок, загруженные в бакет, но ещё не поставленные карточке. */
export type UploadedAvatar = { avatar_url: string; thumbnail_url: string | null };

/** Что уезжает при выборе: оригинал (с запечённым поворотом) и кружок от обрезки. */
export type AvatarPick = { file: File; thumbnail: Blob };

/**
 * Загрузить портрет сразу после обрезки. Сервер кладёт оба файла в бакет и
 * ничего не пишет в карточку; ставит их `PUT .../avatar` с этими адресами — по
 * «Сохранить» в профиле, по «Далее» в мастере.
 */
export async function uploadAvatarFile(
  scope: SpecialistScope,
  pick: AvatarPick,
): Promise<UploadedAvatar> {
  const data = new FormData();
  data.append("file", pick.file);
  data.append("thumbnail", pick.thumbnail, "thumbnail.png");
  const response = await apiFetch(`${expertApi(scope).avatar}/upload`, {
    method: "POST",
    formData: data,
  });
  if (!response || !response.ok) {
    throw new Error(await errorFrom(response, "Попробуйте ещё раз."));
  }
  return (await response.json()) as UploadedAvatar;
}

/** Поставить карточке заранее загруженный портрет. */
export async function attachAvatar(scope: SpecialistScope, avatar: UploadedAvatar): Promise<void> {
  const response = await apiFetch(expertApi(scope).avatar, { method: "PUT", body: avatar });
  if (!response || !response.ok) {
    throw new Error(await errorFrom(response, "Не удалось сохранить фото"));
  }
}

export async function loadProfile(
  scope: SpecialistScope = "me",
): Promise<SpecialistProfile | null> {
  const response = await apiFetch(expertApi(scope).profile);
  if (!response || !response.ok) return null;
  return (await response.json()) as SpecialistProfile;
}

/**
 * Справочник специализаций своей роли. У мастера и эксперта они разные, и
 * список без фильтра предложил бы мастеру профессии дизайнера.
 */
export async function loadSpecializations(role: string): Promise<Specialization[]> {
  const response = await apiFetch(
    role ? `/api/specializations/?role=${encodeURIComponent(role)}` : "/api/specializations/",
  );
  if (!response || !response.ok) return [];
  const data = await response.json().catch(() => null);
  return Array.isArray(data) ? (data as Specialization[]) : [];
}

export async function loadSegments(): Promise<Segment[]> {
  const response = await apiFetch("/api/specialists/segments");
  if (!response || !response.ok) return [];
  const data = await response.json().catch(() => null);
  return Array.isArray(data) ? (data as Segment[]) : [];
}
