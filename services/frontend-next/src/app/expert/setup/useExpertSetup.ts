"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { useCabinetUser } from "@/components/cabinet/CabinetUserProvider";
import { usePendingUpload } from "@/components/cabinet/usePendingUpload";
import { useToast } from "@/components/ui/Toast";
import { apiFetch, errorFrom } from "@/lib/auth-client";
import {
  EXPERT_API,
  attachAvatar,
  loadCities,
  loadSpecializations,
  uploadAvatarFile,
  type AvatarPick,
  type City,
  type SpecialistProfile,
  type Specialization,
} from "@/lib/expert-profile";
import {
  EMPTY_SETUP_FORM,
  SETUP_STEPS,
  TOTAL_STEPS,
  createProfile,
  probeProfile,
  saveStep,
  stepFilled,
  trackOnboarding,
  type SetupForm,
  type StepNumber,
} from "@/lib/expert-setup";

/**
 * Состояние мастера настройки профиля специалиста.
 *
 * Устройство то же, что у формы профиля: `form` — то, что на экране, `saved` —
 * то, что уже лежит на сервере. Но сохраняется здесь не всё разом по кнопке, а
 * каждый шаг по «Далее», и это не разнобой: мастер проходят один раз с
 * телефона, между шагами звонят и отвлекаются, а незавершённый мастер должен
 * оставлять после себя заполненную половину карточки, а не пустоту.
 *
 * Роль специалиста (эксперт или мастер) до первого шага неизвестна: карточки
 * ещё нет. Её приносит ответ на создание профиля, и только после этого можно
 * спросить справочник специализаций — список без роли предложил бы мастеру
 * профессии дизайнера. Ровно поэтому справочник грузится вторым заходом и в
 * профиле.
 */

export type LoadState = "loading" | "ready" | "error";

