"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { useCabinetUser } from "@/components/cabinet/CabinetUserProvider";
import { usePendingUpload } from "@/components/cabinet/usePendingUpload";
import { useToast } from "@/components/ui/Toast";
import { loadCities, type City } from "@/lib/cities";
import {
  attachLogo,
  uploadLogoFile,
  validateLogo,
  type CompanyProfile,
  type Phone,
} from "@/lib/company-profile";
import {
  DONE_STEP,
  EMPTY_SETUP_FORM,
  SETUP_STEPS,
  TOTAL_STEPS,
  createCompany,
  formFrom,
  probeCompany,
  renameCompany,
  savePhone,
  saveStep,
  stepFilled,
  trackOnboarding,
  validateName,
  validatePhone,
  validateWorkHours,
  type SetupForm,
  type StepNumber,
} from "@/lib/company-setup";

/**
 * Состояние мастера настройки профиля компании.
 *
 * Устройство то же, что у мастера специалиста: `form` — то, что на экране,
 * `saved` — то, что уже лежит на сервере. Сохраняется не всё разом по кнопке, а
 * каждый шаг по «Далее», и это не разнобой с профилем: мастер проходят один раз
 * и часто с телефона, между шагами звонят и отвлекаются, а незавершённый мастер
 * должен оставлять после себя заполненную половину карточки, а не пустоту.
 *
 * Первый шаг стоит особняком: до него компании может не быть вовсе, и «Далее»
 * там либо создаёт её, либо переименовывает существующую. Всё, что идёт дальше,
 * без компании невозможно, поэтому шаги 2-5 в этот момент уже опираются на
 * готовую карточку.
 */

export type LoadState = "loading" | "ready" | "error";

