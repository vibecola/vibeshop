"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { FieldError, focusField } from "@/components/cabinet/FieldError";
import { PageColumn } from "@/components/cabinet/PageColumn";
import { SaveBar } from "@/components/cabinet/SaveBar";
import { useUnsavedGuard } from "@/components/cabinet/useUnsavedGuard";
import { DateField } from "@/components/ui/DateField";
import {
  cancelDiscount,
  fetchCurrentDiscount,
  saveDiscount,
  type CurrentDiscount,
  type DiscountOwner,
} from "@/lib/company-discount";
import {
  addDays,
  buildDiscountBody,
  categoryProducts,
  categoryTree,
  coverageLine,
  DRAFT_FORM,
  flattenTree,
  formOf,
  MAX_DAYS_AHEAD,
  MODES,
  moscowDay,
  orphanCategories,
  PERCENT_ERROR,
  PERCENT_PRESETS,
  percentFieldView,
  percentValue,
  sameDiscountForm,
  separatePicks,
  termLabel,
  type DiscountForm,
  type DiscountFormErrors,
} from "@/lib/company-discount-logic";
import { plural } from "@/lib/format";
import { adminProductScope, cabinetProductScope } from "@/lib/product-scope";

import { CategoryTree } from "./CategoryTree";
import { ProductPicker } from "./ProductPicker";
import {
  BTN_DANGER,
  BTN_GHOST,
  BTN_PRIMARY,
  CARD,
  FIELD,
  REVEAL,
  SEGMENT_INPUT,
  segmentClass,
} from "./ui";

/**
 * Экран «Промокод»: купон с итогом, размер и срок, на какие товары.
 *
 * Один на кабинет компании (`/discounts`) и админку
 * (`/admin/companies/{id}/discount`). Различие — `companyId`: `null` значит
 * «компания из сессии», число — адрес админских ручек и ключ поиска товаров
 * админа с фильтром по компании. Второй экран с теми же полями разошёлся бы с
 * этим на первой же правке.
 *
 * Скидка у компании одна, поэтому форма одна и та же ставит новую и меняет
 * действующую: сервер закрывает прежнюю строку и заводит новую. Без скидки
 * экран показывает карточку «Промокода пока нет», и форма открывается
 * черновиком (`DRAFT_FORM`) по кнопке.
 *
 * Сохранение — общая полоса кабинета `SaveBar`: она появляется, только когда
 * есть что сохранять, и умеет откатить правки. Итог («на какие товары») и
 * снятие стоят в карточке купона: они видны и без правок. Снятие спрашивают в
 * самой карточке, а не окном: вопрос стоит рядом с кнопкой, которую нажали, и
 * Esc его закрывает.
 *
 * Ответ сервера (409, когда скидку только что изменили в другой вкладке, и
 * 422 про набор) показывается его же словами в карточке купона.
 */

type Load = "loading" | "error" | "ready";

const NO_DISCOUNT: CurrentDiscount = {
  discount: null,
  products_affected: 0,
  category_options: [],
};

