"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import { CityPicker } from "@/components/cabinet/CityPicker";
import { PublishButtons } from "@/components/cabinet/PublishButtons";
import { Toggle } from "@/components/cabinet/sections";
import { useMainScrolled } from "@/components/cabinet/useMainScrolled";
import { usePhone } from "@/components/cabinet/usePhone";
import { useUnsavedGuard } from "@/components/cabinet/useUnsavedGuard";
import { Icon } from "@/components/icons/Icon";
import { PhotoUploader, type EditorPhoto } from "@/components/product/PhotoUploader";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { FormSelect } from "@/components/ui/FormSelect";
import { useToast } from "@/components/ui/Toast";
import { errorFrom } from "@/lib/auth-client";
import { loadCities, type City } from "@/lib/cities";
import type { UploadedProductImage } from "@/lib/product";
import type { CompanyScope } from "@/lib/company-profile";
import {
  FALLBACK_META,
  createService,
  deleteService,
  emptyForm,
  formFromService,
  formPriceLabel,
  formSignature,
  isPriced,
  payloadFromForm,
  servicesPage,
  updateService,
  uploadServiceImage,
  validateForm,
  type CompanyService,
  type ServiceForm,
  type ServiceImage,
  type ServiceKind,
  type ServicePriceType,
  type ServiceUnit,
  type ServicesMeta,
} from "@/lib/company-services";
import { kept } from "@/lib/pending-delete";

/**
 * Страница одной услуги — по образцу страницы товара: липкая полоса с «Все
 * услуги» и «Сохранить», слева секции формы, справа фото.
 *
 * Секции идут в том порядке, в каком покупатель читает экран услуги в
 * приложении: что это и сколько стоит → коротко о главном (сроки, где,
 * гарантия) → что входит → как проходит → свободный текст. Пустое на экране
 * покупателя не показывается, поэтому обязательного здесь три поля: тип,
 * название и цена.
 *
 * **Фото — блок товара как есть** (`PhotoUploader`): те же плитки, обложка,
 * перестановка удержанием и серая плитка вместо удаления. Новый файл уезжает
 * на сервер сразу при выборе (на плитке «Загрузка…», при ошибке
 * «Повторить»), а его адреса уходят вместе с услугой при сохранении. У новой
 * услуги ещё нет id, и загрузка к ней не привязана: ручка отдаёт адрес,
 * услуга его сохраняет.
 *
 * В плитке фото с сервера стоит превью, а сохранять надо пару «оригинал +
 * превью» — её хранит `known`, ключом служит адрес плитки.
 */

/** География компании — что значит «во всех городах компании». */
export type CompanyGeo = { nationwide: boolean; cities: string[] };

type Props = {
  scope: CompanyScope;
  /** `null` — новая услуга. */
  initial: CompanyService | null;
  meta: ServicesMeta | null;
  /** `null` — карточка компании не загрузилась: подпись без перечня городов. */
  companyGeo: CompanyGeo | null;
  breadcrumbs?: React.ReactNode;
};

const INPUT =
  "w-full rounded-lg border border-[#d1d5db] bg-white px-4 py-2.5 text-[15px] text-[#111418] transition-colors placeholder:text-[#9ca3af] focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary";
const LABEL = "mb-2 block text-sm font-semibold text-[#111418]";
const HINT = "mt-1 text-xs leading-relaxed text-[#6b7280]";
const SECTION = "rounded-xl border border-[#e5e7eb] bg-white p-4 shadow-sm md:p-6";
const SECTION_TITLE = "text-base font-bold text-[#111418]";

function knownImages(service: CompanyService | null): Map<string, ServiceImage> {
  const map = new Map<string, ServiceImage>();
  for (const image of service?.images ?? []) map.set(image.thumbnail_url || image.url, image);
  return map;
}