export function useCompanySetup() {
  const toast = useToast();
  const { user, track } = useCabinetUser();

  const [state, setState] = useState<LoadState>("loading");
  const [step, setStep] = useState<StepNumber>(1);
  /** Куда шли последним переходом: от этого зависит сторона появления карточки. */
  const [direction, setDirection] = useState<"forward" | "back">("forward");
  const [busy, setBusy] = useState(false);

  /** Карточка компании: `null` — её ещё не создали. */
  const [company, setCompany] = useState<CompanyProfile | null>(null);
  const [allCities, setAllCities] = useState<City[]>([]);

  const [form, setForm] = useState<SetupForm>(EMPTY_SETUP_FORM);
  const [saved, setSaved] = useState<SetupForm>(EMPTY_SETUP_FORM);

  /**
   * Телефоны с привязкой к городу и точке продаж. Мастер их не показывает и не
   * правит, но обязан вернуть серверу: ручка заменяет список целиком.
   */
  const [phones, setPhones] = useState<Phone[]>([]);

  const [logoFile, setLogoFile] = useState<File | null>(null);
  const [logoPreview, setLogoPreview] = useState<string | null>(null);
  /** Адрес уже загруженного логотипа: он же приезжает с карточкой. */
  const [logoUploaded, setLogoUploaded] = useState<string | null>(null);
  /**
   * Файл уезжает в бакет сразу при выборе, а на карточку встаёт по «Далее»:
   * пока человек читает шаг, загрузка уже идёт, а «Пропустить» ничего не ставит.
   */
  const uploadLogo = useCallback((file: File) => uploadLogoFile("me", file), []);
  const logoUpload = usePendingUpload(uploadLogo);
  const { start: startLogoUpload, reset: resetLogoUpload } = logoUpload;

  /** Ошибки первого шага стоят под своими полями, а не в тосте. */
  const [nameError, setNameError] = useState<string | null>(null);
  const [phoneError, setPhoneError] = useState<string | null>(null);

  // Мастер закончен нормально: отметку «бросил» после этого слать нельзя.
  const done = useRef(false);
  const [attempt, setAttempt] = useState(0);

  // ─── Загрузка ────────────────────────────────────────────────

  useEffect(() => {
    let alive = true;
    void (async () => {
      setState("loading");
      // Отсутствие карточки — нормальное начало мастера, а не ошибка. Ошибка —
      // только молчание сервера: приняв его за «компании нет», мастер отправил
      // бы POST поверх уже заполненной карточки. Города нужны в любом случае.
      const [probe, cities] = await Promise.all([probeCompany(), loadCities()]);
      if (!alive) return;

      if (probe.status === "unknown") {
        setState("error");
        return;
      }

      setAllCities(cities);
      if (probe.status === "found") {
        const loaded = probe.company;
        setCompany(loaded);
        setPhones(loaded.phones ?? []);
        const snapshot = formFrom(loaded);
        setForm(snapshot);
        setSaved(structuredClone(snapshot));
        setLogoUploaded(loaded.logo_thumbnail || loaded.logo || null);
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
    if (state === "ready") track(`setup_started_${user.user_type}`);
    // Событие визита шлётся один раз за заход, а не на каждую перерисовку.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state === "ready"]);

  // Превью выбранного логотипа. Object URL освобождается при смене файла:
  // иначе каждая примерка оставляет за собой копию картинки в памяти.
  useEffect(() => {
    if (!logoFile) {
      setLogoPreview(null);
      return;
    }
    const url = URL.createObjectURL(logoFile);
    setLogoPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [logoFile]);

  /**
   * Уход с недопройденного мастера. Отметка нужна отчёту: она отвечает на
   * вопрос «на каком шаге люди закрывают вкладку». Шлём её только после
   * создания компании — до него уходить, собственно, не с чего, и оригинал
   * сторожил это тем же условием. `pagehide`, а не `beforeunload`: на iOS
   * второе не срабатывает вовсе.
   */
  useEffect(() => {
    function onLeave() {
      if (done.current || !company) return;
      trackOnboarding(step, "abandoned");
    }
    window.addEventListener("pagehide", onLeave);
    return () => window.removeEventListener("pagehide", onLeave);
  }, [step, company]);

  const patch = useCallback((next: Partial<SetupForm>) => {
    setForm((prev) => ({ ...prev, ...next }));
  }, []);

  const hasLogo = !!logoFile || !!logoUploaded;
  const filled = stepFilled(step, form, hasLogo);
  const hoursError = validateWorkHours(form.workFrom, form.workTo);

  // ─── Логотип ─────────────────────────────────────────────────

  /**
   * Выбранный файл. Проверка та же, что в профиле: JPEG, PNG, WebP до 2 МБ.
   *
   * Оригинал негодный файл отбрасывал молча: перетащенный PDF просто ничего не
   * делал, и человек тащил его второй раз. Отказ теперь называют словами.
   */
  const pickLogo = useCallback(
    (file: File) => {
      const problem = validateLogo(file);
      if (problem) {
        toast(problem, "error");
        return;
      }
      setLogoFile(file);
      startLogoUpload(file);
    },
    [toast, startLogoUpload],
  );

  /** «Выбрать другой» до загрузки — это просто отмена выбора. */
  const clearLogo = useCallback(() => {
    setLogoFile(null);
    resetLogoUpload();
  }, [resetLogoUpload]);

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
    advance();
  }

  /** Дальше по мастеру, а с последнего шага — на экран «готово». */
  function advance() {
    if (step === TOTAL_STEPS) {
      done.current = true;
      track(`setup_completed_${user.user_type}`);
      goTo(DONE_STEP, "forward");
      return;
    }
    goTo((step + 1) as StepNumber, "forward");
  }

  /** Сохранить набранное на шаге и пойти дальше. */
  async function forward() {
    if (busy) return;

    if (step === 1 && !checkFirstStep()) return;
    if (step === 5 && hoursError) {
      toast(hoursError, "error");
      return;
    }

    setBusy(true);
    try {
      if (step === 1) {
        await saveFirstStep();
      } else if (step === 2) {
        await saveLogo();
      } else {
        await saveStep(step, form, saved);
      }

      setSaved(structuredClone(form));
      trackOnboarding(step, filled ? "completed" : "skipped");
      advance();
    } catch (error) {
      // Шаг не пропускает вперёд: молча потерять набранное хуже, чем показать
      // отказ. Выход при этом остаётся — «Пропустить» рядом ничего не сохраняет.
      toast(error instanceof Error ? error.message : "Не удалось сохранить", "error");
    } finally {
      setBusy(false);
    }
  }

  /** Проверки первого шага. Сообщения стоят под полями, а не в тосте. */
  function checkFirstStep(): boolean {
    const badName = validateName(form.name);
    setNameError(badName);
    const badPhone = validatePhone(form.phone);
    setPhoneError(badPhone);
    return !badName && !badPhone;
  }

  /**
   * Первый шаг: компания и телефон.
   *
   * Порядок обязателен. Компания создаётся первой: телефон принадлежит ей, и
   * ручка телефонов без карточки отвечает 404. После создания карточку
   * перечитываем — POST отдаёт только номер компании, а дальше по мастеру
   * нужны её поля.
   */
  async function saveFirstStep(): Promise<void> {
    const name = form.name.trim();

    if (!company) {
      await createCompany(name);
      track(`signup_completed_${user.user_type}`);
      const probe = await probeCompany();
      if (probe.status === "found") {
        setCompany(probe.company);
        setPhones(probe.company.phones ?? []);
      }
    } else if (name !== saved.name.trim()) {
      // Имя без изменений не переписываем: возврат на первый шаг и «Далее» —
      // обычное движение по мастеру, а не правка.
      await renameCompany(name);
    }

    if (form.phone.trim() !== saved.phone.trim()) {
      await savePhone(form.phone, phones);
      setPhones((prev) => {
        const bound = prev.filter((item) => item.branch_id || item.city_id);
        const value = form.phone.trim();
        return value
          ? [{ value, name: null, branch_id: null, city_id: null }, ...bound]
          : bound;
      });
    }
  }

  /**
   * Второй шаг: ставим логотип, только если его выбрали в этот заход. Файл к
   * этому времени уже доехал или ещё едет — ждём его, а не грузим заново.
   */
  async function saveLogo(): Promise<void> {
    if (!logoFile) return;
    const uploaded = await logoUpload.settle();
    if (!uploaded) throw new Error("Логотип не загрузился. Нажмите «Повторить» под ним");
    await attachLogo("me", uploaded);
    // Превью остаётся тем же object URL: подмена на серверный адрес дала бы
    // мигание там, где ничего не изменилось.
    setLogoUploaded(uploaded.logo_thumbnail || uploaded.logo_url);
    setLogoFile(null);
    logoUpload.reset();
  }

  return {
    state,
    reload: () => setAttempt((value) => value + 1),
    meta: SETUP_STEPS[Math.min(step, TOTAL_STEPS) - 1],
    step,
    direction,
    busy,
    company,
    allCities,
    form,
    filled,
    hasLogo,
    logoName: logoFile?.name ?? null,
    shownLogo: logoPreview ?? logoUploaded,
    logoUploading: logoUpload.status === "uploading",
    logoUploadError: logoUpload.status === "error" ? logoUpload.error : null,
    retryLogoUpload: logoUpload.retry,
    nameError,
    phoneError,
    hoursError,
    patch,
    pickLogo,
    clearLogo,
    clearNameError: () => setNameError(null),
    clearPhoneError: () => setPhoneError(null),
    back,
    skip,
    forward,
  };
}

export type SetupController = ReturnType<typeof useCompanySetup>;
