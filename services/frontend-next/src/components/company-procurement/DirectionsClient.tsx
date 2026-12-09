"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { useAutoGrow } from "@/components/cabinet/useAutoGrow";
import { CategorySheet } from "@/components/expert-procurement/CategoryPicker";
import { BackLink } from "@/components/expert-procurement/ui";
import { Icon } from "@/components/icons";
import { useToast } from "@/components/ui/Toast";
import { plural } from "@/lib/format";
import {
  MAX_ABOUT_LENGTH,
  MAX_DIRECTIONS,
  MAX_TAGS_PER_DIRECTION,
  directionSource,
  loadDirectionCategories,
  loadDirections,
  parseDirections,
  previewDirections,
  saveDirections,
  type Direction,
  type DirectionsReach,
} from "@/lib/procurement-directions";

/**
 * «Что вы можете предложить?» (CompanyDirections.dc.html): компания описывает себя
 * своими словами, нейросеть делит текст на направления с тегами-категориями, компания
 * правит их и сохраняет. По тегам ей приходят заявки, даже когда каталога нет.
 */

const FOCUS = "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-proc-accent";
const PRIMARY = `inline-flex h-11 items-center justify-center gap-2 rounded-[10px] bg-proc-accent px-5 text-[15px] font-semibold text-white transition-[filter,scale] duration-fast hover:brightness-95 active:scale-[0.98] disabled:opacity-60 ${FOCUS}`;
const SECONDARY = `inline-flex h-11 items-center justify-center rounded-[10px] border border-proc-border bg-proc-card px-[18px] text-[15px] font-medium text-proc-ink transition-colors duration-fast hover:bg-proc-neutral active:bg-proc-tint disabled:opacity-60 ${FOCUS}`;
/** Сколько тегов видно в карточке сразу: двадцать тегов на двадцати карточках — бесконечная страница. */
const TAGS_SHOWN = 8;
/** Пауза перед пересчётом после правки: три снятых тега подряд — один запрос. */
const PREVIEW_DELAY_MS = 400;

type Step = "loading" | "input" | "parsing" | "result";
type Picking = { index: number } | { index: null };