export function ServiceEditor({
  scope,
  initial,
  meta: metaProp,
  companyGeo,
  breadcrumbs,
}: Props) {
  const meta = metaProp ?? FALLBACK_META;
  const base = servicesPage(scope);
  const showToast = useToast();
  const confirm = useConfirm();

  const [service, setService] = useState<CompanyService | null>(initial);
  const [form, setForm] = useState<ServiceForm>(() =>
    initial ? formFromService(initial) : emptyForm(),
  );
  const [savedSignature, setSavedSignature] = useState(() =>
    formSignature(initial ? formFromService(initial) : emptyForm()),
  );
  const known = useRef(knownImages(initial));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const isNew = service === null;
  const savedPublished = service?.is_published === true;
  const dirty = formSignature(form) !== savedSignature;
  const guard = useUnsavedGuard(dirty && !saving);

  const heading = form.name.trim() || (isNew ? "Новая услуга" : "Услуга без названия");

  // Полоса наверху — как у товара: до прокрутки прозрачная, с одной ссылкой
  // «Все услуги»; фон — как только под неё что-то поехало, название — только
  // когда большой заголовок ушёл под неё совсем, иначе имя стояло бы на
  // экране дважды. Порог — замер метки под заголовком, а не число.
  const scrolled = useMainScrolled();
  const phone = usePhone();
  const topbarRef = useRef<HTMLDivElement>(null);
  const headerEndRef = useRef<HTMLDivElement>(null);
  const [headerGone, setHeaderGone] = useState(false);

  useEffect(() => {
    const sentinel = headerEndRef.current;
    const bar = topbarRef.current;
    if (!sentinel || !bar) return;
    const main = bar.closest("main");
    const mainTop = main?.getBoundingClientRect().top ?? 0;
    const top = Math.round(mainTop + bar.getBoundingClientRect().height);
    const observer = new IntersectionObserver(
      ([entry]) => setHeaderGone(!entry.isIntersecting),
      { rootMargin: `-${top}px 0px 0px 0px` },
    );
    observer.observe(sentinel);
    return () => observer.disconnect();
  }, []);
  const sees = useMemo(() => formPriceLabel(form, meta), [form, meta]);

  function patch(next: Partial<ServiceForm>) {
    setForm((prev) => ({ ...prev, ...next }));
    setError(null);
  }

  function reset() {
    const next = service ? formFromService(service) : emptyForm();
    setForm(next);
    setError(null);
  }

  // Blob-адреса новых фото живут, пока форма открыта: при уходе их отзываем.
  const photosRef = useRef(form.photos);
  photosRef.current = form.photos;
  useEffect(
    () => () => {
      for (const photo of photosRef.current) if (photo.file) URL.revokeObjectURL(photo.url);
    },
    [],
  );

  /**
   * Загрузка фото сразу при выборе: ручка кладёт файл в бакет и ничего не
   * пишет в БД. `PhotoUploader` знает пару в именах товара, поэтому адрес
   * оригинала переезжает из `url` в `image_url` и обратно в `imagesOf`.
   */
  async function uploadPhoto(file: File): Promise<UploadedProductImage> {
    const response = await uploadServiceImage(scope, file);
    if (!response || !response.ok) {
      throw new Error(await errorFrom(response, `Не удалось загрузить фото «${file.name}»`));
    }
    const image = (await response.json()) as ServiceImage;
    return { image_url: image.url, thumbnail_url: image.thumbnail_url };
  }

  /** Пары «оригинал + превью» живых фото в порядке плиток. */
  function imagesOf(photos: EditorPhoto[]): ServiceImage[] {
    const images: ServiceImage[] = [];
    for (const photo of kept(photos)) {
      if (photo.uploaded) {
        images.push({ url: photo.uploaded.image_url, thumbnail_url: photo.uploaded.thumbnail_url });
        continue;
      }
      const image = known.current.get(photo.url);
      if (image) images.push(image);
    }
    return images;
  }

  async function save(publish: boolean) {
    const problem = validateForm(form, meta);
    if (problem) {
      setError(problem);
      showToast(problem, "warning");
      return;
    }
    // Фото грузятся при выборе, а уходят с услугой здесь. Сохранить раньше,
    // чем они доехали, значит молча потерять часть фото.
    const shownPhotos = kept(form.photos);
    if (shownPhotos.some((photo) => photo.uploading)) {
      showToast("Подождите, фото ещё загружаются", "warning");
      return;
    }
    if (shownPhotos.some((photo) => photo.file && !photo.uploaded)) {
      showToast("Не все фото загрузились: нажмите «Повторить» на фото или удалите его", "error");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const images = imagesOf(form.photos);
      const payload = payloadFromForm(form, images, publish);
      const response = service
        ? await updateService(scope, service.id, payload)
        : await createService(scope, payload);
      if (!response || !response.ok) {
        const message = await errorFrom(response, "Не удалось сохранить услугу");
        setError(message);
        showToast(message, "error");
        return;
      }
      const saved = (await response.json()) as CompanyService;

      if (isNew) {
        showToast(saved.is_published ? "Услуга опубликована" : "Черновик сохранён", "success");
        guard.leave(`${base}/${saved.id}`);
        return;
      }
      const toast =
        saved.is_published === savedPublished
          ? "Сохранено"
          : saved.is_published
            ? "Услуга опубликована"
            : "Услуга убрана в черновик";
      for (const photo of form.photos) if (photo.file) URL.revokeObjectURL(photo.url);
      known.current = knownImages(saved);
      const next = formFromService(saved);
      setService(saved);
      setForm(next);
      setSavedSignature(formSignature(next));
      showToast(toast, "success");
    } finally {
      setSaving(false);
    }
  }

  async function remove() {
    if (!service) return;
    const ok = await confirm({
      title: "Удалить услугу?",
      message: `«${service.name}» пропадёт со страницы компании. Восстановить её не получится.`,
      confirmLabel: "Удалить",
      danger: true,
    });
    if (!ok) return;
    setSaving(true);
    const response = await deleteService(scope, service.id);
    setSaving(false);
    if (!response || (!response.ok && response.status !== 404)) {
      showToast(await errorFrom(response, "Не удалось удалить услугу"), "error");
      return;
    }
    showToast("Услуга удалена", "success");
    guard.leave(base);
  }

  return (
    <div className="w-full flex-1 px-4 pb-28 pt-6 md:px-8 md:pb-10">
      <div className="mx-auto flex max-w-page-wide flex-col gap-6">
        {/* Липкая полоса — прямой ребёнок колонки, как у товара: `sticky` не
            выходит за пределы родителя, и вложенная в заголовок она уехала бы
            вместе с ним. */}
        <div
          ref={topbarRef}
          className={`sticky top-0 z-30 -mx-4 flex h-[52px] items-center gap-2.5 px-4 transition-colors md:-mx-8 md:h-16 md:gap-3 md:px-8 ${
            scrolled
              ? "border-b border-[#e5e7eb] bg-white/92 backdrop-blur"
              : "border-b border-transparent"
          }`}
        >
          <a
            href={base}
            aria-label="Все услуги"
            className="flex shrink-0 items-center gap-1 text-sm text-[#6b7280] transition-colors hover:text-primary"
          >
            <Icon name="arrow_back" className="text-lg" />
            <span className={headerGone ? "hidden md:inline" : ""}>Все услуги</span>
          </a>
          <span
            className={`min-w-0 flex-1 truncate text-sm font-bold text-[#111418] ${
              headerGone ? "" : "hidden"
            }`}
          >
            {heading}
          </span>
          <div className="ml-auto flex shrink-0 items-center gap-3">
            {!isNew && dirty ? (
              <button
                type="button"
                onClick={reset}
                disabled={saving}
                className="flex shrink-0 items-center gap-1 rounded-lg border border-[#d1d5db] bg-white px-2.5 py-1.5 text-xs font-semibold text-[#6b7280] transition-colors hover:bg-gray-50 disabled:opacity-40 md:h-10 md:gap-1.5 md:px-4 md:text-sm"
              >
                <Icon name="undo" className="text-base" />
                Отменить
              </button>
            ) : null}
            {/* Сохранение широкого экрана — те же две кнопки, что у товара:
                левая сохраняет без публикации, правая делает главное. */}
            <div className="hidden items-center gap-3 md:flex">
              <PublishButtons
                layout="header"
                savedOnServer={!isNew}
                savedPublished={savedPublished}
                dirty={isNew || dirty}
                busy={saving}
                progress="Сохраняем…"
                onSave={(publish) => void save(publish)}
              />
            </div>
          </div>
        </div>

        <div>
          {breadcrumbs}
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <h1 className="text-2xl font-bold tracking-tight text-[#111418] md:text-3xl">{heading}</h1>
            {/* Состояние СОХРАНЁННОЙ услуги, как плашка у товара: форма ещё
                ничего не опубликовала. */}
            {!isNew ? (
              <span
                className={`rounded-full px-2.5 py-1 text-xs font-bold ${
                  savedPublished ? "bg-primary/10 text-primary" : "bg-amber-100 text-amber-700"
                }`}
              >
                {savedPublished ? "Опубликована" : "Черновик, в приложении не видна"}
              </span>
            ) : null}
          </div>
          <p className="mt-1 text-sm text-[#6b7280]">
            Клиент увидит: <b className="text-[#111418]">{sees}</b>
            {form.price_note.trim() ? ` · ${form.price_note.trim()}` : ""}
          </p>
          {/* Метка конца заголовка: по ней полоса понимает, что пора взять
              название себе. */}
          <div ref={headerEndRef} aria-hidden="true" className="h-px" />
        </div>

        {error ? (
          <p
            role="alert"
            className="rounded-lg border border-red-100 bg-red-50 px-4 py-3 text-sm font-medium text-red-600"
          >
            {error}
          </p>
        ) : null}

        <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
          <div className="flex flex-col gap-6 lg:col-span-2">
            <section className={SECTION}>
              <h3 className={`mb-5 ${SECTION_TITLE}`}>Основное</h3>
              <div className="space-y-5">
                <label className="block">
                  <span className={LABEL}>Название</span>
                  <input
                    className={`${INPUT} text-base`}
                    value={form.name}
                    maxLength={meta.name_max}
                    placeholder="Выезд дизайнера с образцами штор"
                    onChange={(event) => patch({ name: event.target.value })}
                  />
                  <p className={HINT}>
                    Так, как клиент сказал бы по телефону: «замер окон», «пошив римских штор»
                  </p>
                </label>

                <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
                  {/* `div`, а не `label`: клик по пункту списка `label` переслал
                      бы на кнопку, и список открылся бы заново. */}
                  <div>
                    <span className={LABEL}>Тип услуги</span>
                    <FormSelect<ServiceKind>
                      ariaLabel="Тип услуги"
                      value={form.kind}
                      options={meta.kinds}
                      onChange={(kind) => patch({ kind })}
                    />
                    <p className={HINT}>Для значка и фильтра в приложении</p>
                  </div>
                  <div>
                    <span className={LABEL}>Формат цены</span>
                    <FormSelect<ServicePriceType>
                      ariaLabel="Формат цены"
                      value={form.price_type}
                      options={meta.price_types}
                      onChange={(priceType) =>
                        patch(
                          isPriced(priceType)
                            ? { price_type: priceType, unit: form.unit || "visit" }
                            : { price_type: priceType, price: "", unit: "" },
                        )
                      }
                    />
                  </div>
                </div>

                {/* Число и единица — только у «фиксированной» и «от». При
                    «бесплатно» и «по запросу» полей нет вовсе, а не стоит
                    заблокированное: заблокированное спрашивает «почему нельзя». */}
                {isPriced(form.price_type) ? (
                  <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
                    <label className="block">
                      <span className={LABEL}>{form.price_type === "from" ? "Цена от" : "Цена"}</span>
                      <div className="relative">
                        <input
                          className={`${INPUT} pr-10`}
                          inputMode="numeric"
                          value={form.price}
                          placeholder="1500"
                          onChange={(event) => patch({ price: event.target.value.replace(/\D/g, "") })}
                        />
                        <span className="absolute right-3 top-1/2 -translate-y-1/2 font-medium text-[#6b7280]">
                          ₽
                        </span>
                      </div>
                    </label>
                    <div>
                      <span className={LABEL}>За что</span>
                      <FormSelect<ServiceUnit | "">
                        ariaLabel="За что цена"
                        value={form.unit}
                        options={[{ value: "", title: "Без единицы" }, ...meta.units]}
                        onChange={(unit) => patch({ unit })}
                      />
                    </div>
                  </div>
                ) : null}

                <label className="block">
                  <span className={LABEL}>
                    Условия цены
                    <span className="ml-1.5 text-xs font-normal text-[#9ca3af]">необязательно</span>
                  </span>
                  <input
                    className={INPUT}
                    value={form.price_note}
                    maxLength={meta.price_note_max}
                    placeholder="при заказе от 30 000 ₽ · засчитывается в стоимость заказа"
                    onChange={(event) => patch({ price_note: event.target.value })}
                  />
                  <p className={HINT}>Покажется под ценой мелким шрифтом</p>
                </label>
              </div>
            </section>

            {/* На телефоне фото — сразу за основным: покупатель видит их первыми,
                и компания должна дойти до них, не пролистав всю форму. Это
                перенос узла, а не показ и скрытие, как у товара: две копии
                загрузчика — два места, куда кладут одни и те же файлы. */}
            {phone ? (
              <ServicePhotos
                form={form}
                onChange={(photos) => patch({ photos })}
                onUpload={uploadPhoto}
              />
            ) : null}

            <AvailabilitySection form={form} meta={meta} companyGeo={companyGeo} patch={patch} />

            <section className={SECTION}>
              <h3 className={SECTION_TITLE}>Коротко о главном</h3>
              <p className={`mb-5 ${HINT}`}>
                Ответы на вопросы, которые клиенты задают первыми. Пустое поле на экране услуги не
                показывается.
              </p>
              <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
                <TextField
                  label="Сколько длится"
                  value={form.duration}
                  max={meta.duration_max}
                  placeholder="1–1,5 часа"
                  onChange={(duration) => patch({ duration })}
                />
                <TextField
                  label="Срок выполнения"
                  value={form.lead_time}
                  max={meta.lead_time_max}
                  placeholder="от 7 дней"
                  onChange={(lead_time) => patch({ lead_time })}
                />
                {/* Города — в «Где доступна»; здесь подробности, по которым не
                    фильтруют: сколько стоит выезд за город. */}
                <TextField
                  label="Условия выезда"
                  value={form.area}
                  max={meta.area_max}
                  placeholder="По городу бесплатно, за МКАД 50 ₽/км"
                  onChange={(area) => patch({ area })}
                />
                <label className="block">
                  <span className={LABEL}>Гарантия</span>
                  <div className="relative">
                    <input
                      className={`${INPUT} pr-24`}
                      inputMode="numeric"
                      maxLength={3}
                      value={form.warranty}
                      placeholder="Без гарантии"
                      onChange={(event) => patch({ warranty: event.target.value.replace(/\D/g, "") })}
                    />
                    <span className="absolute right-3 top-1/2 -translate-y-1/2 font-medium text-[#6b7280]">
                      месяцев
                    </span>
                  </div>
                </label>
              </div>
            </section>

            <ListSection
              title="Что входит"
              items={form.included}
              max={meta.included_max}
              itemMax={meta.included_item_max}
              placeholder="Замер всех окон"
              addLabel="Добавить пункт"
              onChange={(included) => patch({ included })}
            />

            <ListSection
              title="Как проходит"
              items={form.steps}
              max={meta.steps_max}
              itemMax={meta.step_item_max}
              placeholder="Выезд дизайнера с образцами"
              addLabel="Добавить этап"
              numbered
              onChange={(steps) => patch({ steps })}
            />

            <section className={SECTION}>
              <h3 className={`mb-4 ${SECTION_TITLE}`}>Об услуге</h3>
              <textarea
                rows={5}
                className={`${INPUT} resize-y`}
                value={form.description}
                maxLength={meta.description_max}
                placeholder="Что важно знать до заказа: подготовка, оплата, что будет, если не подойдёт"
                onChange={(event) => patch({ description: event.target.value })}
              />
              <div className="mt-1.5 flex justify-end">
                <span className="text-xs font-medium tabular-nums text-gray-400">
                  {form.description.length} / {meta.description_max}
                </span>
              </div>
            </section>

            {!isNew ? (
              <section className="rounded-xl border border-red-100 bg-white p-4 shadow-sm md:p-6">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h3 className={SECTION_TITLE}>Удалить услугу</h3>
                    <p className="mt-0.5 text-sm text-[#6b7280]">
                      Пропадёт со страницы компании. Восстановить нельзя.
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => void remove()}
                    disabled={saving}
                    className="flex h-10 items-center gap-1.5 rounded-lg border border-red-200 bg-white px-4 text-sm font-bold text-red-500 transition-colors hover:bg-red-50 disabled:opacity-50"
                  >
                    <Icon name="delete" className="text-lg" />
                    Удалить
                  </button>
                </div>
              </section>
            ) : null}
          </div>

          {!phone ? (
            <div className="flex flex-col gap-6">
              <ServicePhotos
                form={form}
                onChange={(photos) => patch({ photos })}
                onUpload={uploadPhoto}
              />
            </div>
          ) : null}
        </div>
      </div>

      {/* Сохранение на телефоне — внизу, под пальцем. */}
      <div className="fixed inset-x-0 bottom-[calc(var(--nav-bar-space,0px)_+_var(--vv-bottom,0px))] z-30 flex gap-2 border-t border-gray-200 bg-white/92 px-4 py-2.5 backdrop-blur md:hidden">
        <PublishButtons
          layout="bar"
          savedOnServer={!isNew}
          savedPublished={savedPublished}
          dirty={isNew || dirty}
          busy={saving}
          progress="Сохраняем…"
          onSave={(publish) => void save(publish)}
        />
      </div>
    </div>
  );
}

