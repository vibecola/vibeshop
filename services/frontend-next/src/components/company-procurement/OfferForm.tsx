"use client";

import Link from "next/link";
import { useEffect, useEffectEvent, useMemo, useRef, useState } from "react";

import { FieldError, focusField } from "@/components/cabinet/FieldError";
import { useAutoGrow } from "@/components/cabinet/useAutoGrow";
import { useUnsavedGuard } from "@/components/cabinet/useUnsavedGuard";
import { Icon } from "@/components/icons";
import { Checkbox } from "@/components/ui/Checkbox";
import { DateField } from "@/components/ui/DateField";
import { useToast } from "@/components/ui/Toast";
import { moneyExact as money, pluralWord } from "@/lib/format";
import type { UploadedFile, ValueKind } from "@/lib/procurement";
import {
  COMPANY_API,
  createContact,
  loadCompanyRequest,
  loadContacts,
  MAX_OFFER_ITEMS,
  saveOffer,
  type CompanyContact,
  type CompanyOffer,
  type CompanyRequest,
  type OfferBody,
} from "@/lib/procurement-company";
import { applyDiscount, deliveryHint, legacyTerms } from "@/lib/procurement-company-logic";

import { FileBoard } from "@/components/expert-procurement/FileBoard";
import { boardItems, reorderEntries, useUploads } from "@/components/expert-procurement/useUploads";

import { ContactField, phoneKey } from "./ContactField";
import { CustomItemSheet, MAX_ITEM_FILES, entryOf, type CustomLine } from "./CustomItemSheet";
import { ProductPickerSheet, Thumb, type OfferLine } from "./ProductPickerSheet";
import { CUSTOM_SPECS, customDescription, readCustomDescription, type CustomSpecs } from "./offer-custom-specs";
import styles from "./OfferForm.module.css";

const LABEL = "mb-1.5 block text-[13px] font-semibold text-proc-ink";
const CARD = "rounded-[18px] border border-proc-border bg-proc-card";
const CONTROL = "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-proc-accent";
const INPUT = `${CONTROL} min-h-11 w-full min-w-0 rounded-[10px] border border-proc-border bg-proc-card px-3 text-sm text-proc-ink aria-invalid:border-proc-error aria-invalid:ring-3 aria-invalid:ring-proc-error-ring`;
const BUTTON = `${CONTROL} inline-flex min-h-11 items-center justify-center gap-2 rounded-[10px] border px-3.5 text-sm font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-50`;
const BTN_LINE = `${BUTTON} border-proc-border bg-proc-card text-proc-ink hover:bg-proc-page active:bg-proc-neutral`;
const BTN_PRIMARY = `${BUTTON} border-transparent bg-proc-accent text-white hover:brightness-95 active:brightness-90`;
const BTN_DARK = `${BUTTON} border-white/30 text-white hover:bg-white/10 active:bg-white/20`;
const TERMS_MAX = 2000;
/** Длинный текст заявки сокращается в подзаголовке выбора товаров. */
const TARGET_MAX = 120;

/** Скидка товара как её видит форма: единица и введённый текст. */
type LineDiscount = {
  dKind: ValueKind;
  dText: string;
  converted?: { kind: ValueKind; value: number };
};

/** Строка предложения: товар каталога или свой товар со своей скидкой. */
type CatalogLine = OfferLine & LineDiscount;
type OwnLine = CustomLine & LineDiscount & { specs?: CustomSpecs; priceText?: string; uploadIssue?: string };
type Line = CatalogLine | OwnLine;

/** Сотрудник последнего ответа — удобство этого браузера, не данные: сбой хранилища ничего не ломает. */
const LAST_CONTACT_KEY = "procurement:last-contact";

function readLastContact(): string | null {
  try {
    return window.localStorage.getItem(LAST_CONTACT_KEY);
  } catch {
    return null;
  }
}

function writeLastContact(key: string): void {
  try {
    window.localStorage.setItem(LAST_CONTACT_KEY, key);
  } catch {
    // приватное окно или запрещённое хранилище: в следующий раз выберут вручную
  }
}

function isCustom(line: Line): line is OwnLine {
  return "kind" in line && line.kind === "custom";
}

function isCatalog(line: Line): line is CatalogLine {
  return !isCustom(line);
}

function lineKey(line: Line): string {
  return isCustom(line) ? line.key : `p${line.product_id}`;
}

let customKeys = 0;
const nextCustomKey = () => `c${++customKeys}`;

/** Максимальное значение скидки и вознаграждения в копейках на сервере. */
const MAX_AMOUNT_KOPECKS = 2_147_483_647;
const TOO_BIG = "Слишком большая сумма";

/** Сумма в рублях на экране, в копейках на сервере; процент как есть. */
function shown(kind: ValueKind, value: number): string {
  return String(kind === "amount" ? value / 100 : value);
}

function sent(kind: ValueKind, text: string): number | null {
  if (!/^\d+(?:[.,]\d{0,2})?$/.test(text)) return null;
  const value = Number(text.replace(",", "."));
  if (!Number.isFinite(value) || value < 0) return null;
  return kind === "amount" ? Math.round(value * 100) : value;
}

function itemsWord(count: number): string {
  return `${count} ${pluralWord(count, "товар", "товара", "товаров")}`;
}

function todayIso(): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Moscow" }).format(new Date());
}

function discountOf(line: Line): { kind: ValueKind; value: number } | null {
  if (line.converted) return line.converted;
  const value = sent(line.dKind, line.dText);
  return value ? { kind: line.dKind, value } : null;
}