export function DirectionsClient() {
  const router = useRouter();
  const toast = useToast();
  const [step, setStep] = useState<Step>("loading");
  const [loadError, setLoadError] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [directions, setDirections] = useState<Direction[]>([]);
  const [serviceArea, setServiceArea] = useState<string | null>(null);
  const [deliveryArea, setDeliveryArea] = useState<string | null>(null);
  const [reach, setReach] = useState<DirectionsReach | null>(null);
  const [recognized, setRecognized] = useState(true);
  const [parseError, setParseError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [picking, setPicking] = useState<Picking | null>(null);
  const [saved, setSaved] = useState(false);
  const textRef = useAutoGrow(text);
  const previewRun = useRef(0);

  const start = useCallback(() => {
    setLoadError(null);
    setStep("loading");
    loadDirections().then(
      (state) => {
        setText(state.about_text ?? "");
        setServiceArea(state.service_area);
        setDeliveryArea(state.delivery_area);
        setDirections(state.directions);
        setSaved(Boolean(state.about_text));
        setStep(state.about_text ? "result" : "input");
      },
      (failure: Error) => setLoadError(failure.message),
    );
  }, []);

  useEffect(start, [start]);

  // Счёт «подходят N заявок» и «есть в каталоге» идёт за набором на экране.
  useEffect(() => {
    if (step !== "result") return;
    const run = ++previewRun.current;
    const timer = window.setTimeout(() => {
      previewDirections(directions).then(
        (preview) => {
          if (run !== previewRun.current) return;
          setReach(preview.reach);
          setDirections((current) =>
            current.length === preview.directions.length
              ? current.map((direction, index) => ({
                ...direction,
                catalog_products: preview.directions[index].catalog_products,
              }))
              : current,
          );
        },
        () => {
          if (run === previewRun.current) setReach(null);
        },
      );
    }, PREVIEW_DELAY_MS);
    return () => window.clearTimeout(timer);
    // Пересчёт зависит от тегов и названий, не от счётчиков, которые он сам и пишет.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, JSON.stringify(directions.map(({ title, kind, tags }) => [title, kind, tags.map((tag) => tag.category_id)]))]);

  async function parse() {
    const source = text.trim();
    if (!source) {
      textRef.current?.focus();
      return;
    }
    setParseError(null);
    setStep("parsing");
    try {
      const result = await parseDirections(source);
      setDirections(result.directions);
      setReach(result.reach);
      setServiceArea(result.service_area);
      setDeliveryArea(result.delivery_area);
      setRecognized(result.recognized);
      setStep("result");
    } catch (failure) {
      setParseError((failure as Error).message);
      setStep("input");
    }
  }

  async function save() {
    if (saving) return;
    setSaving(true);
    try {
      await saveDirections({
        about_text: text.trim(),
        service_area: serviceArea,
        delivery_area: deliveryArea,
        directions,
      });
      toast("Направления сохранены", "success");
      router.push("/procurement");
    } catch (failure) {
      toast((failure as Error).message, "error");
      setSaving(false);
    }
  }

  function patch(index: number, change: (direction: Direction) => Direction) {
    setDirections((current) => current.map((direction, at) => (at === index ? change(direction) : direction)));
  }

  const empty = directions.some((direction) => direction.tags.length === 0);

  return (
    <div className="flex-1 bg-proc-page px-4 pb-10 pt-5 text-proc-ink min-[760px]:px-10 min-[760px]:pb-14 min-[760px]:pt-8">
      <div className="mx-auto flex max-w-[1080px] flex-col gap-3">
        <BackLink href="/procurement">Заявки от дизайнеров</BackLink>
        <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_320px]">
          <section className="flex min-w-0 flex-col gap-4 rounded-[18px] border border-proc-border bg-proc-card p-5 sm:p-7">
            <div>
              <h1 className="text-[26px] font-bold leading-[1.15] tracking-[-0.02em] sm:text-[30px]">
                Что вы можете предложить?
              </h1>
              <p className="mt-2 text-[15px] leading-[1.5] text-proc-secondary">
                Опишите своими словами, с чем работаете, даже то, чего ещё нет в каталоге. Нейросеть подберёт
                направления, и вы будете получать подходящие заявки дизайнеров.
              </p>
            </div>

            {loadError ? (
              <div role="alert" className="flex flex-col items-start gap-3 rounded-xl bg-proc-neutral p-4">
                <p className="text-sm text-proc-error">{loadError}</p>
                <button type="button" className={SECONDARY} onClick={start}>Повторить</button>
              </div>
            ) : step === "loading" ? (
              <div role="status" aria-label="Загружаем направления" className="flex flex-col gap-2.5">
                <div className="h-[150px] rounded-xl bg-proc-neutral motion-safe:animate-pulse" />
              </div>
            ) : step === "input" ? (
              <InputStep
                textRef={textRef}
                text={text}
                onText={setText}
                error={parseError}
                onParse={() => void parse()}
                onCancel={saved ? () => setStep("result") : undefined}
              />
            ) : step === "parsing" ? (
              <ParsingStep text={text} />
            ) : (
              <>
                <p className="proc-rise text-[15px] leading-[1.5] text-[#183F99]">
                  {recognized ? (
                    <>
                      <b>Мы поняли так.</b> Проверьте и поправьте, если что-то не так. По этим направлениям мы будем
                      присылать заявки.
                    </>
                  ) : (
                    <>
                      <b>Не получилось разобрать автоматически.</b> Добавьте направления сами: выберите категории, в
                      которых хотите получать заявки.
                    </>
                  )}
                </p>

                {directions.length > 0 ? (
                  <ul className="m-0 flex list-none flex-col gap-2.5 p-0">
                    {directions.map((direction, index) => (
                      <li
                        key={`${direction.title}-${index}`}
                        className="proc-rise"
                        style={{ animationDelay: `calc(var(--duration-fast) * ${Math.min(index, 6)})` }}
                      >
                        <DirectionCard
                          direction={direction}
                          onRemove={() => setDirections((current) => current.filter((_, at) => at !== index))}
                          onRemoveTag={(categoryId) =>
                            patch(index, (current) => ({
                              ...current,
                              tags: current.tags.filter((tag) => tag.category_id !== categoryId),
                            }))
                          }
                          onAddTag={() => setPicking({ index })}
                        />
                      </li>
                    ))}
                  </ul>
                ) : null}

                {directions.length < MAX_DIRECTIONS ? (
                  <button
                    type="button"
                    onClick={() => setPicking({ index: null })}
                    className={`inline-flex min-h-11 items-center gap-1.5 self-start rounded-xl border border-dashed border-[#C9D0DD] px-4 text-sm font-semibold text-proc-secondary transition-colors duration-fast hover:bg-proc-page ${FOCUS}`}
                  >
                    <Icon name="add" className="text-lg" />
                    Добавить направление
                  </button>
                ) : null}

                {serviceArea || deliveryArea ? (
                  <div className="proc-rise grid gap-2.5 sm:grid-cols-2">
                    {serviceArea ? <AreaCard label="Монтаж и выезд" value={serviceArea} /> : null}
                    {deliveryArea ? <AreaCard label="Доставка" value={deliveryArea} /> : null}
                  </div>
                ) : null}

                <ReachLine reach={reach} />

                {empty ? (
                  <p className="text-[13px] leading-5 text-proc-amber-ink">
                    У направления без тегов заявок не будет. Добавьте тег или уберите направление.
                  </p>
                ) : null}

                <div className="flex flex-wrap gap-2 border-t border-proc-divider pt-3">
                  <button type="button" className={PRIMARY} disabled={saving} onClick={() => void save()}>
                    {saving ? <Icon name="progress_activity" className="text-lg motion-safe:animate-spin" /> : null}
                    Сохранить и смотреть заявки
                  </button>
                  <button type="button" className={SECONDARY} disabled={saving} onClick={() => setStep("input")}>
                    Изменить текст
                  </button>
                </div>
              </>
            )}
          </section>

          <aside className="flex min-w-0 flex-col gap-4">
            <div className="rounded-2xl border border-proc-border bg-proc-card p-5">
              <h2 className="mb-3.5 text-base font-semibold">Как это работает</h2>
              <ol className="m-0 flex list-none flex-col gap-3.5 p-0">
                <HowStep n={1} title="Пишете, чем занимаетесь">Товары, работы на заказ, услуги, города</HowStep>
                <HowStep n={2} title="Проверяете направления">Нейросеть сопоставит их с категориями заявок</HowStep>
                <HowStep n={3} title="Получаете заявки">Новые направления можно добавить в любой момент</HowStep>
              </ol>
            </div>
            <div className="flex flex-col gap-2 rounded-2xl border border-proc-border bg-proc-card p-5">
              <h2 className="text-base font-semibold">Каталог не обязателен</h2>
              <p className="text-[13px] leading-[1.45] text-proc-secondary">
                Но с товарами в каталоге ваши предложения выглядят убедительнее: дизайнер сразу видит фото и цены.
              </p>
              <Link
                prefetch={false}
                href="/products"
                className={`inline-flex min-h-11 items-center self-start text-[13px] font-semibold text-proc-accent hover:underline ${FOCUS}`}
              >
                Перейти в каталог
              </Link>
            </div>
          </aside>
        </div>
      </div>

      <CategorySheet
        open={picking !== null}
        onClose={() => setPicking(null)}
        selectedId={null}
        subtitle={picking?.index != null ? directions[picking.index]?.title : "Новое направление"}
        load={loadDirectionCategories}
        showCompanies={false}
        onPick={(category) => {
          const tag = { category_id: category.id, label: category.name, category_name: category.name };
          if (picking?.index == null) {
            setDirections((current) => [
              ...current,
              { title: category.name, kind: "product", quote: null, tags: [tag], catalog_products: 0 },
            ]);
          } else {
            patch(picking.index, (direction) =>
              direction.tags.some((existing) => existing.category_id === category.id)
                ? direction
                : { ...direction, tags: [...direction.tags, tag] },
            );
          }
          setPicking(null);
        }}
      />
    </div>
  );
}

function InputStep({
  textRef,
  text,
  onText,
  error,
  onParse,
  onCancel,
}: {
  textRef: React.RefObject<HTMLTextAreaElement | null>;
  text: string;
  onText: (value: string) => void;
  error: string | null;
  onParse: () => void;
  onCancel?: () => void;
}) {
  return (
    <>
      <div className="flex flex-col gap-2">
        <label htmlFor="company-about" className="text-[13px] font-semibold">О компании</label>
        <textarea
          id="company-about"
          ref={textRef}
          rows={5}
          value={text}
          maxLength={MAX_ABOUT_LENGTH}
          onChange={(event) => onText(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
              event.preventDefault();
              onParse();
            }
          }}
          placeholder="Например: продаём и монтируем освещение: люстры, бра, трековые системы. Под заказ делаем латунные светильники по эскизам. Ещё есть шторы и карнизы. Доставка по Москве и области."
          className="block min-h-[140px] w-full resize-none rounded-xl border border-[#D5D9E2] p-3.5 text-base leading-[1.55] placeholder:text-proc-muted focus:border-proc-accent focus:outline-none focus:ring-4 focus:ring-proc-accent/12 sm:text-[15px]"
        />
        <p className="text-[13px] leading-5 text-proc-muted">
          Подскажите: что продаёте · что делаете на заказ · какие услуги · в каких городах
        </p>
      </div>
      {error ? <p role="alert" className="text-sm text-proc-error">{error}</p> : null}
      <div className="flex flex-wrap items-center justify-end gap-2 border-t border-proc-divider pt-3">
        {onCancel ? (
          <button type="button" className={SECONDARY} onClick={onCancel}>Отмена</button>
        ) : null}
        <button type="button" className={PRIMARY} disabled={!text.trim()} onClick={onParse}>
          Разобрать описание
        </button>
      </div>
    </>
  );
}

function ParsingStep({ text }: { text: string }) {
  return (
    <>
      <div className="whitespace-pre-wrap break-words rounded-xl border border-[#DCE3F2] bg-[#FBFCFF] p-3.5 text-[15px] leading-[1.55] text-proc-muted [overflow-wrap:anywhere]">
        {text}
      </div>
      <p role="status" className="text-sm font-semibold text-[#183F99]">
        Нейросеть разбирает описание…
      </p>
      <div aria-hidden="true" className="flex flex-col gap-2.5">
        {[["35%", ["80px", "60px", "110px"]], ["28%", ["70px", "90px"]]].map(([width, chips], index) => (
          <div key={index} className="flex flex-col gap-2.5 rounded-xl border border-[#E1E6F2] p-3.5 motion-safe:animate-pulse">
            <div className="h-3.5 rounded-md bg-proc-tint" style={{ width: width as string }} />
            <div className="flex gap-1.5">
              {(chips as string[]).map((chip, at) => (
                <div key={at} className="h-[26px] rounded-full bg-proc-tint" style={{ width: chip }} />
              ))}
            </div>
          </div>
        ))}
      </div>
    </>
  );
}

function DirectionCard({
  direction,
  onRemove,
  onRemoveTag,
  onAddTag,
}: {
  direction: Direction;
  onRemove: () => void;
  onRemoveTag: (categoryId: number) => void;
  onAddTag: () => void;
}) {
  const source = directionSource(direction);
  const [allTags, setAllTags] = useState(false);
  // Только что добавленный тег встаёт в конец: под «ещё N» его не видно бы было.
  const tagCount = useRef(direction.tags.length);
  useEffect(() => {
    if (direction.tags.length > tagCount.current) setAllTags(true);
    tagCount.current = direction.tags.length;
  }, [direction.tags.length]);
  const extra = allTags ? 0 : Math.max(0, direction.tags.length - TAGS_SHOWN);
  const tags = extra ? direction.tags.slice(0, TAGS_SHOWN) : direction.tags;
  return (
    <div className="flex flex-col gap-2.5 rounded-[14px] border border-[#E1E6F2] p-4">
      <div className="flex items-start gap-2">
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2 pt-0.5">
          <h2 className="min-w-0 break-words text-base font-bold [overflow-wrap:anywhere]">{direction.title}</h2>
          <span
            className={`rounded-[10px] px-2 py-[3px] text-xs font-semibold ${
              source.tone === "catalog" ? "bg-proc-success text-proc-success-ink" : "bg-proc-tint text-[#183F99]"
            }`}
          >
            {source.label}
          </span>
        </div>
        <button
          type="button"
          aria-label={`Убрать направление «${direction.title}»`}
          onClick={onRemove}
          className={`-my-2.5 -mr-2.5 inline-flex size-11 shrink-0 items-center justify-center rounded-full text-proc-muted transition-colors duration-fast hover:bg-proc-neutral hover:text-proc-ink ${FOCUS}`}
        >
          <Icon name="close" className="text-lg" />
        </button>
      </div>
      <ul aria-label="Теги" className="m-0 flex list-none flex-wrap gap-1.5 p-0">
        {tags.map((tag) => (
          <li key={tag.category_id} className="min-w-0 max-w-full">
            <span
              title={tag.category_name !== tag.label ? `${tag.label} · категория: ${tag.category_name}` : tag.label}
              className="inline-flex h-[30px] max-w-full items-center gap-0.5 rounded-full bg-[#F1F3F6] pl-3 text-[13px] text-proc-ink"
            >
              <span className="min-w-0 truncate">{tag.label}</span>
              <button
                type="button"
                aria-label={`Убрать тег «${tag.label}»`}
                onClick={() => onRemoveTag(tag.category_id)}
                className={`relative inline-flex size-[30px] shrink-0 items-center justify-center rounded-full text-proc-muted after:absolute after:-inset-1.5 hover:text-proc-ink ${FOCUS}`}
              >
                <Icon name="close" className="text-sm" />
              </button>
            </span>
          </li>
        ))}
        {extra || (allTags && direction.tags.length > TAGS_SHOWN) ? (
          <li>
            <button
              type="button"
              aria-expanded={allTags}
              onClick={() => setAllTags((value) => !value)}
              className={`relative inline-flex h-[30px] items-center px-1.5 text-[13px] font-semibold text-proc-muted after:absolute after:-inset-y-1.5 after:inset-x-0 hover:text-proc-ink ${FOCUS}`}
            >
              {extra ? `ещё ${extra}` : "Свернуть"}
            </button>
          </li>
        ) : null}
        {direction.tags.length < MAX_TAGS_PER_DIRECTION ? (
          <li>
            <button
              type="button"
              onClick={onAddTag}
              className={`relative inline-flex h-[30px] items-center rounded-full border border-dashed border-[#C9D0DD] bg-proc-card px-3 text-[13px] text-proc-muted after:absolute after:-inset-y-1.5 after:inset-x-0 hover:text-proc-ink ${FOCUS}`}
            >
              + добавить
            </button>
          </li>
        ) : null}
      </ul>
      {direction.quote ? (
        <p className="border-l-2 border-[#DCE3F2] pl-2 text-xs leading-[1.45] text-proc-muted">
          из текста: «{direction.quote}»
        </p>
      ) : null}
    </div>
  );
}

function AreaCard({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-[14px] border border-[#E1E6F2] p-3.5">
      <p className="mb-1.5 text-xs text-proc-muted">{label}</p>
      <p className="break-words text-sm font-semibold [overflow-wrap:anywhere]">{value}</p>
    </div>
  );
}

function ReachLine({ reach }: { reach: DirectionsReach | null }) {
  if (!reach) return null;
  if (reach.will_see === 0) {
    return (
      <p className="flex items-center gap-2.5 rounded-xl bg-proc-neutral px-3.5 py-3 text-sm text-proc-secondary">
        <Icon name="schedule" className="text-lg" />
        Открытых заявок по этим направлениям пока нет. Новые придут на почту.
      </p>
    );
  }
  return (
    <p className="flex items-center gap-2.5 rounded-xl bg-proc-success px-3.5 py-3 text-sm text-proc-success-ink">
      <Icon name="check" className="shrink-0 text-lg" />
      <span>
        Под это уже подходят{" "}
        <b>{plural(reach.will_see, "открытая заявка", "открытые заявки", "открытых заявок")}</b>
        {reach.sees_now !== reach.will_see ? `. Раньше вы видели ${reach.sees_now}` : null}
      </span>
    </p>
  );
}

function HowStep({ n, title, children }: { n: number; title: string; children: React.ReactNode }) {
  return (
    <li className="flex gap-3">
      <span className="flex size-6 shrink-0 items-center justify-center rounded-md bg-proc-tint text-xs font-bold text-[#183F99]">
        {n}
      </span>
      <span className="text-[13px] leading-[1.45] text-proc-secondary">
        <b className="block text-proc-ink">{title}</b>
        {children}
      </span>
    </li>
  );
}