function companyCitiesText(geo: CompanyGeo | null): string {
  if (!geo) return "Там же, где работает компания";
  if (geo.nationwide) return "По всей России, как в профиле компании";
  if (geo.cities.length === 0) return "Города компании пока не указаны в профиле";
  const shown = geo.cities.slice(0, 4).join(", ");
  return geo.cities.length > 4 ? `${shown} и ещё ${geo.cities.length - 4}` : shown;
}

/**
 * Где услуга доступна. По умолчанию — там же, где компания: почти у всех
 * услуги идут по одним городам, и требовать список в каждой значило бы вбивать
 * его десять раз. Уже — когда услуга локальнее компании: компания «по всей
 * России» шлёт шторы куда угодно, а дизайнер ездит по одному городу.
 *
 * Два варианта — карточками-переключателями, а не галочкой «ограничить»:
 * выбор между двумя ответами на один вопрос, и оба должны быть видны сразу,
 * вместе с тем, что значит первый.
 */
function AvailabilitySection({
  form,
  meta,
  companyGeo,
  patch,
}: {
  form: ServiceForm;
  meta: ServicesMeta;
  companyGeo: CompanyGeo | null;
  patch: (next: Partial<ServiceForm>) => void;
}) {
  const [allCities, setAllCities] = useState<City[]>([]);
  useEffect(() => {
    let alive = true;
    void loadCities().then((cities) => {
      if (alive) setAllCities(cities);
    });
    return () => {
      alive = false;
    };
  }, []);

  const byId = new Map(allCities.map((city) => [city.id, city]));
  const selected = form.city_ids
    .map((id) => byId.get(id))
    .filter((city): city is City => city !== undefined);

  const option = (limit: boolean, title: string, sub: string) => {
    const on = form.limit_cities === limit;
    return (
      <button
        type="button"
        role="radio"
        aria-checked={on}
        onClick={() => patch({ limit_cities: limit })}
        className={`flex flex-1 items-start gap-3 rounded-xl border p-3.5 text-left transition-colors ${
          on ? "border-primary bg-primary/[0.04] ring-1 ring-primary" : "border-[#d1d5db] hover:border-gray-400"
        }`}
      >
        <span
          className={`mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full border-2 ${
            on ? "border-primary" : "border-gray-300"
          }`}
        >
          {on ? <span className="size-2.5 rounded-full bg-primary" /> : null}
        </span>
        <span className="min-w-0">
          <span className="block text-sm font-semibold text-[#111418]">{title}</span>
          <span className="mt-0.5 block text-xs leading-relaxed text-[#6b7280]">{sub}</span>
        </span>
      </button>
    );
  };

  return (
    <section className={SECTION}>
      <h3 className={SECTION_TITLE}>Где доступна</h3>
      <p className={`mb-4 ${HINT}`}>
        По этому приложение решает, показывать ли услугу покупателю из его города.
      </p>
      <div role="radiogroup" aria-label="Где доступна услуга" className="flex flex-col gap-2 md:flex-row">
        {option(false, "Во всех городах компании", companyCitiesText(companyGeo))}
        {option(true, "Только в некоторых городах", "Например, выезд дизайнера только по своему городу")}
      </div>

      {form.limit_cities ? (
        <div className="mt-4">
          <CityPicker
            cities={selected}
            allCities={allCities}
            limit={meta.max_cities}
            onAdd={(city) => patch({ city_ids: [...form.city_ids, city.id] })}
            onRemove={(cityId) => patch({ city_ids: form.city_ids.filter((id) => id !== cityId) })}
            placeholder="Добавить город"
            emptyText="Города не выбраны. Добавьте хотя бы один"
          />
        </div>
      ) : null}

      <div className="mt-5 flex items-center gap-3 border-t border-[#e5e7eb] pt-4">
        <div className="min-w-0 flex-1">
          <p className="text-sm font-semibold text-[#111418]">Можно онлайн</p>
          <p className="mt-0.5 text-xs leading-relaxed text-[#6b7280]">
            Консультация по видеосвязи и другое, что не требует выезда: услугу увидят в любом
            городе.
          </p>
        </div>
        <Toggle
          checked={form.is_online}
          onChange={(is_online) => patch({ is_online })}
          label="Можно онлайн"
        />
      </div>
    </section>
  );
}