function lineDiscountError(line: Line): string | null {
  if (!line.dText) return null;
  const parsed = sent(line.dKind, line.dText);
  if (parsed === null) return "Укажите корректную скидку";
  const { kind, value } = discountOf(line) ?? { kind: line.dKind, value: parsed };
  if (kind === "percent") {
    if (value > 100) return "Процент от 0 до 100";
    return Number.isInteger(value) ? null : "Укажите целый процент";
  }
  if (value > MAX_AMOUNT_KOPECKS) return TOO_BIG;
  if (line.price_kopecks !== null && value > line.price_kopecks) return "Скидка больше цены";
  return null;
}

function lineFinal(line: Line): number | null {
  const discount = lineDiscountError(line) ? null : discountOf(line);
  if (isCustom(line) && !line.price_kopecks) return null;
  return applyDiscount(line.price_kopecks, discount?.kind ?? null, discount?.value ?? null);
}

function convertDiscount(line: Line, kind: ValueKind): LineDiscount {
  if (kind === line.dKind) return line;
  const discount = discountOf(line);
  if (!discount || !line.price_kopecks || lineDiscountError(line)) {
    return { dKind: kind, dText: line.dText, converted: undefined };
  }
  if (discount.kind === kind) {
    return { dKind: kind, dText: shown(kind, discount.value), converted: undefined };
  }
  const final = applyDiscount(line.price_kopecks, discount.kind, discount.value);
  const amount = line.price_kopecks - (final ?? line.price_kopecks);
  const percent = Number(((amount / line.price_kopecks) * 100).toFixed(2));
  const representable = kind === "amount"
    ? amount <= MAX_AMOUNT_KOPECKS
    : Number.isInteger(percent) && applyDiscount(line.price_kopecks, "percent", percent) === final;
  return {
    dKind: kind,
    dText: shown(kind, kind === "amount" ? amount : percent),
    converted: representable ? undefined : discount,
  };
}

type Draft = {
  items: Line[];
  rewardOn: boolean;
  rewardKind: ValueKind;
  reward: string;
  deliveryDate: string;
  terms: string;
  managerName: string;
  managerPhone: string;
};

/** Какая шторка открыта; `key` — какой свой товар правится. */
type Sheet = { kind: "picker" } | { kind: "custom"; key: string | null };

function draftOf(offer: CompanyOffer | null): Draft {
  if (!offer) {
    return {
      items: [],
      rewardOn: false,
      rewardKind: "percent",
      reward: "",
      deliveryDate: "",
      terms: "",
      managerName: "",
      managerPhone: "",
    };
  }
  return {
    items: offer.items.map((item, index): Line => {
      const discount: LineDiscount = {
        dKind: item.discount_kind ?? "percent",
        dText:
          item.discount_kind && item.discount_value !== null
            ? shown(item.discount_kind, item.discount_value)
            : "",
      };
      return item.kind === "custom" || item.product_id === null
        ? {
            kind: "custom",
            key: `saved-${index}`,
            ...discount,
            name: item.name,
            ...readCustomDescription(item.description ?? ""),
            price_kopecks: item.price_kopecks ?? 0,
            price_from: item.price_from,
            files: item.files.map((file) => ({
              url: file.url,
              thumbnail_url: file.thumbnail_url,
              kind: file.kind,
              original_name: file.original_name,
            })),
          }
        : {
            product_id: item.product_id,
            ...discount,
            name: item.name,
            image_url: item.image_url,
            // Сохранение возьмёт цену каталога на этот момент, её и показываем.
            price_kopecks: item.catalog_price_kopecks ?? item.price_kopecks,
            meta: null,
            gone: !item.is_live,
          };
    }),
    rewardOn: offer.reward_kind !== null && offer.reward_value !== null,
    rewardKind: offer.reward_kind ?? "percent",
    reward: offer.reward_kind && offer.reward_value ? shown(offer.reward_kind, offer.reward_value) : "",
    deliveryDate: offer.delivery_date ?? "",
    terms: legacyTerms(offer),
    managerName: offer.manager_name,
    managerPhone: offer.manager_phone,
  };
}

/**
 * Конструктор коммерческого предложения: товары из каталога и свои товары,
 * у каждого своя скидка; затем условия, вознаграждение дизайнеру и контакт
 * менеджера. Сохранение отправляет всё предложение целиком.
 */
