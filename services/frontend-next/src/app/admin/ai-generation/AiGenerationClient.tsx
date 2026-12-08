"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import { FilterField, FiltersButton, FiltersSheet } from "@/components/admin/FiltersSheet";
import { SegmentedControl } from "@/components/analytics/SegmentedControl";
import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { usePhone } from "@/components/cabinet/usePhone";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import {
  BASE_KEYS,
  EMPTY_BASE,
  EMPTY_OPTIONS,
  GPTUNNEL_COST_PER_GENERATION,
  LOW_BALANCE_RUB,
  buildPreview,
  incidentDuration,
  createTemplate,
  deleteTemplate,
  domainLabel,
  loadBaseSettings,
  loadGeneratedToday,
  loadGenerationEnabled,
  loadGptunnelBalance,
  loadGptunnelHealth,
  loadOptions,
  loadPrice,
  loadTemplates,
  loadTopupSettings,
  saveBaseSetting,
  saveGenerationEnabled,
  savePrice,
  saveTopupSettings,
  stylesFor,
  subjectsFor,
  templateTitle,
  updateTemplate,
  type BaseSettings,
  type GenerationDomain,
  type GenerationOptions,
  type GptunnelHealth,
  type PromptSettingKey,
  type PromptTemplate,
  type TemplateDraft,
} from "@/lib/admin-ai-generation";
import { DASH, formatMoscow, money, num, pluralWord } from "@/lib/format";

/**
 * ИИ-генерация фото — порт admin-ai-generation.js.
 *
 * Экран отвечает на четыре вопроса подряд: сколько сегодня сгенерировали, чем
 * это оплачивается, какими словами модель об этом просят и почём это людям.
 * Порядок разделов такой же, как был: он и есть порядок вопросов.
 *
 * Три решения, которых в оригинале не было.
 *
 * **Ноль и «не посчитали» разведены.** Оригинал печатал `0` там, где ответа не
 * пришло вовсе, и «сегодня ничего не генерировали» выглядело как «сервис
 * отвечает». Здесь у каждого числа три состояния, и молчание сервера рисуется
 * прочерком.
 *
 * **Промпты сохраняются по одному, но по одному же и откатываются.** Ручка
 * принимает один ключ за запрос, поэтому сохранение идёт циклом. Упавший
 * второй запрос оставляет первый сохранённым, и врать «не сохранилось» про всё
 * разом нельзя: экран говорит, что уехало, а что нет.
 *
 * **Правка базовых промптов заперта до нажатия «Редактировать».** Это не
 * украшение: три поля на 4000 символов каждое стоят открытыми на экране, куда
 * заходят посмотреть баланс, и случайный ввод в них меняет каждую следующую
 * генерацию площадки.
 */

type Filters = {
  domain: "all" | GenerationDomain;
  subject: string;
  style: string;
  status: "all" | "active" | "inactive";
};

const EMPTY_FILTERS: Filters = {
  domain: "all",
  subject: "all",
  style: "all",
  status: "all",
};

const DOMAIN_OPTIONS = [
  { value: "all", label: "Все" },
  { value: "interior", label: domainLabel("interior") },
  { value: "architecture", label: domainLabel("architecture") },
] as const;

const selectCls =
  "h-10 rounded-lg border-none bg-[#f0f2f4] pl-3 pr-9 text-sm text-neutral-text transition-colors focus:bg-white focus:outline-none focus:ring-2 focus:ring-primary";

