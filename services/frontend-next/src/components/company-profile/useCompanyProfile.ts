"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { usePendingUpload } from "@/components/cabinet/usePendingUpload";
import { useUnsavedGuard } from "@/components/cabinet/useUnsavedGuard";

import { useToast } from "@/components/ui/Toast";
import { apiFetch } from "@/lib/auth-client";
import {
  attachLogo,
  collectContacts,
  collectPhones,
  companyBase,
  contactTypeFor,
  errorFrom,
  formFrom,
  formsEqual,
  loadCities,
  loadCompanyProfile,
  validateContact,
  uploadLogoFile,
  validateLogo,
  type Branch,
  type City,
  type CompanyProfile,
  type CompanyScope,
  type ProfileForm,
} from "@/lib/company-profile";

import type { BranchPayload } from "./BranchesSection";

/**
 * Состояние формы профиля компании — общее кабинету (/profile) и админке
 * (/admin/companies/{id}). Экран один, отличается только адрес ручек и три
 * блока вокруг формы; см. `src/lib/company-profile.ts`.
 *
 * Состояний два: `form` — то, что видно на экране, `baseline` — то, что лежит
 * на сервере. «Есть несохранённые изменения» — это их сравнение, а не флаг,
 * который выставляют обработчики: флаг рано или поздно расходится с правдой
 * (правку отменили руками — флаг остался), а сравнение не умеет.
 *
 * Города, «по всей России» и точки продаж живут вне этой пары: они уходят на
 * сервер сразу, и `baseline` для них двигается тем же действием.
 */

export type LoadState = "loading" | "ready" | "error";

type Options = {
  /** Чей профиль: `"me"` в кабинете, номер компании в админке. */
  scope: CompanyScope;
  /**
   * Уходит ли в PATCH переключатель писем о заказах.
   *
   * Он есть только на админском экране. В кабинете тем же полем распоряжается
   * /account, и слать его отсюда значило бы возвращать значение, прочитанное
   * при открытии страницы: человек выключил письма в соседней вкладке, потом
   * сохранил здесь имя — и письма вернулись без единого слова на экране.
   */
  orderEmails?: boolean;
  /**
   * Что сделать после удачного сохранения. Кабинету это `router.refresh()`:
   * имя и логотип компании рисует сервер в каркасе, и без обновления сайдбар
   * остался бы с прежним именем до перезагрузки страницы.
   */
  onSaved?: () => void;
};