export function OfferForm({
  request,
  onSaved,
  onCancel,
  cancelHref,
  onWithdraw,
  withdrawing = false,
}: {
  request: CompanyRequest;
  onSaved: (request: CompanyRequest) => void;
  /** Закрыть форму без сохранения; без него кнопки «Отмена» нет. */
  onCancel?: () => void;
  cancelHref?: string;
  /** Отозвать уже отправленное предложение. */
  onWithdraw?: () => void;
  withdrawing?: boolean;
}) {
  const toast = useToast();
  const [initial, setInitial] = useState(() => draftOf(request.my_offer));
  const [draft, setDraft] = useState<Draft>(initial);
  const [contacts, setContacts] = useState<CompanyContact[]>([]);
  const [rememberChoice, setRememberChoice] = useState<boolean | null>(null);
  const [sheet, setSheet] = useState<Sheet | null>(null);
  // Шторка закрывается с движением: её содержимое живёт по последней цели, пока она уезжает.
  const [lastSheet, setLastSheet] = useState<Sheet | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tried, setTried] = useState(false);
  const [focusId, setFocusId] = useState<string | null>(null);
  const submitting = useRef(false);
  const termsRef = useAutoGrow(draft.terms, 240);

  useEffect(() => {
    loadContacts().then(
      (list) => {
        setContacts(list);
        // Новый ответ: подставить сотрудника из прошлого ответа (или единственного).
        if (request.my_offer !== null) return;
        const last = readLastContact();
        const pick =
          list.find((c) => last !== null && phoneKey(c.phone) === last) ??
          (list.length === 1 ? list[0] : null);
        if (!pick) return;
        const fill = (d: Draft): Draft =>
          d.managerName || d.managerPhone
            ? d
            : { ...d, managerName: pick.name, managerPhone: pick.phone };
        setDraft(fill);
        setInitial(fill);
      },
      () => setContacts([]),
    );
  }, [request.my_offer]);

  const editing = request.my_offer !== null;
  const dirty = useMemo(() => JSON.stringify(draft) !== JSON.stringify(initial), [draft, initial]);
  const guard = useUnsavedGuard(dirty && !saving);

  const patch = (next: Partial<Draft>) => {
    setDraft((prev) => ({ ...prev, ...next }));
  };
  const patchLine = (key: string, next: Partial<LineDiscount>) =>
    patch({
      items: draft.items.map((item) => (lineKey(item) === key ? { ...item, ...next } : item)),
    });
  const patchOwn = (key: string, next: Partial<OwnLine>) => {
    setDraft((prev) => ({
      ...prev,
      items: prev.items.map((item) => (isCustom(item) && item.key === key ? { ...item, ...next } : item)),
    }));
  };
  const openSheet = (next: Sheet) => {
    setLastSheet(next);
    setSheet(next);
  };

  const rewardValue = request.reward_allowed && draft.rewardOn ? sent(draft.rewardKind, draft.reward) : null;
  const rewardError = request.reward_allowed && draft.rewardOn
    ? !rewardValue
      ? "Укажите размер вознаграждения"
      : draft.rewardKind === "percent" && (!Number.isInteger(rewardValue) || rewardValue > 99)
        ? "Процент от 1 до 99"
        : draft.rewardKind === "amount" && rewardValue > MAX_AMOUNT_KOPECKS
          ? TOO_BIG
          : null
    : null;

  const known = contacts.some(
    (contact) => phoneKey(contact.phone) === phoneKey(draft.managerPhone.trim()),
  );
  const phoneTyped = draft.managerPhone.trim() !== "";
  const remember = rememberChoice ?? !known;
  const hint = deliveryHint(draft.deliveryDate || null, request.deadline);

  const room = draft.items.length < MAX_OFFER_ITEMS;
  const { total, discounts } = draft.items.reduce((totals, item) => {
    const final = lineFinal(item) ?? 0;
    return { total: totals.total + final, discounts: totals.discounts + (item.price_kopecks ?? 0) - final };
  }, { total: 0, discounts: 0 });
  const fromTotal = draft.items.some((item) => isCustom(item) && item.price_from);

  const issues = new Map<string, string>();
  if (!draft.items.length) issues.set("offer-add-catalog", "Добавьте хотя бы один товар");
  const names = new Set<string>();
  for (const item of draft.items) {
    const key = lineKey(item);
    if (isCustom(item)) {
      const name = item.name.trim().toLowerCase();
      if (!name) issues.set(`name-${key}`, "Введите название товара");
      else if (names.has(name)) issues.set(`name-${key}`, "Товар с таким названием уже добавлен");
      names.add(name);
      if (item.price_kopecks <= 0) issues.set(`price-${key}`, "Укажите цену больше нуля");
    } else if (item.gone) {
      issues.set(`remove-${key}`, "Снят с продажи. Уберите товар из предложения.");
    }
    const discountError = lineDiscountError(item);
    if (discountError) issues.set(`discount-${key}`, discountError);
    if (isCustom(item)) {
      if (customDescription(item.description, item.specs).length > 3000) {
        issues.set(`description-${key}`, "Описание и характеристики могут содержать до 3000 символов");
      }
      for (const spec of CUSTOM_SPECS) {
        const value = item.specs?.[spec.key];
        if (value && (!spec.pattern.test(value) || Number(value.replace(",", ".")) <= 0)) {
          issues.set(`${spec.key}-${key}`, spec.error);
        }
      }
      if (item.uploadIssue) issues.set(`files-${key}`, item.uploadIssue);
    }
  }
  if (rewardError) issues.set("offer-reward-value", rewardError);
  if (draft.deliveryDate && draft.deliveryDate < todayIso()) issues.set("offer-date", "Выберите дату не раньше сегодняшней");
  if (!draft.managerName.trim()) issues.set("offer-manager-name", "Укажите имя менеджера");
  if (!phoneTyped) issues.set("offer-manager-phone", "Укажите телефон менеджера");
  if (draft.terms.trim().length > TERMS_MAX) issues.set("offer-terms-text", `Не больше ${TERMS_MAX} символов`);

  const visibleIssues = tried ? issues.size : 0;
  const fieldError = (id: string) => tried ? issues.get(id) : undefined;

  useEffect(() => {
    if (!focusId) return;
    focusField(focusId);
    setFocusId(null);
  }, [focusId]);

  function addCustom() {
    if (!editing) {
      openSheet({ kind: "custom", key: null });
      return;
    }
    if (!room) return;
    const key = nextCustomKey();
    patch({ items: [...draft.items, {
      kind: "custom", key, name: "", description: "", price_kopecks: 0, price_from: false,
      files: [], dKind: "percent", dText: "",
    }] });
    setSheet(null);
    setFocusId(`name-${key}`);
  }

  async function submit() {
    if (submitting.current) return;
    setTried(true);
    const first = issues.keys().next().value;
    if (first) {
      setFocusId(first);
      return;
    }
    const body: OfferBody = {
      items: draft.items.map((item) => {
        const discount = discountOf(item);
        const shared = {
          discount_kind: discount?.kind ?? null,
          discount_value: discount?.value ?? null,
        };
        return isCustom(item)
          ? {
              name: item.name,
              description: customDescription(item.description, item.specs) || null,
              price_kopecks: item.price_kopecks,
              price_from: item.price_from,
              files: item.files,
              ...shared,
            }
          : { product_id: item.product_id, ...shared };
      }),
      terms: draft.terms.trim() || null,
      delivery_date: draft.deliveryDate || null,
      manager_name: draft.managerName.trim(),
      manager_phone: draft.managerPhone.trim(),
      reward_kind: request.reward_allowed && draft.rewardOn ? draft.rewardKind : null,
      reward_value: request.reward_allowed && draft.rewardOn ? rewardValue : null,
    };
    submitting.current = true;
    setSaving(true);
    setError(null);
    let offer: CompanyOffer;
    try {
      offer = await saveOffer(request.id, body);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Не удалось сохранить предложение");
      submitting.current = false;
      setSaving(false);
      return;
    }
    writeLastContact(phoneKey(body.manager_phone));
    if (remember && !known) {
      // Предложение уже ушло: контакт не сохранился — не повод говорить об ошибке отправки.
      await createContact({ name: body.manager_name, phone: body.manager_phone }).catch(() => null);
    }
    toast(editing ? `Предложение обновлено. ${request.specialist.full_name} получит уведомление.` : "Предложение отправлено", "success");
    try {
      onSaved(await loadCompanyRequest(request.id));
    } catch {
      onSaved({
        ...request,
        my_offer: offer,
        my_offer_status: offer.status,
      });
    }
  }

  async function cancel() {
    if (await guard.confirmLeave()) onCancel?.();
  }

  function remove(key: string) {
    const index = draft.items.findIndex((item) => lineKey(item) === key);
    const removed = draft.items[index];
    if (!removed) return;
    const restored = isCustom(removed) ? { ...removed, uploadIssue: undefined } : removed;
    patch({ items: draft.items.filter((item) => lineKey(item) !== key) });
    toast("Товар удалён", {
      type: "info",
      duration: 6000,
      action: {
        label: "Вернуть",
        onClick: () => setDraft((prev) => {
          if (submitting.current) return prev;
          if (prev.items.length >= MAX_OFFER_ITEMS || prev.items.some((item) => lineKey(item) === key)) return prev;
          const items = prev.items.slice();
          items.splice(index, 0, restored);
          return { ...prev, items };
        }),
      },
    });
  }

  const catalogLines = draft.items.filter(isCatalog);
  const customCount = draft.items.length - catalogLines.length;
  const customEdited =
    lastSheet?.kind === "custom" && lastSheet.key !== null
      ? (draft.items.find((item): item is OwnLine => isCustom(item) && item.key === lastSheet.key) ??
        null)
      : null;

  return (
    <div className="flex min-w-0 flex-col gap-4 md:gap-5">
      <fieldset disabled={saving} className="flex min-w-0 flex-col gap-4 border-0 p-0 md:gap-5">
        <section aria-labelledby="offer-items" className={`${CARD} ${styles.products}`}>
          <div className="flex flex-wrap items-center gap-3 border-b border-proc-divider px-4 py-4 md:px-6">
            <div className="min-w-0 flex-1">
              <h2 id="offer-items" className="text-lg font-bold text-proc-ink">
                Предлагаемые товары
              </h2>
            </div>
            {room ? (
              <div className="flex w-full gap-2 sm:w-auto">
                <button
                  type="button"
                  id="offer-add-catalog"
                  aria-describedby={fieldError("offer-add-catalog") ? "offer-add-catalog-error" : undefined}
                  disabled={saving}
                  onClick={() => openSheet({ kind: "picker" })}
                  className={`${BTN_PRIMARY} max-sm:flex-1`}
                >
                  <Icon name="add" className="text-lg" />
                  Из каталога
                </button>
                <button
                  type="button"
                  onClick={addCustom}
                  disabled={saving}
                  className={`${BTN_LINE} max-sm:flex-1`}
                >
                  <Icon name="add" className="text-lg" />
                  Свой товар
                </button>
              </div>
            ) : null}
          </div>

          {draft.items.length === 0 ? (
            <div className="flex flex-col items-center gap-2 px-4 py-10 text-center md:px-5">
              <span className="flex size-12 items-center justify-center rounded-full bg-primary/10 text-primary">
                <Icon name="inventory_2" className="text-2xl" />
              </span>
              <p className="text-sm font-bold text-neutral-text">Товары пока не добавлены</p>
              {fieldError("offer-add-catalog") ? <FieldError id="offer-add-catalog-error">{fieldError("offer-add-catalog")}</FieldError> : null}
            </div>
          ) : (
            <>
              <div className={`${styles.columns} ${styles.headings} border-b border-proc-divider text-xs font-semibold text-proc-muted`} aria-hidden="true">
                <span className={styles.productHeading}>Товар</span>
                <span className="text-right">Цена</span>
                <span>Скидка</span>
                <span className="text-right">Итого</span>
              </div>
              <ul className="m-0 flex list-none flex-col divide-y divide-proc-divider p-0">
                {draft.items.map((item) => {
                  const key = lineKey(item);
                  return (
                    <ItemCard
                      key={key}
                      item={item}
                      final={lineFinal(item)}
                      fieldError={fieldError}
                      disabled={saving}
                      onDiscount={(next) => patchLine(key, next)}
                      onEdit={
                        !editing && isCustom(item) ? () => openSheet({ kind: "custom", key: item.key }) : undefined
                      }
                      onOwn={(next) => patchOwn(key, next)}
                      onRemove={() => remove(key)}
                    />
                  );
                })}
              </ul>
            </>
          )}
        </section>

        <section aria-labelledby="offer-terms" className={`${CARD} flex flex-col gap-4 p-4 md:px-6 md:py-5`}>
          <h2 id="offer-terms" className="text-lg font-bold text-proc-ink">
            Условия предложения
          </h2>

          {request.reward_allowed ? (
            <ValueOption
              id="offer-reward"
              title="Вознаграждение дизайнеру"
              hint="Необязательно. Выплачивается из суммы покупки. Покупатель его не видит."
              fieldLabel="Размер вознаграждения"
              on={draft.rewardOn}
              kind={draft.rewardKind}
              value={draft.reward}
              error={fieldError("offer-reward-value") ?? null}
              onToggle={(rewardOn) => patch({ rewardOn })}
              onKind={(rewardKind) => patch({ rewardKind })}
              onValue={(reward) => patch({ reward })}
            />
          ) : null}

          <div className="grid items-start gap-4 [grid-template-columns:repeat(auto-fit,minmax(min(150px,100%),1fr))]">
            <div>
              <label htmlFor="offer-date" className={LABEL}>
                Дата доставки
              </label>
              <DateField
                id="offer-date"
                tone="compact"
                ariaLabel="Дата доставки"
                ariaInvalid={Boolean(fieldError("offer-date"))}
                ariaDescribedBy={fieldError("offer-date") ? "offer-date-error" : undefined}
                className={`${INPUT} overflow-hidden`}
                clearable
                min={todayIso()}
                value={draft.deliveryDate}
                onChange={(deliveryDate) => patch({ deliveryDate })}
              />
              {fieldError("offer-date") ? <FieldError id="offer-date-error">{fieldError("offer-date")}</FieldError> : hint ? (
                <p
                  className={`mt-1.5 flex items-center gap-1 text-[13px] ${
                    hint.tone === "ok" ? "text-green-700" : "text-amber-700"
                  }`}
                >
                  <Icon
                    name={hint.tone === "ok" ? "check_circle" : "schedule"}
                    className="shrink-0 text-base"
                  />
                  {hint.text}
                </p>
              ) : null}
            </div>
            <ContactField
              idPrefix="offer-manager"
              nameLabel="Контакт менеджера"
              fieldsClassName="contents"
              inputClassName={INPUT}
              name={draft.managerName}
              phone={draft.managerPhone}
              onName={(managerName) => patch({ managerName })}
              onPhone={(managerPhone) => patch({ managerPhone })}
              contacts={contacts}
              onContacts={setContacts}
              remember={remember}
              onRemember={setRememberChoice}
              showRemember={phoneTyped && !known}
              nameError={fieldError("offer-manager-name")}
              phoneError={fieldError("offer-manager-phone")}
            />
          </div>
          <div>
            <label htmlFor="offer-terms-text" className={LABEL}>Условия</label>
            <textarea
              ref={termsRef}
              id="offer-terms-text"
              rows={3}
              maxLength={TERMS_MAX}
              value={draft.terms}
              aria-invalid={Boolean(fieldError("offer-terms-text"))}
              aria-describedby={fieldError("offer-terms-text") ? "offer-terms-text-error" : "offer-terms-count"}
              onChange={(event) => patch({ terms: event.target.value })}
              className={`${INPUT} resize-y py-2.5 leading-normal`}
            />
            {fieldError("offer-terms-text") ? <FieldError id="offer-terms-text-error">{fieldError("offer-terms-text")}</FieldError> : null}
            <p id="offer-terms-count" className="mt-1 text-right text-xs text-proc-muted">
              {draft.terms.length} из {TERMS_MAX}
            </p>
          </div>
        </section>
      </fieldset>

      {/* `bottom-0`, как у `SaveBar`: `<main>` кабинета уже укорочен на нижнюю панель, и
          своя поправка на неё подвешивала полосу в воздухе над панелью. */}
      <div className="sticky bottom-0 z-30 -mx-4 flex min-w-0 flex-col gap-2 rounded-t-2xl bg-proc-ink px-4 py-3 text-white shadow-xl md:bottom-4 md:mx-0 md:rounded-2xl md:px-5">
        {error ? (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-[10px] bg-proc-amber px-3 py-2 text-sm text-proc-amber-ink">
            <p role="alert" className="min-w-0 [overflow-wrap:anywhere]">
              <strong>Не удалось сохранить предложение.</strong> {error === "Не удалось сохранить предложение" ? "Попробуйте ещё раз." : error}
            </p>
            <button type="button" className={BTN_LINE} onClick={() => void submit()} disabled={saving || visibleIssues > 0}>
              Повторить
            </button>
            </div>
          ) : null}
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <div className="min-w-0 flex-1 basis-32">
              <p className="text-xs text-white/75">{itemsWord(draft.items.length)} · скидки {money(-discounts)}</p>
                <p className="text-[22px] font-bold leading-tight tracking-tight tabular-nums [overflow-wrap:anywhere]">
                {fromTotal ? "от " : ""}{money(total)}
              </p>
            </div>
            <p className="order-3 min-w-0 flex-1 basis-full text-[13px] text-white/75 [overflow-wrap:anywhere] lg:order-0 lg:basis-32" role="status">
              {visibleIssues > 0 ? (
                <span className="flex items-start gap-1.5 text-proc-amber">
                  <Icon name="error" className="shrink-0 text-base" />
                  {visibleIssues} {pluralWord(visibleIssues, "поле требует исправления", "поля требуют исправления", "полей требуют исправления")}
                </span>
              ) : editing ? `${request.specialist.full_name} получит уведомление о сохранении.` : null}
            </p>
            <div className="flex shrink-0 flex-wrap gap-2 max-sm:max-w-full">
              {onWithdraw ? (
                <button
                  type="button"
                  disabled={saving || withdrawing}
                  onClick={onWithdraw}
                  className={`${BTN_DARK} text-proc-amber`}
                >
                  Отозвать
                </button>
              ) : null}
              {cancelHref && !saving ? (
                <Link href={cancelHref} className={BTN_DARK}>Отмена</Link>
              ) : onCancel || cancelHref ? (
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => void cancel()}
                  className={BTN_DARK}
                >
                  Отмена
                </button>
              ) : null}
              <button
                type="button"
                disabled={saving || visibleIssues > 0}
                onClick={() => void submit()}
                className={BTN_PRIMARY}
              >
                {saving ? (
                  <Icon name="progress_activity" className="animate-spin text-lg" />
                ) : null}
                {editing ? "Сохранить изменения" : "Отправить предложение"}
              </button>
            </div>
          </div>
      </div>

      <ProductPickerSheet
        open={sheet?.kind === "picker"}
        onClose={() => setSheet(null)}
        target={
          request.text.length > TARGET_MAX ? `${request.text.slice(0, TARGET_MAX)}…` : request.text
        }
        selected={catalogLines}
        limit={MAX_OFFER_ITEMS - customCount}
        onDone={(lines) => {
          // Уже добавленные товары сохраняют скидку, новые встают в конец.
          const kept = new Map(catalogLines.map((line) => [line.product_id, line]));
          const picked = new Set(lines.map((line) => line.product_id));
          patch({
            items: [
              ...draft.items.filter((item) => isCustom(item) || picked.has(item.product_id)),
              ...lines
                .filter((line) => !kept.has(line.product_id))
                .map(
                  (line): Line => ({
                    ...line,
                    dKind: "percent",
                    dText: "",
                  }),
                ),
            ],
          });
          setSheet(null);
        }}
        onCustom={addCustom}
      />

      <CustomItemSheet
        open={sheet?.kind === "custom"}
        line={customEdited}
        onClose={() => setSheet(null)}
        onDone={(fields) => {
          const items: Line[] = customEdited
            ? draft.items.map((item) =>
                isCustom(item) && item.key === customEdited.key ? { ...item, ...fields } : item,
              )
            : [
                ...draft.items,
                {
                  kind: "custom",
                  key: nextCustomKey(),
                  dKind: "percent",
                  dText: "",
                  ...fields,
                },
              ];
          patch({ items });
          setSheet(null);
        }}
      />
    </div>
  );
}