export function AiGenerationClient() {
  const showToast = useToast();
  const confirm = useConfirm();

  // ─── Сводка ────────────────────────────────────────────────────
  const [generatedToday, setGeneratedToday] = useState<number | null | undefined>(
    undefined,
  );
  const [balance, setBalance] = useState<number | null | undefined>(undefined);
  const [health, setHealth] = useState<GptunnelHealth | null | undefined>(undefined);

  // ─── Базовые промпты ───────────────────────────────────────────
  const [base, setBase] = useState<BaseSettings | null>(null);
  const [baseDraft, setBaseDraft] = useState<BaseSettings>(EMPTY_BASE);
  const [baseEditing, setBaseEditing] = useState(false);
  const [baseSaving, setBaseSaving] = useState(false);

  // ─── Связки ────────────────────────────────────────────────────
  const [options, setOptions] = useState<GenerationOptions>(EMPTY_OPTIONS);
  const [templates, setTemplates] = useState<PromptTemplate[] | null>(null);
  const [templatesFailed, setTemplatesFailed] = useState(false);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [filters, setFilters] = useState<Filters>(EMPTY_FILTERS);
  const [draft, setDraft] = useState<(TemplateDraft & { id?: number }) | null>(null);
  // Телефон: селекты отбора в шторке, действия строки в «⋯», превью в шторке
  // по тапу — раздел ниже списка на телефоне не виден, и выбор строки
  // выглядел бы как ничего не случившееся.
  const phone = usePhone();
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [menuFor, setMenuFor] = useState<PromptTemplate | null>(null);
  const [previewOpen, setPreviewOpen] = useState(false);

  // ─── Цена и пополнение ─────────────────────────────────────────
  const [price, setPrice] = useState<number | null | undefined>(undefined);
  const [priceInput, setPriceInput] = useState("");
  const [minTopup, setMinTopup] = useState<number | null | undefined>(undefined);
  const [minTopupInput, setMinTopupInput] = useState("");
  const [topupEnabled, setTopupEnabled] = useState<boolean | null>(null);
  const [generationEnabled, setGenerationEnabled] = useState<boolean | null>(null);
  const [busySwitch, setBusySwitch] = useState<string | null>(null);

  const [copied, setCopied] = useState(false);

  const reloadTemplates = useCallback(async () => {
    setTemplatesFailed(false);
    setTemplates(null);
    const list = await loadTemplates();
    if (!list) {
      setTemplatesFailed(true);
      return;
    }
    setTemplates(list);
    setSelectedId((prev) =>
      prev !== null && list.some((t) => t.id === prev) ? prev : (list[0]?.id ?? null),
    );
  }, []);

  useEffect(() => {
    // Независимые загрузки идут разом: связаны из них только справочник и
    // список связок, и то лишь подписями.
    void loadGeneratedToday().then(setGeneratedToday);
    void loadGptunnelBalance().then(setBalance);
    void loadGptunnelHealth().then(setHealth);
    void loadOptions().then((data) => setOptions(data ?? EMPTY_OPTIONS));
    void loadBaseSettings().then((data) => {
      setBase(data ?? EMPTY_BASE);
      setBaseDraft(data ?? EMPTY_BASE);
    });
    void loadPrice().then((value) => {
      setPrice(value);
      if (value !== null) setPriceInput(String(Math.round(value / 100)));
    });
    void loadGenerationEnabled().then(setGenerationEnabled);
    void loadTopupSettings().then((settings) => {
      setMinTopup(settings ? settings.topup_min_kopecks : null);
      setTopupEnabled(settings ? settings.topup_enabled : null);
      if (settings) setMinTopupInput(String(Math.round(settings.topup_min_kopecks / 100)));
    });
    void reloadTemplates();
  }, [reloadTemplates]);

  const selected = useMemo(
    () => templates?.find((t) => t.id === selectedId) ?? null,
    [templates, selectedId],
  );

  const visible = useMemo(() => {
    if (!templates) return [];
    return templates.filter((t) => {
      if (filters.domain !== "all" && t.scope !== filters.domain) return false;
      if (filters.subject !== "all") {
        const [scope, raw] = filters.subject.split(":");
        if (t.scope !== scope) return false;
        const own = t.scope === "interior" ? t.room_id : t.building_type_id;
        if (own !== Number(raw)) return false;
      }
      if (filters.style !== "all") {
        const [scope, raw] = filters.style.split(":");
        if (t.scope !== scope || t.style_id !== Number(raw)) return false;
      }
      if (filters.status === "active" && !t.is_active) return false;
      if (filters.status === "inactive" && t.is_active) return false;
      return true;
    });
  }, [templates, filters]);

  const filtersCount =
    (filters.subject === "all" ? 0 : 1) +
    (filters.style === "all" ? 0 : 1) +
    (filters.status === "all" ? 0 : 1);

  const openEditor = (template: PromptTemplate) =>
    setDraft({
      id: template.id,
      scope: template.scope === "interior" ? "interior" : "architecture",
      subjectId: template.scope === "interior" ? template.room_id : template.building_type_id,
      styleId: template.style_id,
      prompt: template.prompt,
      is_active: template.is_active,
    });

  const copyPreview = () => {
    if (!selected || !base) return;
    const text = buildPreview(selected, base);
    try {
      void navigator.clipboard.writeText(text);
    } catch {
      /* без буфера обмена промпт можно выделить руками */
    }
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1800);
  };

  // Три селекта одни на строку и на шторку: на телефоне в шторке они во всю
  // ширину, на широком экране стоят в полосе рядом с доменом.
  const selectPhoneCls = phone ? "h-11 w-full" : "";
  const subjectSelect = (
    <select
      aria-label="Объект"
      className={`${selectCls} ${selectPhoneCls}`}
      value={filters.subject}
      onChange={(event) =>
        setFilters((f) => ({ ...f, subject: event.target.value }))
      }
    >
      <option value="all">Все объекты</option>
      {filterOptions(filters.domain, options, "subject").map((item) => (
        <option key={item.value} value={item.value}>
          {item.label}
        </option>
      ))}
    </select>
  );
  const styleSelect = (
    <select
      aria-label="Стиль"
      className={`${selectCls} ${selectPhoneCls}`}
      value={filters.style}
      onChange={(event) => setFilters((f) => ({ ...f, style: event.target.value }))}
    >
      <option value="all">Все стили</option>
      {filterOptions(filters.domain, options, "style").map((item) => (
        <option key={item.value} value={item.value}>
          {item.label}
        </option>
      ))}
    </select>
  );
  const statusSelect = (
    <select
      aria-label="Статус"
      className={`${selectCls} ${selectPhoneCls}`}
      value={filters.status}
      onChange={(event) =>
        setFilters((f) => ({ ...f, status: event.target.value as Filters["status"] }))
      }
    >
      <option value="all">Любой статус</option>
      <option value="active">Только активные</option>
      <option value="inactive">Только выключенные</option>
    </select>
  );


  const activeCount = templates?.filter((t) => t.is_active).length ?? null;

  /* ─── Базовые промпты ───────────────────────────────────────── */

  const baseChanged = base
    ? BASE_KEYS.some((key) => baseDraft[key] !== base[key])
    : false;

  async function submitBase() {
    if (!base) return;
    const empty = BASE_KEYS.find((key) => !baseDraft[key].trim());
    if (empty) {
      showToast("Промпты не могут быть пустыми", "error");
      return;
    }
    const changed = BASE_KEYS.filter((key) => baseDraft[key].trim() !== base[key]);
    if (changed.length === 0) {
      setBaseEditing(false);
      return;
    }
    const ok = await confirm({
      title: "Сохранить базовые промпты?",
      message: "Изменения сразу применятся ко всем новым генерациям.",
      confirmLabel: "Сохранить",
      icon: "notes",
    });
    if (!ok) return;

    setBaseSaving(true);
    const saved: Partial<BaseSettings> = {};
    try {
      for (const key of changed) {
        saved[key] = await saveBaseSetting(key, baseDraft[key].trim());
      }
      const next = { ...base, ...saved } as BaseSettings;
      setBase(next);
      setBaseDraft(next);
      setBaseEditing(false);
      showToast("Базовые промпты сохранены", "success");
    } catch (error) {
      // Часть ключей могла уехать до отказа: показываем то, что уже на
      // сервере, иначе поле врало бы про сохранённый текст.
      const next = { ...base, ...saved } as BaseSettings;
      setBase(next);
      showToast(
        Object.keys(saved).length
          ? `Сохранено не всё: ${(error as Error).message}`
          : (error as Error).message,
        "error",
      );
    } finally {
      setBaseSaving(false);
    }
  }

  /* ─── Связки ────────────────────────────────────────────────── */

  async function toggleTemplate(template: PromptTemplate) {
    try {
      const saved = await updateTemplate(template.id, { is_active: !template.is_active });
      setTemplates((prev) =>
        prev ? prev.map((t) => (t.id === saved.id ? saved : t)) : prev,
      );
    } catch (error) {
      showToast((error as Error).message, "error");
    }
  }

  async function removeTemplate(template: PromptTemplate) {
    const ok = await confirm({
      title: "Удалить связку?",
      message: `${templateTitle(template, options)}. Отменить нельзя.`,
      confirmLabel: "Удалить",
      danger: true,
      icon: "delete",
    });
    if (!ok) return;
    try {
      await deleteTemplate(template.id);
      setTemplates((prev) => {
        const next = prev ? prev.filter((t) => t.id !== template.id) : prev;
        setSelectedId((current) =>
          current === template.id ? (next?.[0]?.id ?? null) : current,
        );
        return next;
      });
      showToast("Связка удалена", "success");
    } catch (error) {
      showToast((error as Error).message, "error");
    }
  }

  /* ─── Цена ──────────────────────────────────────────────────── */

  async function submitPrice() {
    const rubles = Number.parseInt(priceInput, 10);
    if (Number.isNaN(rubles) || rubles < 0) {
      showToast("Введите цену числом", "error");
      return;
    }
    const kopecks = rubles * 100;
    if (kopecks === price) {
      showToast("Цена не изменилась", "info");
      return;
    }
    const ok = await confirm({
      title: "Изменить цену генерации?",
      message: `Новая цена ${num(rubles)} ₽ за фото начнёт действовать сразу.`,
      confirmLabel: "Изменить",
      icon: "sell",
    });
    if (!ok) return;
    try {
      const saved = await savePrice(kopecks);
      setPrice(saved);
      setPriceInput(String(Math.round(saved / 100)));
      showToast("Цена обновлена", "success");
    } catch (error) {
      showToast((error as Error).message, "error");
    }
  }

  /* ─── Пополнение ────────────────────────────────────────────── */

  async function submitMinTopup() {
    const rubles = Number.parseInt(minTopupInput, 10);
    if (Number.isNaN(rubles) || rubles < 1) {
      showToast("Введите сумму числом", "error");
      return;
    }
    const kopecks = rubles * 100;
    if (kopecks === minTopup) {
      showToast("Сумма не изменилась", "info");
      return;
    }
    const ok = await confirm({
      title: "Изменить минимальную сумму пополнения?",
      message: `Новый минимум ${num(rubles)} ₽ начнёт действовать сразу.`,
      confirmLabel: "Изменить",
      icon: "savings",
    });
    if (!ok) return;
    setBusySwitch("mintopup");
    try {
      const saved = await saveTopupSettings({ topup_min_kopecks: kopecks });
      setMinTopup(saved.topup_min_kopecks);
      setMinTopupInput(String(Math.round(saved.topup_min_kopecks / 100)));
      showToast("Минимальная сумма обновлена", "success");
    } catch (error) {
      showToast((error as Error).message, "error");
    } finally {
      setBusySwitch(null);
    }
  }

  async function flipSwitch(which: "topup" | "generation") {
    const current = which === "topup" ? topupEnabled : generationEnabled;
    if (current === null) return;
    const next = !current;
    const texts = SWITCH_TEXTS[which][next ? "on" : "off"];
    const ok = await confirm({
      title: texts.title,
      message: texts.message,
      confirmLabel: next ? "Включить" : "Выключить",
      danger: !next,
      icon: which === "topup" ? "account_balance_wallet" : "auto_awesome",
    });
    if (!ok) return;
    setBusySwitch(which);
    try {
      if (which === "topup") {
        const saved = await saveTopupSettings({ topup_enabled: next });
        setTopupEnabled(saved.topup_enabled);
      } else {
        setGenerationEnabled(await saveGenerationEnabled(next));
      }
      showToast(texts.toast, next ? "success" : "info");
    } catch (error) {
      showToast((error as Error).message, "error");
    } finally {
      setBusySwitch(null);
    }
  }

  /* ─── Разметка ──────────────────────────────────────────────── */

  const lowBalance = typeof balance === "number" && balance < LOW_BALANCE_RUB;
  const generations =
    typeof balance === "number" && balance > 0
      ? Math.floor(balance / GPTUNNEL_COST_PER_GENERATION)
      : null;

  return (
    <div className="flex flex-col gap-8">
      {/* ─── 1. Сводка ─────────────────────────────────────────── */}
      <section className="flex flex-col gap-4">
        <SectionHead
          icon="insights"
          title="Сводка"
          hint="Текущее состояние сервиса генерации"
        />
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div className="rounded-2xl border border-gray-100 bg-white p-5 shadow-sm">
            <div className="mb-3 flex items-center justify-between">
              <span className="flex size-11 items-center justify-center rounded-xl bg-blue-50">
                <span className="material-symbols-outlined text-2xl text-blue-600">
                  bolt
                </span>
              </span>
              <span className="rounded-md bg-[#f0f2f4] px-2 py-1 text-[11px] font-semibold uppercase tracking-wide text-neutral-text-secondary">
                сегодня
              </span>
            </div>
            {generatedToday === undefined ? (
              <Skeleton className="h-8 w-16" />
            ) : (
              <p className="text-3xl font-bold leading-none text-neutral-text">
                {num(generatedToday)}
              </p>
            )}
            <p className="mt-1.5 text-sm text-neutral-text-secondary">
              Сгенерировано фото за сутки
            </p>
          </div>

          <div
            className={`rounded-2xl border p-5 shadow-sm transition-colors duration-base ease-out ${
              lowBalance ? "border-red-200 bg-red-50" : "border-gray-100 bg-white"
            }`}
          >
            <div className="mb-3 flex items-center justify-between">
              <span
                className={`flex size-11 items-center justify-center rounded-xl ${
                  lowBalance ? "bg-red-100" : "bg-emerald-50"
                }`}
              >
                <span
                  className={`material-symbols-outlined text-2xl ${
                    lowBalance ? "text-red-600" : "text-emerald-600"
                  }`}
                >
                  account_balance_wallet
                </span>
              </span>
              <span className="rounded-md bg-[#f0f2f4] px-2 py-1 text-[11px] font-semibold uppercase tracking-wide text-neutral-text-secondary">
                GPTunnel
              </span>
            </div>
            {balance === undefined ? (
              <Skeleton className="h-8 w-28" />
            ) : (
              <div className="flex flex-wrap items-baseline gap-2">
                <p
                  className={`text-3xl font-bold leading-none ${
                    lowBalance ? "text-red-700" : "text-neutral-text"
                  }`}
                >
                  {balance === null ? DASH : `${num(Math.round(balance))} ₽`}
                </p>
                {generations !== null ? (
                  <span className="text-sm font-semibold text-neutral-text-secondary">
                    примерно {num(generations)}{" "}
                    {pluralWord(generations, "генерация", "генерации", "генераций")}
                  </span>
                ) : null}
              </div>
            )}
            <p
              className={`mt-1.5 flex items-center gap-1.5 text-sm ${
                balance === null || lowBalance
                  ? "text-red-600"
                  : "text-neutral-text-secondary"
              }`}
            >
              {balance === null || lowBalance ? (
                <span className="material-symbols-outlined text-base">warning</span>
              ) : null}
              {balance === undefined
                ? " "
                : balance === null
                  ? "Баланс не приехал. Обновите страницу."
                  : lowBalance
                    ? "Низкий баланс, пополните счёт"
                    : "Средств достаточно"}
            </p>
            {generations !== null ? (
              <p className="mt-1 text-xs text-neutral-text-secondary">
                Счёт генераций примерный: он считается по тарифу провайдера,
                {" "}
                {GPTUNNEL_COST_PER_GENERATION} ₽ за фото.
              </p>
            ) : null}
          </div>
        </div>
        <ProviderHealth health={health} />
      </section>

      <Divider />

      {/* ─── 2. Базовые промпты ────────────────────────────────── */}
      <section className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <SectionHead
            icon="notes"
            title="Базовые промпты"
            hint="Общие инструкции для всех генераций, на английском"
          />
          <div className="flex items-center gap-2">
            {baseEditing ? (
              <>
                <button
                  type="button"
                  onClick={() => {
                    setBaseDraft(base ?? EMPTY_BASE);
                    setBaseEditing(false);
                  }}
                  disabled={baseSaving}
                  className="h-10 rounded-lg border border-gray-200 bg-white px-4 text-sm font-medium text-gray-700 transition-colors hover:bg-gray-50 disabled:opacity-50"
                >
                  Отмена
                </button>
                <button
                  type="button"
                  onClick={submitBase}
                  disabled={baseSaving || !baseChanged}
                  className="flex h-10 items-center gap-2 rounded-lg bg-primary px-5 text-sm font-bold text-white shadow-sm transition-colors hover:bg-primary-dark disabled:opacity-50"
                >
                  <span className="material-symbols-outlined text-lg">save</span>
                  Сохранить
                </button>
              </>
            ) : (
              <>
                <span className="hidden items-center gap-1.5 rounded-lg bg-[#f0f2f4] px-2.5 py-1 text-xs font-medium text-neutral-text-secondary sm:flex">
                  <span className="material-symbols-outlined text-[15px]">lock</span>
                  Защита от случайных правок
                </span>
                <button
                  type="button"
                  onClick={() => setBaseEditing(true)}
                  disabled={base === null}
                  className="flex h-10 items-center gap-2 rounded-lg border border-gray-200 bg-white px-4 text-sm font-bold text-gray-700 shadow-sm transition-colors hover:bg-gray-50 disabled:opacity-50"
                >
                  <span className="material-symbols-outlined text-lg">edit</span>
                  Редактировать
                </button>
              </>
            )}
          </div>
        </div>

        {base === null ? (
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            {[0, 1, 2].map((i) => (
              <div
                key={i}
                className={`flex flex-col gap-2 rounded-2xl border border-gray-100 bg-white p-5 shadow-sm ${
                  i === 2 ? "lg:col-span-2" : ""
                }`}
              >
                <Skeleton className="h-4 w-1/2" />
                <Skeleton className="h-3 w-3/4" />
                <Skeleton className="h-24 w-full" />
              </div>
            ))}
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <BaseField
              icon="chair"
              iconClass="text-blue-600"
              label="Базовый промпт: интерьер"
              hint="Подставляется в начало каждой генерации интерьеров."
              value={baseDraft.base_interior}
              editing={baseEditing}
              onChange={(value) => setBaseDraft((d) => ({ ...d, base_interior: value }))}
            />
            <BaseField
              icon="apartment"
              iconClass="text-emerald-600"
              label="Базовый промпт: архитектура"
              hint="Подставляется в начало каждой генерации экстерьеров."
              value={baseDraft.base_architecture}
              editing={baseEditing}
              onChange={(value) =>
                setBaseDraft((d) => ({ ...d, base_architecture: value }))
              }
            />
            <BaseField
              className="lg:col-span-2"
              icon="deployed_code"
              iconClass="text-violet-600"
              label="Блок-инструкция про товары"
              hint="Защищает товары пользователя от искажений. Добавляется в конец каждого промпта, а плейсхолдер {products} подставляется списком товаров."
              value={baseDraft.products_instruction}
              editing={baseEditing}
              onChange={(value) =>
                setBaseDraft((d) => ({ ...d, products_instruction: value }))
              }
            />
          </div>
        )}
      </section>

      <Divider />

      {/* ─── 3. Связки ─────────────────────────────────────────── */}
      <section className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <SectionHead
            icon="link"
            title="Промпты связок"
            hint={
              templates === null
                ? "Комната или тип здания, умноженные на стиль"
                : `Комната или тип здания, умноженные на стиль. Активны ${num(activeCount)} из ${num(templates.length)}`
            }
          />
          <button
            type="button"
            onClick={() =>
              setDraft({
                scope: "interior",
                subjectId: options.rooms[0]?.id ?? null,
                styleId: options.interiorStyles[0]?.id ?? null,
                prompt: "",
                is_active: true,
              })
            }
            disabled={templates === null}
            className="flex h-10 items-center gap-2 whitespace-nowrap rounded-lg bg-primary px-5 text-sm font-bold text-white shadow-sm transition-colors hover:bg-primary-dark disabled:opacity-50"
          >
            <span className="material-symbols-outlined text-xl">add</span>
            Создать связку
          </button>
        </div>

        {phone ? (
          <div className="flex flex-col gap-2">
            <SegmentedControl
              options={DOMAIN_OPTIONS}
              value={filters.domain}
              onChange={(domain) =>
                setFilters((f) => ({ ...f, domain, subject: "all", style: "all" }))
              }
              ariaLabel="Тип связок"
              stretch
            />
            <FiltersButton
              count={filtersCount}
              onClick={() => setFiltersOpen(true)}
              className="w-full justify-center"
            />
            <FiltersSheet
              open={filtersOpen}
              onClose={() => setFiltersOpen(false)}
              count={filtersCount}
              onReset={() => setFilters((f) => ({ ...f, subject: "all", style: "all", status: "all" }))}
            >
              <FilterField label="Объект">{subjectSelect}</FilterField>
              <FilterField label="Стиль">{styleSelect}</FilterField>
              <FilterField label="Статус">{statusSelect}</FilterField>
            </FiltersSheet>
          </div>
        ) : (
          <div className="flex flex-wrap items-center gap-2 rounded-xl border border-gray-100 bg-white p-3 shadow-sm">
            <div className="flex shrink-0 items-center gap-1 rounded-lg bg-[#f0f2f4] p-1">
              {(["all", "interior", "architecture"] as const).map((value) => (
                <button
                  key={value}
                  type="button"
                  onClick={() =>
                    setFilters((f) => ({ ...f, domain: value, subject: "all", style: "all" }))
                  }
                  className={`rounded-lg px-3 py-1.5 text-sm transition-colors duration-fast ease-out ${
                    filters.domain === value
                      ? "bg-primary/10 font-semibold text-primary"
                      : "font-medium text-gray-600 hover:text-gray-900"
                  }`}
                >
                  {value === "all" ? "Все" : domainLabel(value)}
                </button>
              ))}
            </div>

            {subjectSelect}
            {styleSelect}
            {statusSelect}
          </div>
        )}

        {templatesFailed ? (
          <EmptyBox icon="error_outline" iconClass="text-red-400" text="Не удалось загрузить связки">
            <button
              type="button"
              onClick={() => void reloadTemplates()}
              className="flex items-center gap-2 text-sm font-semibold text-primary transition-colors hover:text-primary-dark"
            >
              <span className="material-symbols-outlined text-lg">refresh</span>
              Повторить
            </button>
          </EmptyBox>
        ) : templates === null ? (
          <div className="flex flex-col gap-2">
            {[0, 1, 2, 3, 4].map((i) => (
              <div
                key={i}
                className="flex items-center gap-3 rounded-xl border border-gray-100 bg-white p-3"
              >
                <Skeleton className="size-10 shrink-0 rounded-lg" />
                <div className="flex-1 space-y-2">
                  <Skeleton className="h-4 w-1/3" />
                  <Skeleton className="h-3 w-2/3" />
                </div>
                <Skeleton className="h-6 w-10 shrink-0 rounded-full" />
              </div>
            ))}
          </div>
        ) : visible.length === 0 ? (
          <EmptyBox icon="filter_alt_off" text="Связок по фильтру не нашлось" />
        ) : (
          <div className="flex flex-col gap-2">
            {visible.map((template) => {
              const interior = template.scope === "interior";
              const active = template.id === selectedId;
              return (
                <div
                  key={template.id}
                  role="button"
                  tabIndex={0}
                  onClick={() => {
                    setSelectedId(template.id);
                    if (phone) setPreviewOpen(true);
                  }}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      setSelectedId(template.id);
                      if (phone) setPreviewOpen(true);
                    }
                  }}
                  className={`flex cursor-pointer items-center gap-3 rounded-xl border p-3 transition-colors duration-fast ease-out ${
                    active
                      ? "border-primary bg-primary/5 shadow-sm"
                      : "border-gray-100 bg-white hover:border-gray-200 hover:bg-gray-50"
                  }`}
                >
                  <span
                    className={`flex size-10 shrink-0 items-center justify-center rounded-lg ${
                      interior ? "bg-blue-50" : "bg-emerald-50"
                    }`}
                  >
                    <span
                      className={`material-symbols-outlined text-[21px] ${
                        interior ? "text-blue-600" : "text-emerald-600"
                      }`}
                    >
                      {interior ? "chair" : "apartment"}
                    </span>
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <p className="line-clamp-2 text-sm font-bold text-neutral-text md:line-clamp-none md:truncate">
                        {templateTitle(template, options)}
                      </p>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                          interior
                            ? "bg-blue-50 text-blue-600"
                            : "bg-emerald-50 text-emerald-600"
                        }`}
                      >
                        {domainLabel(template.scope)}
                      </span>
                    </div>
                    <p className="mt-0.5 truncate text-xs text-neutral-text-secondary">
                      {template.prompt}
                    </p>
                  </div>
                  <div className="flex shrink-0 items-center gap-1">
                    <Switch
                      on={template.is_active}
                      label={template.is_active ? "Связка активна" : "Связка выключена"}
                      onClick={(event) => {
                        event.stopPropagation();
                        void toggleTemplate(template);
                      }}
                    />
                    {phone ? (
                      <button
                        type="button"
                        aria-haspopup="dialog"
                        aria-label={`Действия: ${templateTitle(template, options)}`}
                        onClick={(event) => {
                          event.stopPropagation();
                          setMenuFor(template);
                        }}
                        className="-mr-1.5 flex size-10 shrink-0 items-center justify-center rounded-lg text-gray-500 transition-colors active:bg-gray-100"
                      >
                        <span className="material-symbols-outlined text-[22px]">more_horiz</span>
                      </button>
                    ) : (
                      <>
                        <IconButton
                          icon="edit"
                          label="Редактировать связку"
                          onClick={(event) => {
                            event.stopPropagation();
                            openEditor(template);
                          }}
                        />
                        <IconButton
                          icon="delete"
                          label="Удалить связку"
                          danger
                          onClick={(event) => {
                            event.stopPropagation();
                            void removeTemplate(template);
                          }}
                        />
                      </>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      <BottomSheet
        open={menuFor !== null}
        onClose={() => setMenuFor(null)}
        title={menuFor ? templateTitle(menuFor, options) : ""}
        subtitle={menuFor ? domainLabel(menuFor.scope) : undefined}
      >
        <ul className="-mx-1 flex flex-col">
          {[
            {
              key: "edit",
              icon: "edit",
              label: "Изменить",
              danger: false,
              run: () => menuFor && openEditor(menuFor),
            },
            {
              key: "delete",
              icon: "delete",
              label: "Удалить",
              danger: true,
              run: () => menuFor && void removeTemplate(menuFor),
            },
          ].map((action) => (
            <li key={action.key}>
              <button
                type="button"
                onClick={() => {
                  setMenuFor(null);
                  action.run();
                }}
                className={`flex min-h-[52px] w-full items-center gap-3 rounded-xl px-3 py-2 text-left text-[15px] font-semibold transition-colors active:bg-gray-100 ${
                  action.danger ? "text-red-600" : "text-neutral-text"
                }`}
              >
                <span
                  className={`material-symbols-outlined text-[22px] ${
                    action.danger ? "text-red-500" : "text-neutral-text-secondary"
                  }`}
                >
                  {action.icon}
                </span>
                {action.label}
              </button>
            </li>
          ))}
        </ul>
      </BottomSheet>

      {phone ? (
        <BottomSheet
          open={previewOpen && selected !== null}
          onClose={() => setPreviewOpen(false)}
          title={selected ? templateTitle(selected, options) : ""}
          subtitle="Итоговый промпт, как он уйдёт в модель"
          wide
        >
          {selected && base ? (
            <div className="flex flex-col gap-3">
              <CopyButton copied={copied} onClick={copyPreview} />
              <div className="rounded-xl bg-[#0f1623] p-4">
                <pre className="m-0 whitespace-pre-wrap break-words font-mono text-[13px] leading-relaxed text-slate-300">
                  {buildPreview(selected, base)}
                </pre>
              </div>
            </div>
          ) : null}
        </BottomSheet>
      ) : null}

      {phone ? null : <Divider />}

      {/* ─── 4. Предпросмотр ───────────────────────────────────── */}
      {phone ? null : (
      <section className="flex flex-col gap-4">
        <SectionHead
          icon="visibility"
          title="Предпросмотр промпта"
          hint="Итоговый промпт, как он уйдёт в модель"
        />
        {selected && base ? (
          <div className="overflow-hidden rounded-2xl border border-gray-100 bg-white shadow-sm">
            <div className="flex items-center justify-between gap-3 border-b border-gray-100 px-5 py-3.5">
              <div className="flex min-w-0 items-center gap-2">
                <span
                  className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                    selected.scope === "interior"
                      ? "bg-blue-50 text-blue-600"
                      : "bg-emerald-50 text-emerald-600"
                  }`}
                >
                  {domainLabel(selected.scope)}
                </span>
                <p className="truncate text-sm font-bold text-neutral-text">
                  {templateTitle(selected, options)}
                </p>
              </div>
              <CopyButton copied={copied} onClick={copyPreview} />
            </div>
            <div className="overflow-x-auto bg-[#0f1623] p-5">
              <pre className="m-0 whitespace-pre-wrap break-words font-mono text-[13px] leading-relaxed text-slate-300">
                {buildPreview(selected, base)}
              </pre>
            </div>
          </div>
        ) : (
          <div className="flex flex-col items-center justify-center gap-3 rounded-2xl border border-dashed border-gray-200 py-12 text-center">
            <span className="material-symbols-outlined text-[44px] text-gray-300">
              ads_click
            </span>
            <p className="text-sm text-neutral-text-secondary">
              Выберите связку выше, чтобы увидеть собранный промпт
            </p>
          </div>
        )}
      </section>
      )}

      <Divider />

      {/* ─── 5. Цена ───────────────────────────────────────────── */}
      <section className="flex flex-col gap-4">
        <SectionHead
          icon="payments"
          title="Цена генерации"
          hint="Стоимость одного фото для пользователя. Применяется сразу"
        />
        <AmountRow
          icon="sell"
          iconWrapClass="bg-primary/10"
          iconClass="text-primary"
          caption="Текущая цена за одно фото"
          value={price}
          inputLabel="Новая цена, ₽"
          inputValue={priceInput}
          onInputChange={setPriceInput}
          min={0}
          disabled={price === undefined || price === null}
          busy={false}
          onSave={submitPrice}
        />
      </section>

      <Divider />

      {/* ─── 6. Пополнение и доступность ───────────────────────── */}
      <section className="flex flex-col gap-4">
        <SectionHead
          icon="tune"
          title="Пополнение и доступность"
          hint="Минимальная сумма пополнения и доступность функций"
        />
        <AmountRow
          icon="savings"
          iconWrapClass="bg-amber-50"
          iconClass="text-amber-600"
          caption="Текущий минимум пополнения"
          value={minTopup}
          inputLabel="Новый минимум, ₽"
          inputValue={minTopupInput}
          onInputChange={setMinTopupInput}
          min={1}
          // Без текущих значений PUT вслепую опаснее, чем неактивное поле:
          // сохранение записало бы минимум поверх того, которого мы не видели.
          disabled={minTopup === undefined || minTopup === null}
          busy={busySwitch === "mintopup"}
          onSave={submitMinTopup}
        />

        <div className="divide-y divide-gray-100 rounded-2xl border border-gray-100 bg-white shadow-sm">
          <SwitchRow
            icon="account_balance_wallet"
            title="Пополнение баланса"
            hint="Когда выключено, пользователи не могут пополнять баланс. Начисленные средства остаются доступны."
            on={topupEnabled}
            busy={busySwitch === "topup"}
            onFlip={() => void flipSwitch("topup")}
          />
          <SwitchRow
            icon="auto_awesome"
            title="ИИ-генерация фото"
            hint="Когда выключено, новые генерации фото недоступны всем пользователям."
            on={generationEnabled}
            busy={busySwitch === "generation"}
            onFlip={() => void flipSwitch("generation")}
          />
        </div>
      </section>

      <TemplateSheet
        draft={draft}
        options={options}
        onClose={() => setDraft(null)}
        onSaved={(saved, created) => {
          setTemplates((prev) => {
            if (!prev) return [saved];
            return created
              ? [saved, ...prev]
              : prev.map((t) => (t.id === saved.id ? saved : t));
          });
          setSelectedId(saved.id);
          setDraft(null);
          showToast(created ? "Связка создана" : "Связка обновлена", "success");
        }}
      />
    </div>
  );
}