export function useExpertSetup() {
  const toast = useToast();
  const { track } = useCabinetUser();

  const [state, setState] = useState<LoadState>("loading");
  const [step, setStep] = useState<StepNumber>(1);
  /** Куда шли последним переходом: от этого зависит сторона появления карточки. */
  const [direction, setDirection] = useState<"forward" | "back">("forward");
  const [busy, setBusy] = useState(false);

  const [profile, setProfile] = useState<SpecialistProfile | null>(null);
  const [specializations, setSpecializations] = useState<Specialization[]>([]);
  const [allCities, setAllCities] = useState<City[]>([]);

  const [form, setForm] = useState<SetupForm>(EMPTY_SETUP_FORM);
  const [saved, setSaved] = useState<SetupForm>(EMPTY_SETUP_FORM);

  const [avatarFile, setAvatarFile] = useState<File | null>(null);
  const [avatarThumb, setAvatarThumb] = useState<Blob | null>(null);
  const [avatarPreview, setAvatarPreview] = useState<string | null>(null);
  const [avatarUploaded, setAvatarUploaded] = useState<string | null>(null);
  /**
   * Снимок уезжает в бакет сразу после обрезки, а на карточку встаёт по
   * «Далее»: пока человек смотрит на круг, загрузка уже идёт, а «Пропустить»
   * ничего не ставит.
   */
  const uploadPick = useCallback((pick: AvatarPick) => uploadAvatarFile("me", pick), []);
  const avatarUpload = usePendingUpload(uploadPick);

  // Мастер закончен нормально: отметку «бросил» после этого слать нельзя.
  const done = useRef(false);
  const [attempt, setAttempt] = useState(0);

  // ─── Загрузка ────────────────────────────────────────────────

  useEffect(() => {
    let alive = true;
    void (async () => {
      setState("loading");
      // Отсутствие карточки — нормальное начало мастера, а не ошибка. Ошибка —
      // только молчание сервера: приняв его за «карточки нет», мастер отправил
      // бы POST поверх уже заполненного профиля. Города нужны в любом случае и
      // от роли не зависят.
      const [probe, cities] = await Promise.all([probeProfile(), loadCities()]);
      if (!alive) return;

      if (probe.status === "unknown") {
        setState("error");
        return;
      }

      setAllCities(cities);
      if (probe.status === "found") {
        const loaded = probe.profile;
        setProfile(loaded);
        const snapshot = formFrom(loaded);
        setForm(snapshot);
        setSaved(structuredClone(snapshot));
        setAvatarUploaded(loaded.avatar_thumbnail || loaded.avatar || null);
        const specs = await loadSpecializations(loaded.role);
        if (!alive) return;
        setSpecializations(specs);
      }
      setState("ready");
    })();
    return () => {
      alive = false;
    };
  }, [attempt]);

  // Первый шаг открыт уже тем, что страница загрузилась.
  useEffect(() => {
    trackOnboarding(1, "started");
  }, []);

  useEffect(() => {
    if (state === "ready") track(`setup_started_${profile?.role ?? "specialist"}`);
    // Событие визита шлётся один раз: зависимость от `profile` вернула бы его
    // после создания карточки вторым заходом.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state === "ready"]);

  // Превью выбранного портрета. Object URL освобождается при смене файла —
  // иначе каждая примерка оставляет за собой копию картинки в памяти.
  useEffect(() => {
    if (!avatarThumb) {
      setAvatarPreview(null);
      return;
    }
    const url = URL.createObjectURL(avatarThumb);
    setAvatarPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [avatarThumb]);

  /**
   * Уход с недопройденного мастера. Отметка нужна отчёту: она отвечает на
   * вопрос «на каком шаге люди закрывают вкладку». `pagehide`, а не
   * `beforeunload`: на iOS второе не срабатывает вовсе.
   */
  useEffect(() => {
    function onLeave() {
      if (done.current || !profile) return;
      trackOnboarding(step, "abandoned");
    }
    window.addEventListener("pagehide", onLeave);
    return () => window.removeEventListener("pagehide", onLeave);
  }, [step, profile]);

  const patch = useCallback((next: Partial<SetupForm>) => {
    setForm((prev) => ({ ...prev, ...next }));
  }, []);

  const hasAvatar = !!avatarFile || !!avatarUploaded;
  const filled = stepFilled(step, form, hasAvatar);

  // ─── Портрет ─────────────────────────────────────────────────

  /** Тот же договор, что у `AvatarPicker` в профиле: пять полей и ничего больше. */
  const avatarTarget = {
    shownAvatar: avatarPreview ?? avatarUploaded,
    // Удалять здесь нечего: карточка ещё не опубликована, а «Удалить» под
    // кругом просто отменяет выбор файла.
    avatarDeleted: false,
    avatarUploading: avatarUpload.status === "uploading",
    avatarUploadError: avatarUpload.status === "error" ? avatarUpload.error : null,
    retryAvatarUpload: avatarUpload.retry,
    applyAvatar: (file: File, thumbnail: Blob) => {
      setAvatarFile(file);
      setAvatarThumb(thumbnail);
      avatarUpload.start({ file, thumbnail });
    },
    /**
     * «Удалить» под кругом. Пока снимок не уехал, это просто отмена выбора.
     *
     * Но шаг с фотографией уже мог быть пройден, а потом человек вернулся
     * назад: тогда снимок лежит на сервере, и убрать его только с экрана
     * значит соврать. Откладывать удаление до кнопки, как это делает профиль,
     * здесь нечем: следующая кнопка — «Далее», и она про следующий шаг.
     */
    deleteAvatar: () => {
      setAvatarFile(null);
      setAvatarThumb(null);
      avatarUpload.reset();
      if (!avatarUploaded) return;
      setAvatarUploaded(null);
      void (async () => {
        const response = await apiFetch(EXPERT_API.avatar, { method: "DELETE" });
        if (!response || (!response.ok && response.status !== 204)) {
          toast(await errorFrom(response, "Не удалось удалить фото"), "error");
        }
      })();
    },
    undoDeleteAvatar: () => {},
  };

  /**
   * Второй шаг: ставим снимок, только если его выбрали в этот заход. Файл к
   * этому времени уже доехал или ещё едет — ждём его, а не грузим заново.
   */
  async function uploadAvatar(): Promise<void> {
    if (!avatarFile) return;
    const uploaded = await avatarUpload.settle();
    if (!uploaded) throw new Error("Фото не загрузилось. Нажмите «Повторить» под ним");
    await attachAvatar("me", uploaded);
    // Превью остаётся тем же object URL: подмена на серверный адрес дала бы
    // мигание там, где ничего не изменилось.
    setAvatarUploaded(uploaded.thumbnail_url || uploaded.avatar_url);
    setAvatarFile(null);
    avatarUpload.reset();
  }

  // ─── Переходы ────────────────────────────────────────────────

  function goTo(next: StepNumber, way: "forward" | "back") {
    setDirection(way);
    setStep(next);
    trackOnboarding(next, "started");
  }

  function back() {
    if (step === 1 || busy) return;
    goTo((step - 1) as StepNumber, "back");
  }

  /** Мимо шага, ничего не сохраняя. Выход из мастера есть всегда. */
  function skip() {
    if (busy) return;
    trackOnboarding(step, "skipped");
    if (step === TOTAL_STEPS) {
      void leave();
      return;
    }
    goTo((step + 1) as StepNumber, "forward");
  }

  /** Сохранить набранное на шаге и пойти дальше. */
  async function forward() {
    if (busy) return;
    const name = form.fullName.trim();
    if (step === 1 && !name) {
      toast("Введите имя и фамилию", "error");
      return;
    }

    setBusy(true);
    try {
      if (step === 1) {
        if (profile) {
          await saveStep(1, form, saved);
        } else {
          const created = await createProfile(name);
          setProfile(created);
          track(`signup_completed_${created.role || "specialist"}`);
          // Роль известна только теперь — за справочником идём сразу, чтобы к
          // третьему шагу он уже приехал.
          void loadSpecializations(created.role).then(setSpecializations);
        }
      } else if (step === 2) {
        await uploadAvatar();
      } else {
        await saveStep(step, form, saved);
      }

      setSaved(structuredClone(form));
      trackOnboarding(step, filled ? "completed" : "skipped");

      if (step === TOTAL_STEPS) {
        await leave();
        return;
      }
      goTo((step + 1) as StepNumber, "forward");
    } catch (error) {
      // Шаг не пропускает вперёд: молча потерять набранное хуже, чем показать
      // отказ. Выход при этом остаётся — «Пропустить» рядом ничего не сохраняет.
      toast(error instanceof Error ? error.message : "Не удалось сохранить", "error");
    } finally {
      setBusy(false);
    }
  }

  /**
   * Из мастера в кабинет. Переход документом, а не роутером: кабинет рисует
   * сервер по свежей карточке — имя и портрет стоят в сайдбаре и в нижней
   * панели, — а клиентский переход показал бы их такими, какими они были до
   * мастера.
   */
  async function leave() {
    done.current = true;
    track(`setup_completed_${profile?.role ?? "specialist"}`);
    window.location.assign("/expert/portfolio");
    // Обещание, которое не разрешится: страница уже уходит, и вернуть кнопку в
    // рабочее состояние значило бы мигнуть ею напоследок.
    await new Promise(() => {});
  }

  return {
    state,
    reload: () => setAttempt((value) => value + 1),
    meta: SETUP_STEPS[step - 1],
    step,
    direction,
    busy,
    profile,
    specializations,
    allCities,
    form,
    filled,
    hasAvatar,
    avatarTarget,
    patch,
    back,
    skip,
    forward,
  };
}

export type SetupController = ReturnType<typeof useExpertSetup>;

/** Карточка с сервера в поля мастера. Пустое значение — пустая строка, не null. */
function formFrom(profile: SpecialistProfile): SetupForm {
  return {
    fullName: profile.full_name || "",
    specializationIds: (profile.specializations ?? []).map((item) => item.id),
    experience:
      profile.experience_years === null || profile.experience_years === undefined
        ? ""
        : String(profile.experience_years),
    isNationwide: !!profile.is_nationwide,
    cities: (profile.cities ?? []).map((city) => ({ id: city.id, name: city.name })),
    phone: profile.phone_number || "",
    email: profile.email || "",
    contacts: (profile.contacts ?? []).map((contact) => ({
      name: contact.name || "",
      value: contact.value || "",
    })),
    about: profile.about || "",
  };
}