/**
 * Лимит фото у товара и услуги один (8), и `PhotoUploader` считает его сам.
 * Разойдутся — блоку понадобится проп лимита, а не вторая копия блока.
 */
function ServicePhotos({
  form,
  onChange,
  onUpload,
}: {
  form: ServiceForm;
  onChange: (photos: EditorPhoto[]) => void;
  onUpload: (file: File) => Promise<UploadedProductImage>;
}) {
  return (
    <PhotoUploader
      photos={form.photos}
      onChange={onChange}
      title="Фото"
      coverHint="Готовые работы и сам процесс. Первое фото станет обложкой в списке услуг."
      onUpload={onUpload}
    />
  );
}

function TextField({
  label,
  value,
  max,
  placeholder,
  onChange,
}: {
  label: string;
  value: string;
  max: number;
  placeholder: string;
  onChange: (value: string) => void;
}) {
  return (
    <label className="block">
      <span className={LABEL}>{label}</span>
      <input
        className={INPUT}
        value={value}
        maxLength={max}
        placeholder={placeholder}
        onChange={(event) => onChange(event.target.value)}
      />
    </label>
  );
}

/**
 * «Что входит» и «Как проходит»: список коротких строк. Enter в строке
 * добавляет следующую — так пункты набирают подряд, не хватаясь за мышь.
 * Пустые строки при сохранении выбрасываются, а не считаются ошибкой.
 */