function ItemCard({
  item,
  final,
  fieldError,
  disabled,
  onDiscount,
  onEdit,
  onOwn,
  onRemove,
}: {
  item: Line;
  final: number | null;
  fieldError: (id: string) => string | undefined;
  disabled: boolean;
  onDiscount: (next: Partial<LineDiscount>) => void;
  onEdit?: () => void;
  onOwn: (next: Partial<OwnLine>) => void;
  onRemove: () => void;
}) {
  const own = isCustom(item);
  const inline = own && !onEdit;
  const gone = !own && Boolean(item.gone);
  const cover = own ? item.files.find((file) => file.kind === "image") : undefined;
  const from = own && item.price_from ? "от " : "";
  const key = lineKey(item);
  const discountId = `discount-${key}`;
  const nameId = `name-${key}`;
  const priceId = `price-${key}`;
  const removeId = `remove-${key}`;
  const errors = (id: string) => ({
    "aria-invalid": Boolean(fieldError(id)),
    "aria-describedby": fieldError(id) ? `${id}-error` : undefined,
  });
  const message = (id: string) => fieldError(id) && <FieldError id={`${id}-error`}>{fieldError(id)}</FieldError>;
  const removeLabel = item.name ? `Убрать из предложения: ${item.name}` : "Убрать товар из предложения";

  return (
    <li className={own ? "bg-proc-amber/20" : undefined}>
      <div className={styles.columns}>
        <div className={styles.thumb}>
          <Thumb url={own ? (cover?.thumbnail_url ?? cover?.url ?? null) : item.image_url} dim={gone} size="compact" />
        </div>
        <div className={styles.title}>
          <span className={`mb-1 inline-flex rounded-md px-1.5 py-0.5 text-[11px] font-bold uppercase tracking-wide ${own ? "bg-proc-amber text-proc-amber-ink" : "bg-proc-neutral text-proc-muted"}`}>
            {own ? "Свой товар" : "Каталог"}
          </span>
          {inline ? (
            <>
              <input
                id={nameId}
                aria-label="Название товара"
                autoComplete="off"
                maxLength={200}
                placeholder="Название товара"
                value={item.name}
                {...errors(nameId)}
                onChange={(event) => onOwn({ name: event.target.value })}
                className={`${INPUT} font-semibold`}
              />
              {message(nameId)}
            </>
          ) : onEdit ? (
            <button id={nameId} type="button" onClick={onEdit} aria-label={`Изменить: ${item.name}`} disabled={disabled} {...errors(nameId)}
              className={`${CONTROL} block min-h-11 max-w-full text-left text-sm font-semibold [overflow-wrap:anywhere] hover:underline`}>
              {item.name}
            </button>
          ) : (
            <p className="text-sm font-semibold leading-snug text-proc-ink [overflow-wrap:anywhere]">{item.name}</p>
          )}
          {!inline && message(nameId)}
          {gone && <p className="mt-1 text-xs font-medium text-proc-amber-ink">Снят с продажи</p>}
          {message(removeId)}
        </div>
        <div className={`${styles.price} ${styles.metric}`}>
          {inline ? (
            <label htmlFor={priceId} className={styles.mobileLabel}>Цена</label>
          ) : (
            <span className={styles.mobileLabel}>Цена</span>
          )}
          <div className="min-w-0 text-right">
            {inline ? (
              <>
                <input
                  id={priceId}
                  aria-label="Цена, ₽"
                  inputMode="decimal"
                  autoComplete="off"
                  placeholder="0 ₽"
                  maxLength={12}
                  value={item.priceText ?? (item.price_kopecks ? shown("amount", item.price_kopecks) : "")}
                  {...errors(priceId)}
                  onChange={(event) => onOwn({ priceText: event.target.value, price_kopecks: sent("amount", event.target.value) ?? 0 })}
                  className={`${INPUT} max-w-24 px-2 text-right tabular-nums`}
                />
                {message(priceId)}
              </>
            ) : (
              <span className="text-sm tabular-nums text-proc-secondary [overflow-wrap:anywhere]">
                {item.price_kopecks === null ? "По запросу" : `${from}${money(item.price_kopecks)}`}
              </span>
            )}
          </div>
        </div>
        <div className={`${styles.discount} ${styles.metric}`}>
          <label htmlFor={discountId} className={styles.mobileLabel}>Скидка</label>
          <div className="min-w-0">
            <div className="flex items-center justify-end gap-1">
              <input
                id={discountId}
                aria-label={item.name ? `Скидка: ${item.name}` : "Скидка"}
                inputMode="decimal"
                autoComplete="off"
                placeholder="0"
                maxLength={11}
                value={item.dText}
                {...errors(discountId)}
                onChange={(event) => onDiscount({ dText: event.target.value, converted: undefined })}
                className={`${INPUT} max-w-[68px] px-2 text-right tabular-nums`}
              />
              <KindSwitch
                label={item.name ? `Единица скидки: ${item.name}` : "Единица скидки"}
                kind={item.dKind}
                onKind={(kind) => onDiscount(convertDiscount(item, kind))}
              />
            </div>
            {message(discountId)}
          </div>
        </div>
        <div className={`${styles.total} ${styles.metric}`}>
          <span className={styles.mobileLabel}>Итого</span>
          <span className="text-right text-sm font-bold tabular-nums text-proc-ink [overflow-wrap:anywhere]">
            {final !== null ? `${from}${money(final)}` : (own ? "—" : "По запросу")}
          </span>
        </div>
        <button
          id={removeId}
          type="button"
          disabled={disabled}
          onClick={onRemove}
          aria-label={removeLabel}
          aria-describedby={fieldError(removeId) ? `${removeId}-error` : undefined}
          className={`${CONTROL} ${styles.remove} flex size-11 shrink-0 items-center justify-center rounded-lg text-proc-muted transition-colors hover:bg-proc-neutral hover:text-proc-error active:bg-proc-error-ring`}
        >
          <Icon name="delete" className="text-lg" />
        </button>
      </div>
      {inline ? (
        <div className={styles.details}>
          <div className="col-span-full">
            <label htmlFor={`description-${key}`} className={LABEL}>Описание</label>
            <textarea
              id={`description-${key}`}
              rows={2}
              maxLength={3000}
              value={item.description}
              {...errors(`description-${key}`)}
              onChange={(event) => onOwn({ description: event.target.value })}
              className={`${INPUT} resize-y py-2.5 leading-normal`}
            />
            {message(`description-${key}`)}
          </div>
          {CUSTOM_SPECS.map((spec) => {
            const id = `${spec.key}-${key}`;
            return (
              <div key={id}>
                <label htmlFor={id} className={LABEL}>{spec.label}</label>
                <input
                  id={id}
                  inputMode={spec.key === "leadTime" ? "numeric" : "decimal"}
                  maxLength={9}
                  value={item.specs?.[spec.key] ?? ""}
                  {...errors(id)}
                  onChange={(event) => onOwn({ specs: { ...item.specs, [spec.key]: event.target.value } })}
                  className={INPUT}
                />
                {message(id)}
              </div>
            );
          })}
          <label className="col-span-full flex min-h-11 cursor-pointer items-center gap-2 text-[13px] text-proc-secondary">
            <Checkbox checked={item.price_from} onChange={(event) => onOwn({ price_from: event.target.checked })} />
            Цена «от»
          </label>
          <ItemAttachments item={item} disabled={disabled} onOwn={onOwn} error={fieldError(`files-${key}`)} />
        </div>
      ) : null}
    </li>
  );
}