export function useCompanyProfile({ scope, orderEmails = false, onSaved }: Options) {
  const toast = useToast();

  const [state, setState] = useState<LoadState>("loading");
  const [company, setCompany] = useState<CompanyProfile | null>(null);
  const [allCities, setAllCities] = useState<City[]>([]);
  const [branches, setBranches] = useState<Branch[]>([]);
  const [form, setForm] = useState<ProfileForm | null>(null);
  const [baseline, setBaseline] = useState<ProfileForm | null>(null);

  const [pendingLogo, setPendingLogo] = useState<File | null>(null);
  const [pendingLogoUrl, setPendingLogoUrl] = useState<string | null>(null);
  const [logoDeleted, setLogoDeleted] = useState(false);
  const [saving, setSaving] = useState(false);

  // Логотип уезжает в бакет сразу при выборе, а на карточку встаёт по
  // «Сохранить» (`PUT .../logo`): «Отмена» по-прежнему ничего не оставляет.
  const uploadLogo = useCallback((file: File) => uploadLogoFile(scope, file), [scope]);
  const logoUpload = usePendingUpload(uploadLogo);

  const uidCounter = useRef(0);
  const nextUid = useCallback(() => `ph${++uidCounter.current}`, []);

  // Счётчик попыток загрузки: кнопка «Повторить» на экране ошибки двигает его,
  // и эффект ниже идёт за карточкой заново. Перезагружать документ ради этого
  // незачем, а другого способа перезапустить эффект нет.
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let alive = true;
    void (async () => {
      setState("loading");
      const [loaded, cities] = await Promise.all([
        loadCompanyProfile(scope),
        loadCities(),
      ]);
      if (!alive) return;
      if (!loaded) {
        setState("error");
        return;
      }
      const snapshot = formFrom(loaded, nextUid);
      setCompany(loaded);
      setAllCities(cities);
      setBranches(loaded.branches ?? []);
      setForm(snapshot);
      setBaseline(structuredClone(snapshot));
      setState("ready");
    })();
    return () => {
      alive = false;
    };
  }, [scope, nextUid, attempt]);

  // Превью выбранного логотипа. Object URL освобождается при смене файла —
  // иначе каждая примерка оставляла бы за собой копию картинки в памяти.
  useEffect(() => {
    if (!pendingLogo) {
      setPendingLogoUrl(null);
      return;
    }
    const url = URL.createObjectURL(pendingLogo);
    setPendingLogoUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [pendingLogo]);

  const logoDirty = !!pendingLogo || logoDeleted;
  const dirty = !!form && !!baseline && (logoDirty || !formsEqual(form, baseline));

  const workHoursInvalid =
    !!form && !!form.workFrom && !!form.workTo && form.workFrom >= form.workTo;

  // Уход с несохранёнными правками спрашивает общая защита кабинета: своя
  // шторка на ссылки и «Назад», окно браузера только на закрытие вкладки. Она
  // здесь, а не в экранах: профиль один на кабинет и админку.
  useUnsavedGuard(dirty);

  const patchForm = useCallback((patch: Partial<ProfileForm>) => {
    setForm((prev) => (prev ? { ...prev, ...patch } : prev));
  }, []);

  // ─── Логотип ──────────────────────────────────────────────────
  function pickLogo(file: File) {
    const error = validateLogo(file);
    if (error) {
      toast(error, "error");
      return;
    }
    setPendingLogo(file);
    setLogoDeleted(false);
    logoUpload.start(file);
    // Новый логотип возвращает публикацию, если её сняли только из-за удаления
    // старого: без логотипа профиль всё равно скрыт из поиска.
    if (baseline?.isPublished && form && !form.isPublished) {
      patchForm({ isPublished: true });
    }
  }

  function deleteLogo() {
    setPendingLogo(null);
    logoUpload.reset();
    setLogoDeleted(true);
    // Без логотипа профиль из поиска скрывается — показываем это сразу, а не
    // после сохранения.
    patchForm({ isPublished: false });
  }

  function undoLogoDelete() {
    setLogoDeleted(false);
    if (baseline?.isPublished) patchForm({ isPublished: true });
  }

  const shownLogo = logoDeleted
    ? null
    : (pendingLogoUrl ?? company?.logo_thumbnail ?? company?.logo ?? null);

  // ─── География: сохраняется сразу ─────────────────────────────
  /**
   * Дослать города и «по всей России» до операции с точкой продаж.
   *
   * Точка привязывается к городу, которого у компании может ещё не быть в
   * списке: человек добавил город и тут же завёл в нём точку. Сервер выводит
   * город по координатам и откажет, если такого города у компании нет.
   */
  const flushGeo = useCallback(async (): Promise<boolean> => {
    if (!form || !baseline) return false;
    const same =
      form.isNationwide === baseline.isNationwide &&
      form.cities.map((city) => city.id).sort((a, b) => a - b).join(",") ===
        baseline.cities.map((city) => city.id).sort((a, b) => a - b).join(",");
    if (same) return true;

    const response = await apiFetch(companyBase(scope), {
      method: "PATCH",
      body: {
        city_ids: form.cities.map((city) => city.id),
        is_nationwide: form.isNationwide,
      },
    });
    if (!response || !response.ok) {
      toast(await errorFrom(response, "Не удалось сохранить города"), "error");
      return false;
    }
    setBaseline((prev) =>
      prev ? { ...prev, cities: form.cities, isNationwide: form.isNationwide } : prev,
    );
    return true;
  }, [form, baseline, scope, toast]);

  function addCity(city: City) {
    if (!form) return;
    patchForm({ cities: [...form.cities, city] });
  }

  function removeCity(cityId: number) {
    if (!form) return;
    if (branches.some((branch) => branch.city_id === cityId)) {
      const name = form.cities.find((city) => city.id === cityId)?.name ?? "";
      toast(
        `Нельзя убрать «${name}»: в городе есть точки продаж. Сначала удалите или перенесите их.`,
        "error",
      );
      return;
    }
    const affected = form.phones.filter((phone) => phone.city_id === cityId);
    patchForm({
      cities: form.cities.filter((city) => city.id !== cityId),
      // Номера города остаются, но становятся общими: молча удалять чужие
      // телефоны из-за правки географии нельзя.
      phones: form.phones.map((phone) =>
        phone.city_id === cityId ? { ...phone, city_id: null } : phone,
      ),
    });
    if (affected.length) {
      const name = form.cities.find((city) => city.id === cityId)?.name ?? "";
      toast(`Номера города «${name}» стали общими номерами компании.`, "warning");
    }
  }

  // ─── Точки продаж: сохраняются сразу ──────────────────────────
  async function saveBranch(
    branchId: number | null,
    payload: BranchPayload,
  ): Promise<Branch | null> {
    if (!(await flushGeo())) return null;

    const response = await apiFetch(
      branchId
        ? `${companyBase(scope)}/branches/${branchId}`
        : `${companyBase(scope)}/branches`,
      { method: branchId ? "PATCH" : "POST", body: payload },
    );
    if (!response || !response.ok) {
      toast(
        await errorFrom(
          response,
          branchId
            ? "Не удалось сохранить точку продаж"
            : "Не удалось добавить точку продаж",
        ),
        "error",
      );
      return null;
    }

    const saved = (await response.json()) as Branch;
    const previousCityId = branchId
      ? (branches.find((branch) => branch.id === branchId)?.city_id ?? null)
      : null;
    const firstInCity =
      !!saved.city_id &&
      saved.city_id !== previousCityId &&
      !branches.some(
        (branch) => branch.city_id === saved.city_id && branch.id !== saved.id,
      );

    setBranches((prev) => {
      const index = prev.findIndex((branch) => branch.id === saved.id);
      if (index === -1) return [...prev, saved];
      const next = [...prev];
      next[index] = saved;
      return next;
    });

    // Первая точка в городе забирает себе номера, висевшие на самом городе:
    // уровня «город» рядом с точкой в этом городе больше не существует.
    if (firstInCity) {
      const move = (current: ProfileForm): ProfileForm => ({
        ...current,
        phones: current.phones.map((phone) =>
          phone.city_id === saved.city_id
            ? { ...phone, branch_id: saved.id, city_id: null }
            : phone,
        ),
      });
      setForm((prev) => (prev ? move(prev) : prev));
      setBaseline((prev) => (prev ? move(prev) : prev));
      toast(
        `Номера города «${saved.city_name ?? ""}» перенесены в новую точку.`,
        "info",
      );
    }

    toast(branchId ? "Точка продаж обновлена" : "Точка продаж добавлена", "success");
    return saved;
  }

  async function deleteBranch(branchId: number): Promise<boolean> {
    const response = await apiFetch(`${companyBase(scope)}/branches/${branchId}`, {
      method: "DELETE",
    });
    if (!response || (!response.ok && response.status !== 204)) {
      toast(await errorFrom(response, "Не удалось удалить точку продаж"), "error");
      return false;
    }
    setBranches((prev) => prev.filter((branch) => branch.id !== branchId));
    // Номера удалённой точки уходят вместе с ней — так же поступает сервер.
    const drop = (current: ProfileForm): ProfileForm => ({
      ...current,
      phones: current.phones.filter((phone) => phone.branch_id !== branchId),
    });
    setForm((prev) => (prev ? drop(prev) : prev));
    setBaseline((prev) => (prev ? drop(prev) : prev));
    toast("Точка продаж удалена", "success");
    return true;
  }

  // ─── Сохранение ───────────────────────────────────────────────
  async function save() {
    if (!form || !company || !dirty) return;
    if (!form.name.trim()) {
      toast("Укажите название компании", "error");
      return;
    }
    if (workHoursInvalid) {
      toast("Проверьте время работы — окончание должно быть позже начала", "error");
      return;
    }
    const badContact = form.contacts.find(
      (contact) => validateContact(contactTypeFor(contact.name), contact.value) !== null,
    );
    if (badContact) {
      toast("Проверьте формат контактных данных", "error");
      return;
    }

    setSaving(true);
    try {
      let logo = company.logo;
      let logoThumbnail = company.logo_thumbnail;

      if (pendingLogo) {
        // Файл уже едет или доехал: ждём его, а не грузим заново.
        const uploaded = await logoUpload.settle();
        if (!uploaded) {
          throw new Error("Логотип не загрузился. Нажмите «Повторить» под ним");
        }
        await attachLogo(scope, uploaded);
        logo = uploaded.logo_url;
        logoThumbnail = uploaded.logo_thumbnail;
        // Логотип уже на карточке: повтор «Сохранить» после сбоя ниже не
        // должен ставить его второй раз, а превью — откатываться к прежнему.
        setCompany((prev) =>
          prev ? { ...prev, logo: uploaded.logo_url, logo_thumbnail: uploaded.logo_thumbnail } : prev,
        );
        setPendingLogo(null);
        logoUpload.reset();
      } else if (logoDeleted) {
        const response = await apiFetch(`${companyBase(scope)}/logo`, {
          method: "DELETE",
        });
        if (!response || (!response.ok && response.status !== 204)) {
          throw new Error(await errorFrom(response, "Не удалось удалить логотип"));
        }
        logo = null;
        logoThumbnail = null;
      }

      const profileResponse = await apiFetch(companyBase(scope), {
        method: "PATCH",
        body: {
          name: form.name.trim(),
          about: form.about.trim() || null,
          description: form.description.trim() || null,
          city_ids: form.cities.map((city) => city.id),
          is_nationwide: form.isNationwide,
          is_published: form.isPublished,
          ...(orderEmails
            ? { order_email_notifications: form.orderEmailNotifications }
            : {}),
          work_hours: {
            days: form.workDays,
            from: form.workFrom || null,
            to: form.workTo || null,
          },
        },
      });
      if (!profileResponse || !profileResponse.ok) {
        throw new Error(await errorFrom(profileResponse, "Ошибка при сохранении данных"));
      }

      const contacts = collectContacts(form.contacts);
      const contactsResponse = await apiFetch(`${companyBase(scope)}/contacts`, {
        method: "PUT",
        body: { contacts },
      });
      if (!contactsResponse || !contactsResponse.ok) {
        throw new Error(
          await errorFrom(contactsResponse, "Ошибка при сохранении контактов"),
        );
      }

      const phonesResponse = await apiFetch(`${companyBase(scope)}/phones`, {
        method: "PUT",
        body: { phones: collectPhones(form.phones) },
      });
      if (!phonesResponse || !phonesResponse.ok) {
        throw new Error(
          await errorFrom(phonesResponse, "Ошибка при сохранении телефонов"),
        );
      }
      // Список телефонов перечитываем из ответа: сервер мог свести номер
      // города к точке продаж, и форма должна показывать то, что сохранено.
      const savedPhones = (await phonesResponse.json()) as {
        value: string;
        name: string | null;
        branch_id: number | null;
        city_id: number | null;
      }[];
      const phones = (savedPhones ?? []).map((phone) => ({
        uid: nextUid(),
        value: phone.value || "",
        name: phone.name || "",
        branch_id: phone.branch_id ?? null,
        city_id: phone.city_id ?? null,
      }));

      const saved: ProfileForm = { ...form, contacts, phones };
      setForm(saved);
      setBaseline(structuredClone(saved));
      setCompany({
        ...company,
        name: saved.name.trim(),
        logo,
        logo_thumbnail: logoThumbnail,
      });
      setPendingLogo(null);
      logoUpload.reset();
      setLogoDeleted(false);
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
    setPendingLogo(null);
    logoUpload.reset();
    setLogoDeleted(false);
  }

  return {
    state,
    reload: () => setAttempt((value) => value + 1),
    company,
    setCompany,
    form,
    baseline,
    allCities,
    branches,
    dirty,
    saving,
    workHoursInvalid,
    shownLogo,
    logoDeleted,
    logoUploading: logoUpload.status === "uploading",
    logoUploadError: logoUpload.status === "error" ? logoUpload.error : null,
    retryLogoUpload: logoUpload.retry,
    nextUid,
    patchForm,
    pickLogo,
    deleteLogo,
    undoLogoDelete,
    addCity,
    removeCity,
    saveBranch,
    deleteBranch,
    save,
    cancel,
  };
}

export type CompanyProfileController = ReturnType<typeof useCompanyProfile>;