/* ═══ Мелкие части ═══════════════════════════════════════════════ */

const SWITCH_TEXTS = {
  topup: {
    on: {
      title: "Включить пополнение баланса?",
      message: "Пополнение снова станет доступно всем пользователям.",
      toast: "Пополнение баланса включено",
    },
    off: {
      title: "Выключить пополнение баланса?",
      message: "Пользователи не смогут пополнять баланс, пока вы не включите его обратно.",
      toast: "Пополнение баланса выключено",
    },
  },
  generation: {
    on: {
      title: "Включить ИИ-генерацию?",
      message: "Генерация фото снова станет доступна всем пользователям.",
      toast: "ИИ-генерация включена",
    },
    off: {
      title: "Выключить ИИ-генерацию?",
      message: "Новые генерации фото станут недоступны всем пользователям.",
      toast: "ИИ-генерация выключена",
    },
  },
} as const;

function filterOptions(
  domain: Filters["domain"],
  options: GenerationOptions,
  kind: "subject" | "style",
): { value: string; label: string }[] {
  const parts: { value: string; label: string }[] = [];
  const push = (scope: GenerationDomain) => {
    const list =
      kind === "subject" ? subjectsFor(scope, options) : stylesFor(scope, options);
    for (const item of list) {
      parts.push({ value: `${scope}:${item.id}`, label: item.name });
    }
  };
  if (domain === "all" || domain === "interior") push("interior");
  if (domain === "all" || domain === "architecture") push("architecture");
  return parts;
}