function ItemAttachments({
  item,
  disabled,
  onOwn,
  error,
}: {
  item: OwnLine;
  disabled: boolean;
  onOwn: (next: Partial<OwnLine>) => void;
  error?: string;
}) {
  const uploads = useUploads({ limit: MAX_ITEM_FILES, where: "у товара", base: COMPANY_API });
  const [seeded, setSeeded] = useState(false);
  if (!seeded) {
    setSeeded(true);
    uploads.setEntries(item.files.map(entryOf));
  }
  const update = useEffectEvent((files: UploadedFile[], uploadIssue?: string) => {
    onOwn({ files, uploadIssue });
  });
  useEffect(() => {
    if (!seeded) return;
    const files = uploads.entries.flatMap((entry) => entry.uploaded ? [entry.uploaded] : []);
    const issue = uploads.busy
      ? "Дождитесь загрузки файлов"
      : uploads.failed
        ? "Повторите загрузку или уберите файлы с ошибками"
        : undefined;
    update(files, issue);
  }, [seeded, uploads.entries, uploads.busy, uploads.failed]);

  const id = `files-${item.key}`;
  function add(files: FileList | null) {
    if (!files) return;
    const accepted: File[] = [];
    let refusal: string | null = null;
    for (const file of Array.from(files)) {
      if (!/\.(jpe?g|png|webp|pdf)$/i.test(file.name)) {
        refusal = `${file.name}: выберите JPG, PNG, WebP или PDF`;
      } else if (file.size > 10 * 1024 * 1024) {
        refusal = `${file.name}: размер файла должен быть до 10 МБ`;
      } else {
        accepted.push(file);
      }
    }
    uploads.add(accepted);
    if (refusal) uploads.setError(refusal);
  }
  return (
    <div id={id} tabIndex={-1} aria-describedby={error ? `${id}-error` : undefined} className={`${styles.attachments} col-span-full`}>
      <FileBoard
        items={boardItems(uploads.entries)}
        sortableKeys={uploads.entries.map((entry) => entry.key)}
        onReorder={(keys) => uploads.setEntries((prev) => reorderEntries(prev, keys))}
        onAdd={add}
        onRemove={uploads.remove}
        onRetry={uploads.retry}
        full={uploads.full}
        disabled={disabled}
        error={uploads.error}
        emptyTitle="Добавить фото или чертежи"
      />
      {error && <FieldError id={`${id}-error`}>{error}</FieldError>}
    </div>
  );
}

