"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { focusField } from "@/components/cabinet/FieldError";
import { usePendingUpload } from "@/components/cabinet/usePendingUpload";
import { useToast } from "@/components/ui/Toast";
import { apiFetch, errorFrom } from "@/lib/auth-client";
import {
  attachAvatar,
  collectContacts,
  collectEducation,
  expertApi,
  formFrom,
  formsEqual,
  loadCities,
  loadProfile,
  loadSegments,
  loadSpecializations,
  sameCities,
  sameContacts,
  sameEducation,
  sameSegments,
  sameSpecializations,
  uploadAvatarFile,
  validateAvatar,
  type AvatarPick,
  type City,
  type Contact,
  type EducationEntry,
  type ExpertForm,
  type Segment,
  type SpecialistProfile,
  type SpecialistScope,
  type Specialization,
} from "@/lib/expert-profile";

/**
 * Состояние экрана «Мой профиль» в кабинете специалиста.
 *
 * Состояний два: `form` — то, что видно на экране, `baseline` — то, что лежит
 * на сервере. «Есть несохранённые изменения» — это их сравнение, а не флаг,
 * который выставляют обработчики: в оригинале флага не было тоже, но сравнение
 * шло по десятку функций над узлами DOM, и каждая знала про свою разметку.
 * Флаг здесь расходился бы с правдой ровно в тот момент, когда человек вернул
 * прежнее значение руками.
 *
 * Всё сохраняется по кнопке. У профиля компании часть правок (города, точки
 * продаж) уходит на сервер сразу, потому что точка продаж не может быть
 * создана «на потом»; здесь такой сущности нет, и разнобой был бы правилом без
 * причины.
 *
 * Аватар — исключение того же рода, что логотип компании: файл живёт в
 * состоянии до «Сохранить», но его удаление сразу снимает публикацию. Без
 * портрета карточка специалиста из поиска пропадает, и узнать об этом после
 * сохранения значит узнать слишком поздно.
 */

export type LoadState = "loading" | "ready" | "error";

type Options = {
  /**
   * Что сделать после удачного сохранения. Экран передаёт `router.refresh()`:
   * имя и портрет специалиста рисует сервер — в шапке сайдбара и в нижней
   * панели, — и без обновления каркас
   * остался бы с прежним именем до перезагрузки страницы.
   */
  onSaved?: () => void;
  /**
   * Чья это карточка. По умолчанию своя: кабинету про области знать незачем.
   *
   * Область меняет не только адреса ручек. Админ правит роль и верификацию,
   * которых `SpecialistSelfUpdate` не принимает, и НЕ правит публикацию,
   * которой нет в `SpecialistUpdate`: показывать её ему можно только на
   * чтение. Держать это в одном месте обязательно — отправленное «не туда»
   * поле Pydantic молча выбросит, и правка исчезнет без единого сообщения.
   */
  scope?: SpecialistScope;
};