function Divider() {
  return <div className="h-px bg-gray-100" />;
}

const HEALTH_STATUS: Record<GptunnelHealth["status"], { label: string; dot: string; text: string }> = {
  ok: { label: "Провайдер отвечает", dot: "bg-emerald-500", text: "text-neutral-text" },
  down: { label: "Провайдер не отвечает", dot: "bg-red-500", text: "text-red-700" },
  unknown: { label: "Проверка не идёт", dot: "bg-gray-300", text: "text-neutral-text" },
};

/**
 * Связь с GPTunnel: что показала последняя фоновая проверка и когда связь
 * пропадала. Причина сбоя пишется целиком, как её вернул провайдер: по
 * короткой подписи не понять, DNS это, сеть или отвергнутый ключ.
 */
function ProviderHealth({ health }: { health: GptunnelHealth | null | undefined }) {
  if (health === undefined) {
    return (
      <div className="rounded-2xl border border-gray-100 bg-white p-5 shadow-sm">
        <Skeleton className="h-5 w-48" />
      </div>
    );
  }
  if (health === null) {
    return (
      <div className="rounded-2xl border border-gray-100 bg-white p-5 text-sm text-red-600 shadow-sm">
        Состояние связи с GPTunnel не приехало. Обновите страницу.
      </div>
    );
  }
  const status = HEALTH_STATUS[health.status];
  const down = health.status === "down";
  return (
    <div
      className={`rounded-2xl border p-5 shadow-sm ${down ? "border-red-200 bg-red-50" : "border-gray-100 bg-white"}`}
    >
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
        <p className={`flex items-center gap-2 text-base font-bold ${status.text}`}>
          <span className={`size-2.5 shrink-0 rounded-full ${status.dot}`} />
          {status.label}
          {down && health.reason ? <span className="font-semibold">: {health.reason}</span> : null}
        </p>
        <p className="text-[13px] text-neutral-text-secondary">
          {health.checked_at
            ? `проверено ${formatMoscow(health.checked_at)}`
            : "на этом стенде связь не проверяется"}
        </p>
      </div>
      {down && health.error ? (
        <p className="mt-2 whitespace-pre-wrap break-words font-mono text-xs text-red-700">{health.error}</p>
      ) : null}

      <p className="mt-4 text-xs font-semibold uppercase tracking-wide text-neutral-text-secondary">
        Сбои связи
      </p>
      {health.incidents.length === 0 ? (
        <p className="mt-2 text-sm text-neutral-text-secondary">Сбоев не было.</p>
      ) : (
        <ul className="mt-2 flex max-h-96 flex-col divide-y divide-gray-100 overflow-y-auto">
          {health.incidents.map((incident) => (
            <li key={incident.id} className="py-2.5">
              <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5">
                <span className="text-sm font-semibold text-neutral-text">{incident.reason}</span>
                <span className="whitespace-nowrap text-[13px] text-neutral-text-secondary">
                  {formatMoscow(incident.started_at)}
                  {" · "}
                  {incident.ended_at ? incidentDuration(incident) : `идёт ${incidentDuration(incident)}`}
                </span>
              </div>
              <p className="mt-1 whitespace-pre-wrap break-words font-mono text-xs text-neutral-text-secondary">
                {incident.error}
              </p>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Skeleton({ className }: { className: string }) {
  return <div className={`animate-pulse rounded bg-gray-200 ${className}`} />;
}

function SectionHead({
  icon,
  title,
  hint,
}: {
  icon: string;
  title: string;
  hint: string;
}) {
  return (
    <div className="flex items-center gap-3">
      <span className="flex size-8 items-center justify-center rounded-lg bg-[#f0f2f4]">
        <span className="material-symbols-outlined text-lg text-neutral-text-secondary">
          {icon}
        </span>
      </span>
      <div>
        <h2 className="text-base font-bold text-neutral-text">{title}</h2>
        <p className="text-xs text-neutral-text-secondary">{hint}</p>
      </div>
    </div>
  );
}

function EmptyBox({
  icon,
  iconClass = "text-gray-300",
  text,
  children,
}: {
  icon: string;
  iconClass?: string;
  text: string;
  children?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center gap-3 rounded-xl border border-gray-100 bg-white py-12 text-center">
      <span className={`material-symbols-outlined text-[44px] ${iconClass}`}>{icon}</span>
      <p className="text-sm text-neutral-text-secondary">{text}</p>
      {children}
    </div>
  );
}

function BaseField({
  className = "",
  icon,
  iconClass,
  label,
  hint,
  value,
  editing,
  onChange,
}: {
  className?: string;
  icon: string;
  iconClass: string;
  label: string;
  hint: string;
  value: string;
  editing: boolean;
  onChange: (value: string) => void;
}) {
  return (
    <div
      className={`flex flex-col gap-2 rounded-2xl border border-gray-100 bg-white p-5 shadow-sm ${className}`}
    >
      <div className="flex items-center gap-2">
        <span className={`material-symbols-outlined text-lg ${iconClass}`}>{icon}</span>
        <label className="text-sm font-bold text-neutral-text">{label}</label>
      </div>
      <p className="text-xs text-neutral-text-secondary">{hint}</p>
      <textarea
        rows={10}
        readOnly={!editing}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className={`min-h-[220px] w-full resize-y rounded-lg border px-3.5 py-3 text-sm leading-relaxed transition-colors duration-fast ease-out ${
          editing
            ? "border-primary/40 bg-white text-neutral-text focus:outline-none focus:ring-2 focus:ring-primary"
            : "cursor-not-allowed border-transparent bg-[#f0f2f4] text-gray-400"
        }`}
      />
    </div>
  );
}

function CopyButton({ copied, onClick }: { copied: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="flex h-10 shrink-0 items-center justify-center gap-1.5 rounded-lg border border-gray-200 bg-white px-3 text-sm font-semibold text-neutral-text-secondary transition-colors hover:bg-gray-50 md:h-auto md:py-1.5 md:text-xs"
    >
      <span className="material-symbols-outlined text-[15px]">
        {copied ? "check" : "content_copy"}
      </span>
      {copied ? "Скопировано" : "Копировать"}
    </button>
  );
}

function Switch({
  on,
  label,
  disabled = false,
  onClick,
}: {
  on: boolean;
  label: string;
  disabled?: boolean;
  onClick: (event: React.MouseEvent) => void;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      aria-label={label}
      title={label}
      disabled={disabled}
      onClick={onClick}
      className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors duration-fast ease-out before:absolute before:-inset-2.5 before:content-[''] disabled:opacity-50 ${
        on ? "bg-primary" : "bg-gray-300"
      }`}
    >
      <span
        className={`inline-block size-5 rounded-full bg-white shadow-sm transition-transform duration-fast ease-settle ${
          on ? "translate-x-[22px]" : "translate-x-[2px]"
        }`}
      />
    </button>
  );
}

function SwitchRow({
  icon,
  title,
  hint,
  on,
  busy,
  onFlip,
}: {
  icon: string;
  title: string;
  hint: string;
  /** `null` — настройку не удалось прочитать, и трогать её вслепую нельзя. */
  on: boolean | null;
  busy: boolean;
  onFlip: () => void;
}) {
  return (
    <div className="flex items-center justify-between gap-4 p-5">
      <div className="flex min-w-0 items-start gap-4">
        <span className="flex size-11 shrink-0 items-center justify-center rounded-xl bg-[#f0f2f4]">
          <span className="material-symbols-outlined text-2xl text-neutral-text-secondary">
            {icon}
          </span>
        </span>
        <div className="min-w-0">
          <p className="text-sm font-bold text-neutral-text">{title}</p>
          <p className="mt-0.5 text-xs text-neutral-text-secondary">
            {on === null ? "Настройку не удалось прочитать. Обновите страницу." : hint}
          </p>
        </div>
      </div>
      <Switch
        on={on === true}
        disabled={on === null || busy}
        label={`${title}: ${on === true ? "включено" : "выключено"}`}
        onClick={onFlip}
      />
    </div>
  );
}

/** Строка «текущее значение плюс новое»: цена и минимум пополнения устроены одинаково. */
function AmountRow({
  icon,
  iconWrapClass,
  iconClass,
  caption,
  value,
  inputLabel,
  inputValue,
  onInputChange,
  min,
  disabled,
  busy,
  onSave,
}: {
  icon: string;
  iconWrapClass: string;
  iconClass: string;
  caption: string;
  /** Копейки. `undefined` — ещё грузится, `null` — спросить не удалось. */
  value: number | null | undefined;
  inputLabel: string;
  inputValue: string;
  onInputChange: (value: string) => void;
  min: number;
  disabled: boolean;
  busy: boolean;
  onSave: () => void;
}) {
  return (
    <div className="flex flex-col gap-5 rounded-2xl border border-gray-100 bg-white p-5 shadow-sm sm:flex-row sm:flex-wrap sm:items-end">
      <div className="flex items-center gap-4">
        <span
          className={`flex size-14 shrink-0 items-center justify-center rounded-xl ${iconWrapClass}`}
        >
          <span className={`material-symbols-outlined text-3xl ${iconClass}`}>{icon}</span>
        </span>
        <div>
          <p className="mb-0.5 text-xs text-neutral-text-secondary">{caption}</p>
          {value === undefined ? (
            <Skeleton className="h-8 w-20" />
          ) : (
            <p className="text-3xl font-bold leading-none text-neutral-text">
              {money(value)}
            </p>
          )}
        </div>
      </div>
      <div className="flex items-end gap-2 sm:ml-auto">
        <div className="flex flex-col gap-1">
          <label className="text-xs font-medium text-neutral-text-secondary">
            {inputLabel}
          </label>
          <input
            type="number"
            min={min}
            step={1}
            value={inputValue}
            disabled={disabled || busy}
            onChange={(event) => onInputChange(event.target.value)}
            className="h-[42px] w-32 rounded-lg border-none bg-[#f0f2f4] px-3.5 text-sm font-semibold text-neutral-text transition-colors focus:bg-white focus:outline-none focus:ring-2 focus:ring-primary disabled:opacity-50"
          />
        </div>
        <button
          type="button"
          onClick={onSave}
          disabled={disabled || busy}
          className="flex h-[42px] items-center gap-2 rounded-lg bg-primary px-5 text-sm font-bold text-white shadow-sm transition-colors hover:bg-primary-dark disabled:opacity-50"
        >
          <span className="material-symbols-outlined text-lg">save</span>
          Сохранить
        </button>
      </div>
    </div>
  );
}

function IconButton({
  icon,
  label,
  danger = false,
  onClick,
}: {
  icon: string;
  label: string;
  danger?: boolean;
  onClick: (event: React.MouseEvent) => void;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      onClick={onClick}
      className={`flex size-[34px] items-center justify-center rounded-lg text-gray-400 transition-colors duration-fast ease-out ${
        danger ? "hover:bg-red-50 hover:text-red-500" : "hover:bg-blue-50 hover:text-primary"
      }`}
    >
      <span className="material-symbols-outlined text-[19px]">{icon}</span>
    </button>
  );
}

/**
 * Создание и правка связки.
 *
 * Одна шторка на оба случая, потому что вопрос один: какими словами просить
 * модель про эту пару. Разница в том, что у существующей связки пара заперта:
 * `PromptTemplateUpdateRequest` объект и стиль не принимает, и выпадающий
 * список, который ничего не меняет, обещал бы больше, чем сервер умеет.
 *
 * Поверхность — общая шторка кабинета: на телефоне снизу, выше 768px диалог.
 * В Jinja здесь было своё окно со своим затемнением и своей кривой.
 */
function TemplateSheet({
  draft,
  options,
  onClose,
  onSaved,
}: {
  draft: (TemplateDraft & { id?: number }) | null;
  options: GenerationOptions;
  onClose: () => void;
  onSaved: (saved: PromptTemplate, created: boolean) => void;
}) {
  const [form, setForm] = useState<TemplateDraft | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!draft) return;
    setForm({
      scope: draft.scope,
      subjectId: draft.subjectId,
      styleId: draft.styleId,
      prompt: draft.prompt,
      is_active: draft.is_active,
    });
    setError(null);
  }, [draft]);

  const editing = draft?.id !== undefined;
  const current = form;

  async function submit() {
    if (!current) return;
    const prompt = current.prompt.trim();
    if (!prompt) {
      setError("Промпт не может быть пустым");
      return;
    }
    if (!editing && (!current.subjectId || !current.styleId)) {
      setError("Выберите объект и стиль");
      return;
    }
    setSaving(true);
    try {
      if (editing && draft?.id !== undefined) {
        const saved = await updateTemplate(draft.id, {
          prompt,
          is_active: current.is_active,
        });
        onSaved(saved, false);
      } else {
        const saved = await createTemplate({ ...current, prompt });
        onSaved(saved, true);
      }
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }

  function patch(next: Partial<TemplateDraft>) {
    setForm((prev) => (prev ? { ...prev, ...next } : prev));
    setError(null);
  }

  return (
    <BottomSheet
      open={draft !== null}
      onClose={onClose}
      dismissible={!saving}
      title={editing ? "Редактировать связку" : "Новая связка"}
      subtitle="Промпт пишется на английском"
      footer={
        <div className="flex gap-2.5">
          <button
            type="button"
            onClick={onClose}
            disabled={saving}
            className="h-12 flex-1 rounded-[10px] border border-gray-200 bg-white text-[15px] font-bold text-gray-700 disabled:opacity-50"
          >
            Отмена
          </button>
          <button
            type="button"
            onClick={submit}
            disabled={saving}
            className="h-12 flex-1 rounded-[10px] bg-primary text-[15px] font-bold text-white disabled:opacity-50"
          >
            {editing ? "Сохранить" : "Создать"}
          </button>
        </div>
      }
    >
      {current ? (
        <div className="flex flex-col gap-4">
          <div>
            <span className="mb-1.5 block text-sm font-medium text-gray-700">Тип</span>
            <div className="flex items-center gap-1 rounded-lg bg-[#f0f2f4] p-1">
              {(["interior", "architecture"] as const).map((scope) => (
                <button
                  key={scope}
                  type="button"
                  disabled={editing}
                  onClick={() =>
                    patch({
                      scope,
                      subjectId: subjectsFor(scope, options)[0]?.id ?? null,
                      styleId: stylesFor(scope, options)[0]?.id ?? null,
                    })
                  }
                  className={`flex-1 rounded-lg px-3 py-1.5 text-sm transition-colors duration-fast ease-out disabled:opacity-60 ${
                    current.scope === scope
                      ? "bg-primary/10 font-semibold text-primary"
                      : "font-medium text-gray-600 hover:text-gray-900"
                  }`}
                >
                  {domainLabel(scope)}
                </button>
              ))}
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            <label className="block">
              <span className="mb-1.5 block text-sm font-medium text-gray-700">
                {current.scope === "interior" ? "Комната" : "Тип здания"}
              </span>
              <select
                disabled={editing}
                value={current.subjectId ?? ""}
                onChange={(event) => patch({ subjectId: Number(event.target.value) })}
                className={`${selectCls} h-11 w-full disabled:opacity-60 md:h-10`}
              >
                {subjectsFor(current.scope, options).map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="block">
              <span className="mb-1.5 block text-sm font-medium text-gray-700">Стиль</span>
              <select
                disabled={editing}
                value={current.styleId ?? ""}
                onChange={(event) => patch({ styleId: Number(event.target.value) })}
                className={`${selectCls} h-11 w-full disabled:opacity-60 md:h-10`}
              >
                {stylesFor(current.scope, options).map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </select>
            </label>
          </div>

          {editing ? (
            <p className="text-xs text-neutral-text-secondary">
              Объект и стиль у существующей связки не меняются. Для другой пары создайте
              новую связку.
            </p>
          ) : null}

          <label className="block">
            <span className="mb-1.5 block text-sm font-medium text-gray-700">
              Промпт связки
            </span>
            <textarea
              rows={9}
              value={current.prompt}
              maxLength={4000}
              placeholder="A minimalist kitchen interior..."
              onChange={(event) => patch({ prompt: event.target.value })}
              className="min-h-[200px] w-full resize-y rounded-lg border-none bg-[#f0f2f4] px-3.5 py-3 text-sm leading-relaxed text-neutral-text transition-colors focus:bg-white focus:outline-none focus:ring-2 focus:ring-primary"
            />
          </label>

          {error ? (
            <p className="flex items-center gap-1 text-sm text-red-500">
              <span className="material-symbols-outlined text-base">error</span>
              {error}
            </p>
          ) : null}

          <div className="flex items-center justify-between gap-4 rounded-lg bg-[#f0f2f4] px-4 py-3">
            <div>
              <p className="text-sm font-semibold text-neutral-text">Активна</p>
              <p className="text-xs text-neutral-text-secondary">
                Использовать связку в новых генерациях
              </p>
            </div>
            <Switch
              on={current.is_active}
              label="Связка активна"
              onClick={() => patch({ is_active: !current.is_active })}
            />
          </div>
        </div>
      ) : null}
    </BottomSheet>
  );
}