function KindSwitch({
  label,
  kind,
  disabled = false,
  onKind,
}: {
  label: string;
  kind: ValueKind;
  disabled?: boolean;
  onKind: (kind: ValueKind) => void;
}) {
  const seg = (value: ValueKind, text: string) => (
    <button
      type="button"
      aria-pressed={kind === value}
      disabled={disabled}
      onClick={() => onKind(value)}
      className={`${CONTROL} relative z-10 h-11 min-w-8 rounded-lg px-2 text-sm font-bold transition-colors hover:text-proc-accent active:bg-proc-tint disabled:opacity-60 ${
        kind === value ? "text-proc-ink" : "text-proc-muted"
      }`}
    >
      {text}
    </button>
  );
  return (
    <div
      role="group"
      aria-label={label}
      className="relative grid shrink-0 grid-cols-2 rounded-[10px] bg-proc-neutral"
    >
      {/* Белая подложка переезжает под выбранную единицу, а не вспыхивает на месте. */}
      <span
        aria-hidden
        className={`absolute inset-y-[3px] left-0.5 w-[calc(50%-2px)] rounded-lg bg-proc-card shadow-sm transition-transform duration-base ease-settle ${
          kind === "amount" ? "translate-x-full" : ""
        }`}
      />
      {seg("percent", "%")}
      {seg("amount", "₽")}
    </div>
  );
}