function ListSection({
  title,
  items,
  max,
  itemMax,
  placeholder,
  addLabel,
  numbered = false,
  onChange,
}: {
  title: string;
  items: string[];
  max: number;
  itemMax: number;
  placeholder: string;
  addLabel: string;
  numbered?: boolean;
  onChange: (items: string[]) => void;
}) {
  const refs = useRef<(HTMLInputElement | null)[]>([]);
  const [focusIndex, setFocusIndex] = useState<number | null>(null);

  useEffect(() => {
    if (focusIndex === null) return;
    refs.current[focusIndex]?.focus();
    setFocusIndex(null);
  }, [focusIndex, items.length]);

  function add(at = items.length) {
    if (items.length >= max) return;
    const next = [...items];
    next.splice(at, 0, "");
    onChange(next);
    setFocusIndex(at);
  }

  return (
    <section className={SECTION}>
      <div className="mb-4 flex items-baseline justify-between gap-3">
        <h3 className={SECTION_TITLE}>{title}</h3>
        <span className="text-xs font-bold tabular-nums text-gray-400">
          {items.length} / {max}
        </span>
      </div>
      <div className="flex flex-col gap-2">
        {items.length ? (
          <ol className="flex flex-col gap-2">
            {items.map((item, index) => (
              <li key={index} className="flex items-center gap-2">
                {numbered ? (
                  <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-primary/10 text-xs font-bold tabular-nums text-primary">
                    {index + 1}
                  </span>
                ) : (
                  <span className="flex size-7 shrink-0 items-center justify-center text-emerald-600">
                    <Icon name="check" className="text-lg" />
                  </span>
                )}
                <input
                  ref={(node) => {
                    refs.current[index] = node;
                  }}
                  className={INPUT}
                  value={item}
                  maxLength={itemMax}
                  placeholder={placeholder}
                  aria-label={`${title}: ${index + 1}`}
                  onChange={(event) => {
                    const next = [...items];
                    next[index] = event.target.value;
                    onChange(next);
                  }}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" && !event.nativeEvent.isComposing) {
                      event.preventDefault();
                      add(index + 1);
                    }
                  }}
                />
                <button
                  type="button"
                  aria-label="Убрать"
                  title="Убрать"
                  onClick={() => onChange(items.filter((_, i) => i !== index))}
                  className="flex size-10 shrink-0 items-center justify-center rounded-lg border border-gray-200 bg-white text-neutral-text-secondary transition-colors hover:bg-gray-50"
                >
                  <Icon name="close" className="text-lg" />
                </button>
              </li>
            ))}
          </ol>
        ) : null}
        <button
          type="button"
          onClick={() => add()}
          disabled={items.length >= max}
          className="inline-flex w-fit items-center gap-1.5 rounded-lg px-1 py-1 text-sm font-bold text-primary disabled:cursor-not-allowed disabled:text-gray-400"
        >
          <Icon name="add" className="text-lg" />
          {addLabel}
        </button>
      </div>
    </section>
  );
}