export function useExpertProfile({ onSaved, scope = "me" }: Options = {}) {
  const toast = useToast();
  const admin = scope !== "me";
  const api = useMemo(() => expertApi(scope), [scope]);

  const [state, setState] = useState<LoadState>("loading");
  const [profile, setProfile] = useState<SpecialistProfile | null>(null);
  const [specializations, setSpecializations] = useState<Specialization[]>([]);
  const [segments, setSegments] = useState<Segment[]>([]);
  const [allCities, setAllCities] = useState<City[]>([]);
  const [form, setForm] = useState<ExpertForm | null>(null);
  const [baseline, setBaseline] = useState<ExpertForm | null>(null);

  const [avatarFile, setAvatarFile] = useState<File | null>(null);
  const [avatarThumbnail, setAvatarThumbnail] = useState<Blob | null>(null);
  const [avatarPreview, setAvatarPreview] = useState<string | null>(null);
  const [avatarDeleted, setAvatarDeleted] = useState(false);
  const [saving, setSaving] = useState(false);

  // Портрет уезжает в бакет сразу после обрезки, а на карточку встаёт по
  // «Сохранить» (`PUT .../avatar`): «Отмена» по-прежнему ничего не оставляет.
  const uploadAvatar = useCallback((pick: AvatarPick) => uploadAvatarFile(scope, pick), [scope]);
  const avatarUpload = usePendingUpload(uploadAvatar);

  const uidCounter = useRef(0);
  const nextUid = useCallback(() => `ed${++uidCounter.current}`, []);

  // Счётчик попыток: кнопка «Повторить» на экране ошибки двигает его, и эффект
  // идёт за карточкой заново. Перезагружать документ ради этого незачем.
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let alive = true;
    void (async () => {
      setState("loading");
      const loaded = await loadProfile(scope);
      if (!alive) return;
      if (!loaded) {
        setState("error");
        return;
      }
      // Справочники грузятся уже зная роль: список специализаций у мастера и
      // у эксперта разный, и запрос без роли предложил бы мастеру профессии
      // дизайнера. Ради этого справочники идут вторым заходом, а не вместе с
      // карточкой.
      const [specs, allSegments, cities] = await Promise.all([
        loadSpecializations(loaded.role),
        // Сегменты спрашивают только у эксперта: у мастера их нет в форме
        // вовсе, и лишний запрос на телефоне это лишняя секунда до первого
        // кадра. В админке справочник нужен всегда: там роль можно сменить
        // прямо на этом экране, и после переключения на эксперта список
        // оказался бы пустым.
        admin || loaded.role === "expert"
          ? loadSegments()
          : Promise.resolve([] as Segment[]),
        loadCities(),
      ]);
      if (!alive) return;

      const snapshot = formFrom(loaded, nextUid);
      setProfile(loaded);
      setSpecializations(specs);
      setSegments(allSegments);
      setAllCities(cities);
      setForm(snapshot);
      setBaseline(structuredClone(snapshot));
      setState("ready");
    })();
    return () => {
      alive = false;
    };
  }, [nextUid, attempt, scope, admin]);

  // Превью выбранного портрета. Object URL освобождается при смене файла —
  // иначе каждая примерка оставляла бы за собой копию картинки в памяти.
  useEffect(() => {
    if (!avatarThumbnail) {
      setAvatarPreview(null);
      return;
    }
    const url = URL.createObjectURL(avatarThumbnail);
    setAvatarPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [avatarThumbnail]);

  const avatarDirty = !!avatarFile || avatarDeleted;
  const dirty = !!form && !!baseline && (avatarDirty || !formsEqual(form, baseline));

  // Роль берётся из формы, а не из загруженной карточки: в админке её меняют
  // тут же, и карточка сегментов обязана появиться сразу, а не после
  // сохранения. В кабинете поле неизменно, и разницы между ними нет.
  const isExpert = (form?.role ?? profile?.role) === "expert";
  const callTimeInvalid = !!form && !!form.callFrom && !!form.callTo && form.callFrom >= form.callTo;

  const shownAvatar = avatarDeleted
    ? null
    : (avatarPreview ?? profile?.avatar_thumbnail ?? profile?.avatar ?? null);

  /**
   * Ошибка под полем ФИО. Раньше был тост: он гас через четыре секунды, а
   * поле стояло в начале длинной анкеты, далеко от кнопки «Сохранить».
   * Снимается первым же изменением поля.
   */
  const [fullNameError, setFullNameError] = useState<string | null>(null);

  const patch = useCallback((next: Partial<ExpertForm>) => {
    if (next.fullName !== undefined) setFullNameError(null);
    setForm((prev) => (prev ? { ...prev, ...next } : prev));
  }, []);

  // ─── Портрет ──────────────────────────────────────────────────

  /**
   * Обрезка уже сделана: сюда приезжают оригинал (с запечённым поворотом) и
   * кружок из шторки. Проверка размера всё равно здесь, а не только там: файл
   * попадает в форму одним путём, и вторая дверь к нему появилась бы вместе с
   * первым же перетаскиванием файла в новом месте.
   */
  function applyAvatar(file: File, thumbnail: Blob) {
    const error = validateAvatar(file);
    if (error) {
      toast(error, "error");
      return;
    }
    setAvatarFile(file);
    setAvatarThumbnail(thumbnail);
    setAvatarDeleted(false);
    avatarUpload.start({ file, thumbnail });
    // Новый портрет возвращает публикацию, если её сняли только из-за удаления
    // прежнего: без портрета профиль всё равно скрыт из поиска.
    if (baseline?.isPublished && form && !form.isPublished) patch({ isPublished: true });
  }

  function deleteAvatar() {
    setAvatarFile(null);
    setAvatarThumbnail(null);
    avatarUpload.reset();
    setAvatarDeleted(true);
    // Публикацией распоряжается сам специалист: `SpecialistUpdate` её не
    // принимает. Снять галочку в админской форме значило бы разойтись с
    // сервером молча — на экране снято, в базе стоит.
    if (!admin) patch({ isPublished: false });
  }

  function undoDeleteAvatar() {
    setAvatarDeleted(false);
    if (baseline?.isPublished) patch({ isPublished: true });
  }

  async function changePublication(publish: boolean): Promise<boolean> {
    if (admin || saving || !baseline || (publish && (dirty || !baseline.fullName.trim()))) {
      return false;
    }
    setSaving(true);
    try {
      const response = await apiFetch(api.profile, {
        method: "PATCH",
        body: publish
          ? { is_published: true, publication_consent_version: "2026-11-23" }
          : { is_published: false },
      });
      if (!response?.ok) {
        throw new Error(await errorFrom(response, "Не удалось изменить видимость профиля"));
      }
      const saved = (await response.json()) as SpecialistProfile;
      setProfile((current) => current && { ...current, is_published: saved.is_published });
      setBaseline((current) => current && { ...current, isPublished: saved.is_published });
      patch({ isPublished: saved.is_published });
      onSaved?.();
      return true;
    } catch (error) {
      toast(
        error instanceof Error ? error.message : "Не удалось изменить видимость профиля",
        "error",
      );
      return false;
    } finally {
      setSaving(false);
    }
  }

  // ─── Сохранение ───────────────────────────────────────────────

  async function save() {
    if (!form || !baseline || !profile || !dirty) return;
    if (!form.fullName.trim()) {
      setFullNameError("Укажите ФИО: это обязательное поле");
      focusField("expert-full-name");
      return;
    }
    if (callTimeInvalid) {
      toast("Проверьте время для звонков: окончание должно быть позже начала", "error");
      return;
    }

    setSaving(true);
    try {
      // Запрос уходит только туда, где что-то изменилось. Лишний PUT
      // контактов — это удаление и повторная вставка их строк в базе, а
      // лишний PATCH профиля переписывает поля значениями, прочитанными при
      // открытии страницы.
      let saved: SpecialistProfile | null = null;
      if (coreChanged(form, baseline)) {
        const response = await apiFetch(api.profile, {
          method: "PATCH",
          body: {
            full_name: form.fullName.trim(),
            experience_years: form.experience === "" ? null : Number(form.experience),
            about: form.about.trim(),
            phone_number: form.phone.trim(),
            email: form.email.trim(),
            // Сервер хранит «ЧЧ:ММ:СС», поле ввода отдаёт «ЧЧ:ММ».
            call_time_from: form.callFrom ? `${form.callFrom}:00` : null,
            call_time_to: form.callTo ? `${form.callTo}:00` : null,
            is_nationwide: form.isNationwide,
            // Два непересекающихся набора, а не один общий: лишнее поле здесь
            // не ошибка, а тишина. Pydantic выбрасывает то, чего нет в модели,
            // и правка уходит в никуда с ответом 200 — так в старом админском
            // редакторе годами не сохранялись города.
            ...(admin ? { role: form.role, is_verified: form.isVerified } : {}),
          },
        });
        if (!response || !response.ok) {
          throw new Error(await errorFrom(response, "Не удалось сохранить основные данные"));
        }
        saved = (await response.json()) as SpecialistProfile;
      }

      if (!sameCities(form.cities, baseline.cities)) {
        const response = await apiFetch(api.cities, {
          method: "PUT",
          body: { city_ids: form.cities.map((city) => city.id) },
        });
        if (!response || !response.ok) {
          throw new Error(await errorFrom(response, "Не удалось сохранить города"));
        }
      }

      // Специализации — единственный список, который сервер меняет по одной:
      // ручки set у него нет, есть привязать и отвязать. Считаем разницу, а не
      // шлём весь набор: повторная привязка отвечает 409.
      if (!sameSpecializations(form, baseline)) {
        const added = form.specializationIds.filter(
          (id) => !baseline.specializationIds.includes(id),
        );
        const removed = baseline.specializationIds.filter(
          (id) => !form.specializationIds.includes(id),
        );
        // Отвязываем раньше, чем привязываем: лимит в три специализации
        // считается на сервере, и замена третьей на другую иначе упирается в
        // него на середине.
        for (const id of removed) {
          const response = await apiFetch(api.specialization(id), {
            method: "DELETE",
          });
          if (!response || (!response.ok && response.status !== 204)) {
            throw new Error(await errorFrom(response, "Не удалось изменить специализацию"));
          }
        }
        for (const id of added) {
          const response = await apiFetch(api.specialization(id), {
            method: "POST",
            body: {},
          });
          if (!response || !response.ok) {
            throw new Error(await errorFrom(response, "Не удалось изменить специализацию"));
          }
        }
      }

      if (isExpert && !sameSegments(form, baseline)) {
        const response = await apiFetch(api.segments, {
          method: "PUT",
          body: { segment_ids: form.segmentIds },
        });
        if (!response || !response.ok) {
          throw new Error(await errorFrom(response, "Не удалось сохранить ценовые сегменты"));
        }
      }

      let savedContacts = collectContacts(form.contacts);
      if (!sameContacts(form.contacts, baseline.contacts)) {
        const response = await apiFetch(api.contacts, {
          method: "PUT",
          body: { contacts: savedContacts },
        });
        if (!response || !response.ok) {
          throw new Error(await errorFrom(response, "Не удалось сохранить способы связи"));
        }
        const fresh = (await response.json().catch(() => null)) as ContactsResponse;
        if (Array.isArray(fresh)) {
          savedContacts = fresh.map((item) => ({ name: item.name, value: item.value }));
        }
      }

      let savedEducation: EducationEntry[] = collectEducation(form.education);
      if (!sameEducation(form.education, baseline.education)) {
        const response = await apiFetch(api.education, {
          method: "PUT",
          body: { education: savedEducation },
        });
        if (!response || !response.ok) {
          throw new Error(await errorFrom(response, "Не удалось сохранить образование"));
        }
        const fresh = (await response.json().catch(() => null)) as EducationEntry[] | null;
        if (Array.isArray(fresh)) savedEducation = fresh;
      }

      // Портрет — последним: пока он едет, остальное уже сохранено, и обрыв
      // связи на большом файле не отменяет набранный текст.
      let avatar = profile.avatar;
      let avatarThumb = profile.avatar_thumbnail;
      if (avatarFile) {
        // Файл уже едет или доехал: ждём его, а не грузим заново.
        const uploaded = await avatarUpload.settle();
        if (!uploaded) throw new Error("Фото не загрузилось. Нажмите «Повторить» под ним");
        await attachAvatar(scope, uploaded);
        avatar = uploaded.avatar_url;
        avatarThumb = uploaded.thumbnail_url;
      } else if (avatarDeleted) {
        const response = await apiFetch(api.avatar, { method: "DELETE" });
        if (!response || (!response.ok && response.status !== 204)) {
          throw new Error(await errorFrom(response, "Не удалось удалить фото"));
        }
        avatar = null;
        avatarThumb = null;
      }

      // Снимок собираем из того, что ответил сервер, а не перезапрашиваем
      // карточку: лишний GET после каждого сохранения на телефоне заметен, а
      // ответы ручек и есть сохранённое состояние.
      const next: ExpertForm = {
        ...form,
        fullName: saved?.full_name ?? form.fullName.trim(),
        about: form.about.trim(),
        phone: form.phone.trim(),
        email: form.email.trim(),
        // Роль и верификацию читаем из ответа: смена роли обнуляет на сервере
        // место в подборке, и брать здесь отправленное значение значило бы
        // считать, что сервер только записывает и ничего не решает.
        role: saved?.role ?? form.role,
        isVerified: saved ? !!saved.is_verified : form.isVerified,
        isPublished: avatarDeleted ? false : (saved?.is_published ?? profile.is_published),
        contacts: savedContacts,
        education: savedEducation.map((entry) => ({
          uid: nextUid(),
          institution: entry.institution || "",
          degree: entry.degree || "",
          year: entry.graduation_year ? String(entry.graduation_year) : "",
        })),
      };
      setForm(next);
      setBaseline(structuredClone(next));
      setProfile({
        ...profile,
        ...(saved ?? {}),
        avatar,
        avatar_thumbnail: avatarThumb,
        is_published: next.isPublished,
      });
      setAvatarFile(null);
      setAvatarThumbnail(null);
      avatarUpload.reset();
      setAvatarDeleted(false);
      toast("Профиль сохранён", "success");
      onSaved?.();
    } catch (error) {
      toast(
        error instanceof Error ? error.message : "Не удалось сохранить профиль",
        "error",
      );
    } finally {
      setSaving(false);
    }
  }

  function cancel() {
    if (!baseline) return;
    setForm(structuredClone(baseline));
    setAvatarFile(null);
    setAvatarThumbnail(null);
    avatarUpload.reset();
    setAvatarDeleted(false);
  }

  return {
    state,
    reload: () => setAttempt((value) => value + 1),
    profile,
    /** Карточку правит админ: у формы на два поля больше, и нет публикации. */
    admin,
    setProfile,
    isExpert,
    specializations,
    segments,
    allCities,
    form,
    baseline,
    dirty,
    saving,
    callTimeInvalid,
    fullNameError,
    shownAvatar,
    avatarDeleted,
    avatarUploading: avatarUpload.status === "uploading",
    avatarUploadError: avatarUpload.status === "error" ? avatarUpload.error : null,
    retryAvatarUpload: avatarUpload.retry,
    nextUid,
    patch,
    applyAvatar,
    deleteAvatar,
    undoDeleteAvatar,
    changePublication,
    save,
    cancel,
  };
}

export type ExpertProfileController = ReturnType<typeof useExpertProfile>;

/** Ручка контактов отвечает списком сохранённых строк, а не пустотой. */
type ContactsResponse = Contact[] | null;

/** Поля, которые уезжают одним PATCH профиля. */
function coreChanged(form: ExpertForm, baseline: ExpertForm): boolean {
  return (
    form.fullName.trim() !== baseline.fullName.trim() ||
    form.about.trim() !== baseline.about.trim() ||
    form.experience !== baseline.experience ||
    form.phone.trim() !== baseline.phone.trim() ||
    form.email.trim() !== baseline.email.trim() ||
    form.callFrom !== baseline.callFrom ||
    form.callTo !== baseline.callTo ||
    form.isNationwide !== baseline.isNationwide ||
    // Админские поля: в кабинете они не меняются никогда, и лишней проверки
    // здесь нет — без них PATCH просто не ушёл бы, а роль и верификация
    // остались бы прежними при горящей кнопке «Сохранить».
    form.role !== baseline.role ||
    form.isVerified !== baseline.isVerified
  );
}