function ValueOption({
  id,
  title,
  hint,
  fieldLabel,
  on,
  kind,
  value,
  error,
  onToggle,
  onKind,
  onValue,
}: {
  id: string;
  title: string;
  hint?: string;
  fieldLabel: string;
  on: boolean;
  kind: ValueKind;
  value: string;
  error: string | null;
  onToggle: (on: boolean) => void;
  onKind: (kind: ValueKind) => void;
  onValue: (value: string) => void;
}) {
  return (
    <div className="rounded-xl bg-proc-page p-3.5">
      <div className="flex flex-wrap items-start gap-3 md:items-center md:gap-4">
        <div className="flex min-w-0 flex-1 items-start gap-3">
          <Checkbox
            id={id}
            checked={on}
            onChange={(event) => onToggle(event.target.checked)}
            className="mt-0.5"
          />
          <div className="min-w-0">
            <label htmlFor={id} className="cursor-pointer text-sm font-semibold text-proc-ink">
              {title}
            </label>
            {hint ? <p className="mt-0.5 text-[13px] text-proc-muted">{hint}</p> : null}
          </div>
        </div>
        <div className={`flex items-center gap-2 ${on ? "" : "opacity-50"}`}>
          <label htmlFor={`${id}-value`} className="sr-only">
            {fieldLabel}
          </label>
          <input
            id={`${id}-value`}
            inputMode={kind === "percent" ? "numeric" : "decimal"}
            autoComplete="off"
            disabled={!on}
            placeholder="0"
            maxLength={kind === "percent" ? 2 : 11}
            value={value}
            aria-invalid={Boolean(error)}
            aria-describedby={error ? `${id}-value-error` : undefined}
            onChange={(event) => onValue(event.target.value)}
            className={`${INPUT} max-w-24 text-right font-semibold tabular-nums disabled:bg-proc-neutral`}
          />
          <KindSwitch label={`${fieldLabel} в`} kind={kind} disabled={!on} onKind={onKind} />
        </div>
      </div>
      {error ? (
        <div className="md:pl-8">
          <FieldError id={`${id}-value-error`}>{error}</FieldError>
        </div>
      ) : null}
    </div>
  );
}