export function DiscountsClient({
  companyId = null,
  breadcrumbs,
}: {
  companyId?: DiscountOwner;
  breadcrumbs?: React.ReactNode;
}) {
  const [load, setLoad] = useState<Load>("loading");
  const [current, setCurrent] = useState<CurrentDiscount>(NO_DISCOUNT);
  const [form, setForm] = useState<DiscountForm>(DRAFT_FORM);
  /** Без сохранённой скидки: открыт черновик, а не карточка «Промокода пока нет». */
  const [drafting, setDrafting] = useState(false);
  const [errors, setErrors] = useState<DiscountFormErrors>({});
  const [serverError, setServerError] = useState<string | null>(null);
  /** Идёт снятие. Сохранение — `saving`: его показывает `SaveBar`. */
  const [busy, setBusy] = useState(false);
  const [saving, setSaving] = useState(false);
  const [justSaved, setJustSaved] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const keepRef = useRef<HTMLButtonElement>(null);
  const askRef = useRef<HTMLButtonElement>(null);
  /** Вопрос закрыли без снятия: фокус возвращается на кнопку, которая его открыла. */
  const returnFocus = useRef(false);
  /** Текст поля «или своя», пока оно в работе (`percentFieldView`). */
  const [typed, setTyped] = useState<string | null>(null);

  // Область поиска товаров одна на весь экран: новый объект на каждый рендер
  // перезапускал бы поиск в `ProductPicker`.
  const productScope = useMemo(
    () => (companyId === null ? cabinetProductScope() : adminProductScope(companyId)),
    [companyId],
  );

  const today = useMemo(() => moscowDay(), []);
  const active = current.discount;
  const saved = useMemo(() => (active ? formOf(active) : null), [active]);
  const editing = active !== null || drafting;
  const dirty = saved ? !sameDiscountForm(form, saved) : drafting;
  useUnsavedGuard(dirty && load === "ready");

  const options = current.category_options;
  const flat = useMemo(() => flattenTree(categoryTree(options)), [options]);

  const apply = useCallback((data: CurrentDiscount) => {
    setCurrent({ ...data, category_options: data.category_options ?? [] });
    setForm(data.discount ? formOf(data.discount) : DRAFT_FORM);
    setDrafting(false);
    setErrors({});
    setServerError(null);
  }, []);

  const reload = useCallback(async () => {
    setLoad("loading");
    const result = await fetchCurrentDiscount(companyId);
    if (!result.ok) {
      setLoad("error");
      return;
    }
    apply(result.data);
    setLoad("ready");
  }, [apply, companyId]);

  useEffect(() => {
    void reload();
  }, [reload]);

  useEffect(() => {
    if (confirming) {
      keepRef.current?.focus();
    } else if (returnFocus.current) {
      returnFocus.current = false;
      askRef.current?.focus();
    }
  }, [confirming]);

  const closeConfirm = () => {
    returnFocus.current = true;
    setConfirming(false);
  };

  /**
   * Откат из `SaveBar`: к сохранённому промокоду, а у черновика, которого на
   * сервере нет, — к карточке «Промокода пока нет».
   */
  const undo = () => {
    setForm(saved ?? DRAFT_FORM);
    if (!saved) setDrafting(false);
    setTyped(null);
    setErrors({});
    setServerError(null);
  };

  const patch = (next: Partial<DiscountForm>) => {
    setForm((prev) => ({ ...prev, ...next }));
    setServerError(null);
    setJustSaved(false);
  };

  const submit = async () => {
    const built = buildDiscountBody(form, today);
    if (!built.ok) {
      setErrors(built.errors);
      if (built.errors.percent) return focusField("promo-own");
      if (built.errors.endsOn) return focusField("promo-till");
      if (built.errors.selection) return focusField("promo-selection");
      return;
    }
    setErrors({});
    setSaving(true);
    const result = await saveDiscount(companyId, built.body);
    setSaving(false);
    if (!result.ok) {
      setServerError(result.error);
      return;
    }
    apply(result.data);
    setJustSaved(true);
  };

  const remove = async () => {
    setBusy(true);
    const result = await cancelDiscount(companyId);
    setBusy(false);
    if (!result.ok) {
      closeConfirm();
      setServerError(result.error);
      return;
    }
    setConfirming(false);
    apply({ ...NO_DISCOUNT, category_options: current.category_options });
    setJustSaved(false);
  };

  const percentOk = percentValue(form.percent);
  const percentView = percentFieldView(form.percent, typed);
  const picks = separatePicks(form);
  const orphans = orphanCategories(form.categoryIds, options, active?.categories ?? []);
  const coverage = coverageLine(
    {
      mode: form.mode,
      categoryCount: form.categoryIds.length - orphans.length,
      categoryProducts: categoryProducts(form.categoryIds, options, form.excludeOnSale),
      separateCount: picks.length,
      exact: dirty ? null : current.products_affected,
    },
    plural,
  );
  const status = !active
    ? "Новый промокод, ещё не сохранён"
    : dirty
      ? "Изменения не сохранены"
      : "Промокод действует";

  return (
    <PageColumn className="@container">
      {breadcrumbs}
      <header>
        <h1 className="m-0 mb-1.5 font-display text-2xl font-bold leading-[1.15] tracking-[-0.01em] text-neutral-text @min-[700px]:text-[28px]">
          Промокод
        </h1>
        <p className="m-0 max-w-[600px] text-neutral-text-secondary">
          Покупатели увидят скидку в корзине приложения Благоустрой: промокод подставится сам. Цены
          на карточках товаров не меняются.
        </p>
      </header>

      {load === "loading" ? (
        <div className={CARD} aria-busy="true">
          <div className="h-12 w-56 animate-pulse rounded-lg bg-gray-200" />
          <div className="mt-5 h-11 w-full animate-pulse rounded-lg bg-gray-200" />
          <div className="mt-3 h-11 w-2/3 animate-pulse rounded-lg bg-gray-200" />
        </div>
      ) : null}

      {load === "error" ? (
        <div className={`${CARD} flex flex-col items-start gap-3`}>
          <p className="m-0 text-neutral-text">Не удалось загрузить промокод.</p>
          <button type="button" onClick={() => void reload()} className={BTN_PRIMARY}>
            Повторить
          </button>
        </div>
      ) : null}

      {load === "ready" && !editing ? (
        <section
          className={`${CARD} flex max-w-[640px] flex-col items-start gap-4 @min-[700px]:p-8`}
        >
          <div className="flex items-center rounded-lg border-2 border-dashed border-[#b8c2cc] px-[18px] py-2.5">
            <span className="font-display text-[26px] font-bold tracking-[0.04em] text-neutral-text-secondary">
              БЛАГО
            </span>
          </div>
          <h2 className="m-0 font-display text-xl font-bold">Промокода пока нет</h2>
          <p className="m-0 text-[#4a5866]">
            {companyId === null
              ? "Добавьте промокод БЛАГО, и покупатели приложения увидят скидку на ваши товары прямо в корзине. Процент и товары, на которые он действует, выбираете вы."
              : "Добавьте промокод БЛАГО, и покупатели приложения увидят скидку на товары компании прямо в корзине. Процент и товары, на которые он действует, выбираете вы."}
          </p>
          <button
            type="button"
            className={BTN_PRIMARY}
            onClick={() => {
              setForm(DRAFT_FORM);
              setErrors({});
              setServerError(null);
              setJustSaved(false);
              setDrafting(true);
            }}
          >
            Добавить промокод БЛАГО
          </button>
        </section>
      ) : null}

      {load === "ready" && editing ? (
        <>
          <section className={`${CARD} flex flex-col gap-4 @min-[700px]:px-6 @min-[700px]:py-5`}>
            <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
              <div className="flex items-center rounded-lg border-2 border-dashed border-primary bg-[#eef5fe] px-[18px] py-2.5">
                <span className="font-display text-[26px] font-bold tracking-[0.04em] text-primary-dark">
                  БЛАГО
                </span>
                <span className="ml-3.5 border-l-2 border-dashed border-[#9cc6f7] pl-3.5 font-display text-[26px] font-bold text-primary-dark">
                  −{percentOk ?? "…"}%
                </span>
              </div>
              <div className="min-w-0 flex-[1_1_220px]">
                <div aria-live="polite">
                  {justSaved ? (
                    <div className={`flex items-start gap-1.5 font-bold text-[#1b6b2a] ${REVEAL}`}>
                      <svg
                        width="18"
                        height="18"
                        viewBox="0 0 18 18"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="2"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        aria-hidden="true"
                        className="mt-[3px] shrink-0"
                      >
                        <path d="m3.5 9.5 3.5 3.5 7.5-8" />
                      </svg>
                      <span>Сохранено. Новые условия уже действуют в корзине приложения.</span>
                    </div>
                  ) : (
                    <div className="text-base font-bold">{status}</div>
                  )}
                </div>
                <div className="mt-0.5 text-sm text-neutral-text-secondary">
                  {termLabel(form.dated, form.endsOn)}
                </div>
                <div className="mt-0.5 text-sm text-neutral-text">{coverage}</div>
              </div>
              {active && !confirming ? (
                <button
                  ref={askRef}
                  type="button"
                  disabled={busy || saving}
                  onClick={() => setConfirming(true)}
                  className="-mx-3 h-11 cursor-pointer rounded-lg px-3 font-bold text-[#c62828] transition-[scale,background-color] duration-fast ease-settle active:scale-[0.97] disabled:cursor-not-allowed disabled:opacity-50 pointer-hover:bg-[#fff6f6] @min-[700px]:mx-0 @min-[700px]:ml-auto"
                >
                  Снять промокод
                </button>
              ) : null}
            </div>
            {confirming ? (
              <div
                role="alertdialog"
                aria-labelledby="promo-cf-title"
                onKeyDown={(event) => {
                  if (event.key === "Escape") closeConfirm();
                }}
                className={`flex flex-wrap items-center gap-x-4 gap-y-3 rounded-lg border border-[#f2c4c4] bg-[#fff6f6] px-4 py-3.5 ${REVEAL}`}
              >
                <p id="promo-cf-title" className="m-0 flex-[1_1_260px]">
                  <b>Снять промокод?</b> Покупатели перестанут видеть скидку в корзине. Оформленные
                  заказы не изменятся.
                </p>
                <div className="flex w-full flex-wrap gap-2 @min-[700px]:w-auto [&>button]:flex-1 @min-[700px]:[&>button]:flex-none">
                  <button ref={keepRef} type="button" className={BTN_GHOST} onClick={closeConfirm}>
                    Оставить
                  </button>
                  <button
                    type="button"
                    className={BTN_DANGER}
                    disabled={busy}
                    onClick={() => void remove()}
                  >
                    Снять промокод
                  </button>
                </div>
              </div>
            ) : null}
            {serverError ? (
              <div className="-mt-2.5">
                <FieldError>{serverError}</FieldError>
              </div>
            ) : null}
          </section>

          <section className={`${CARD} py-2 @min-[700px]:py-2`}>
            <fieldset className="m-0 grid min-w-0 grid-cols-1 items-center gap-x-5 gap-y-2 border-0 p-0 py-4 @min-[700px]:grid-cols-[120px_minmax(0,1fr)]">
              <legend className="float-left p-0 font-bold">Скидка</legend>
              <div>
                <div
                  className="inline-flex flex-wrap items-center gap-1.5"
                  role="radiogroup"
                  aria-label="Размер скидки"
                >
                  {PERCENT_PRESETS.map((value) => (
                    <label key={value} className="relative">
                      <input
                        type="radio"
                        name="promo-pct"
                        className={SEGMENT_INPUT}
                        checked={percentView.activePreset === value}
                        onChange={() => {
                          setTyped(null);
                          patch({ percent: value });
                          setErrors((prev) => ({
                            ...prev,
                            percent: undefined,
                          }));
                        }}
                      />
                      <span className={segmentClass(percentView.activePreset === value)}>
                        {value}%
                      </span>
                    </label>
                  ))}
                  <span className="ml-1 inline-flex items-center gap-2">
                    <label htmlFor="promo-own" className="text-sm text-neutral-text-secondary">
                      или своя
                    </label>
                    <input
                      id="promo-own"
                      className={`${FIELD} w-20 [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none`}
                      type="number"
                      inputMode="numeric"
                      min={1}
                      max={99}
                      value={percentView.fieldValue}
                      aria-invalid={percentOk === null ? true : undefined}
                      aria-describedby={percentOk === null ? "promo-pct-error" : undefined}
                      onFocus={() => setTyped(percentView.fieldValue)}
                      onBlur={() => setTyped(null)}
                      onChange={(event) => {
                        setTyped(event.target.value);
                        patch({ percent: event.target.value });
                      }}
                    />
                    <span aria-hidden="true">%</span>
                  </span>
                </div>
                {percentOk === null ? (
                  <FieldError id="promo-pct-error">{errors.percent ?? PERCENT_ERROR}</FieldError>
                ) : null}
              </div>
            </fieldset>

            <fieldset className="m-0 grid min-w-0 grid-cols-1 items-center gap-x-5 gap-y-2 border-0 border-t border-[#eef1f4] p-0 py-4 @min-[700px]:grid-cols-[120px_minmax(0,1fr)]">
              <legend className="float-left p-0 font-bold">Действует</legend>
              <div>
                <div className="flex flex-wrap items-center gap-x-4 gap-y-2.5">
                  <div
                    className="inline-flex flex-wrap gap-1.5"
                    role="radiogroup"
                    aria-label="Срок действия"
                  >
                    <label className="relative">
                      <input
                        type="radio"
                        name="promo-term"
                        className={SEGMENT_INPUT}
                        checked={!form.dated}
                        onChange={() => {
                          patch({ dated: false });
                          setErrors((prev) => ({ ...prev, endsOn: undefined }));
                        }}
                      />
                      <span className={segmentClass(!form.dated)}>Бессрочно</span>
                    </label>
                    <label className="relative">
                      <input
                        type="radio"
                        name="promo-term"
                        className={SEGMENT_INPUT}
                        checked={form.dated}
                        onChange={() =>
                          // День подставляется сразу: поле с пустой датой
                          // означало бы ещё одно действие до сохранения.
                          patch({
                            dated: true,
                            endsOn: form.endsOn || addDays(today, 30),
                          })
                        }
                      />
                      <span className={segmentClass(form.dated)}>До даты</span>
                    </label>
                  </div>
                  {form.dated ? (
                    // Не <label>: окно календаря лежит внутри, и нажатие мимо
                    // дня доставалось бы кнопке поля, то есть закрывало окно.
                    <span className={`inline-flex flex-wrap items-center gap-2.5 ${REVEAL}`}>
                      <DateField
                        id="promo-till"
                        ariaLabel="Последний день скидки"
                        min={today}
                        max={addDays(today, MAX_DAYS_AHEAD)}
                        today={today}
                        value={form.endsOn}
                        ariaInvalid={Boolean(errors.endsOn)}
                        ariaDescribedBy={errors.endsOn ? "promo-till-error" : undefined}
                        onChange={(endsOn) => {
                          patch({ endsOn });
                          setErrors((prev) => ({ ...prev, endsOn: undefined }));
                        }}
                      />
                      <span className="text-sm text-neutral-text-secondary">
                        последний день включительно
                      </span>
                    </span>
                  ) : (
                    <span className="text-sm text-neutral-text-secondary">
                      пока вы сами не снимете промокод
                    </span>
                  )}
                </div>
                {errors.endsOn ? (
                  <FieldError id="promo-till-error">{errors.endsOn}</FieldError>
                ) : null}
              </div>
            </fieldset>
          </section>

          <section className={CARD}>
            <fieldset className="m-0 min-w-0 border-0 p-0">
              <legend className="mb-3.5 p-0 font-display text-lg font-bold">На какие товары</legend>
              <div className="grid grid-cols-1 gap-3 @min-[700px]:grid-cols-3">
                {MODES.map((mode) => {
                  const on = form.mode === mode.id;
                  return (
                    <label
                      key={mode.id}
                      className={`flex min-h-11 cursor-pointer items-start gap-3 rounded-lg border px-4 py-3.5 has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-primary transition-[scale,background-color,border-color,box-shadow] duration-fast ease-settle active:scale-[0.97] ${
                        on
                          ? "border-primary-dark bg-[#f3f8ff] shadow-[inset_0_0_0_1px_var(--color-primary-dark)]"
                          : "border-neutral-border bg-white pointer-hover:border-[#b8c2cc]"
                      }`}
                    >
                      <input
                        type="radio"
                        name="promo-scope"
                        className="promo-radio mt-px"
                        checked={on}
                        onChange={() => {
                          patch({ mode: mode.id });
                          setErrors((prev) => ({
                            ...prev,
                            selection: undefined,
                          }));
                        }}
                      />
                      <span>
                        <span className="block font-bold">{mode.title}</span>
                        <span className="mt-0.5 block text-sm text-neutral-text-secondary">
                          {mode.desc}
                        </span>
                      </span>
                    </label>
                  );
                })}
              </div>
            </fieldset>

            {form.mode === "selected" ? (
              <div
                id="promo-selection"
                tabIndex={-1}
                className={`mt-5 grid grid-cols-1 items-start gap-4 outline-none @min-[760px]:grid-cols-[minmax(0,5fr)_minmax(0,7fr)] ${REVEAL}`}
              >
                <CategoryTree
                  options={options}
                  orphans={orphans}
                  forCompany={companyId === null}
                  selected={form.categoryIds}
                  onChange={(categoryIds) => {
                    patch({ categoryIds });
                    setErrors((prev) => ({ ...prev, selection: undefined }));
                  }}
                  excludeOnSale={form.excludeOnSale}
                  onExcludeOnSale={(excludeOnSale) => patch({ excludeOnSale })}
                />
                <ProductPicker
                  scope={productScope}
                  forCompany={companyId === null}
                  products={form.products}
                  categoryIds={form.categoryIds}
                  categories={flat}
                  excludeOnSale={form.excludeOnSale}
                  onChange={(products) => {
                    patch({ products });
                    setErrors((prev) => ({ ...prev, selection: undefined }));
                  }}
                />
              </div>
            ) : null}
            {form.mode === "selected" && errors.selection ? (
              <FieldError>{errors.selection}</FieldError>
            ) : null}
          </section>

          <SaveBar dirty={dirty} saving={saving} onSave={() => void submit()} onCancel={undo} />
        </>
      ) : null}
    </PageColumn>
  );
}
