"use client";

import { useCallback, useEffect, useState } from "react";

import { Icon } from "@/components/icons";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import {
  fetchRuleSuggestions,
  quantityLabel,
  rublesLabel,
  ruleLabel,
  RULE_REASONS,
  saveFeedRules,
  warehouseLabel,
  type RuleSuggestions,
} from "@/lib/feed-rules";

/**
 * Подбор правила источника (NEC-547).
 *
 * Система не понимает, где у магазина лежит цена, и не делает вид: она смотрит
 * в уже скачанный фид, примеряет известные шаблоны и отвечает числом — «в
 * описании нашли цену у 123 товаров, вот три из них». Решает человек, и решает
 * по числу, а не наугад.
 *
 * Показываем обе стороны решения и остаток: «сейчас у 79, станет у 202, без
 * цены останется 21». Обещать полное решение там, где 21 товар всё равно без
 * цены, значит отправить компанию искать несуществующую ошибку у себя.
 *
 * Блока три, и мера у каждого своя. Цена: сколько товаров её получат или
 * сменят. Склады: сколько остатка складывается сейчас и сколько останется.
 * Артикул: у скольких товаров поле заполнено, потому что товар без артикула не
 * загрузится вовсе. Считать все три одной меркой значило бы показать «изменится
 * у 0» там, где правило про остаток, и убедить админа, что оно не работает.
 *
 * Правила накапливаются: у выгрузки 1С их до трёх сразу, и экран, схлопнувшийся
 * после первого, второе включить не даст.
 */
export function RulePicker({
  feedSourceId,
  disabled,
  onApplied,
}: {
  feedSourceId: string;
  disabled: boolean;
  onApplied: (label: string) => void;
}) {
  const toast = useToast();
  const confirm = useConfirm();
  const [data, setData] = useState<RuleSuggestions | null>(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [applied, setApplied] = useState<string[]>([]);
  const [picked, setPicked] = useState<string[]>([]);
  const [skuField, setSkuField] = useState("");

  /*
   * Правила накапливаются, а не заменяют друг друга. У выгрузки 1С их до трёх
   * сразу (тип цены, склады, поле артикула), а PATCH пишет объект целиком:
   * отправив одно правило без остальных, экран стёр бы то, что включили
   * минуту назад, и никакого следа этого на экране не осталось бы. Поэтому
   * текущий набор всегда берётся из ответа сервера, а не копится в состоянии.
   */
  const rules = data?.current_rules ?? {};

  const load = useCallback(() => {
    let alive = true;
    fetchRuleSuggestions(feedSourceId)
      .then((result) => {
        if (!alive) return;
        setData(result);
        // Галочки складов и поле артикула подставляются из УЖЕ включённого
        // правила. Пустыми они означали бы «ничего не выбрано», и админ,
        // добавляя один склад, снял бы остальные, не заметив этого.
        const stock = result.current_rules?.stock as
          | { warehouses?: string[] }
          | undefined;
        setPicked(Array.isArray(stock?.warehouses) ? stock.warehouses : []);
        const sku = result.current_rules?.sku_field as
          | { source?: string }
          | undefined;
        setSkuField(typeof sku?.source === "string" ? sku.source : "");
      })
      .catch((e) => {
        if (alive) setError(e instanceof Error ? e.message : "Не удалось подобрать правило.");
      });
    return () => {
      alive = false;
    };
  }, [feedSourceId]);

  useEffect(load, [load]);

  const write = async (
    next: Record<string, unknown>,
    label: string | null,
    done: string,
  ) => {
    setSaving(true);
    try {
      await saveFeedRules(feedSourceId, next);
      if (label) {
        const labels = [...applied, label];
        setApplied(labels);
        onApplied(labels.join("; "));
      }
      toast(done);
      // Перечитываем: сервер пересчитает подсказки под новый набор и уберёт из
      // списка то, что мы только что включили. Без этого кнопка под включённым
      // правилом оставалась активной и предлагала включить его снова.
      load();
    } catch (e) {
      toast(e instanceof Error ? e.message : "Не удалось изменить правило.", "error");
    } finally {
      setSaving(false);
    }
  };

  const apply = (patch: Record<string, unknown>, label: string) =>
    write({ ...rules, ...patch }, label, "Правило включено");

  const drop = async (key: string) => {
    const ok = await confirm({
      title: "Снять правило?",
      message: `«${ruleLabel({ [key]: rules[key] })}» перестанет действовать на ближайшей синхронизации.`,
      confirmLabel: "Снять",
      icon: "tune",
    });
    if (!ok) return;
    const next = { ...rules };
    delete next[key];
    await write(next, null, "Правило снято");
  };

  if (error) {
    return <p className="text-sm text-rose-700">{error}</p>;
  }

  if (!data) {
    return (
      <p className="text-sm text-neutral-text-secondary">Смотрим, что в фиде…</p>
    );
  }

  const nothing =
    data.suggestions.length === 0 &&
    data.warehouses.length === 0 &&
    data.sku_fields.length === 0;

  if (nothing && applied.length === 0) {
    return (
      <div className="flex flex-col gap-3">
        {/* Даже когда предлагать нечего, включённое правило надо видеть: без
            этого «предлагать нечего» читается как «правил нет», а снять
            неудачное правило становится негде. */}
        <CurrentRules rules={rules} disabled={disabled || saving} onDrop={drop} />
        <p className="text-sm text-neutral-text-secondary">
          {(data.reason && RULE_REASONS[data.reason]) ||
            "Подобрать правило не получилось."}
        </p>
      </div>
    );
  }

  const stockTotal = data.warehouses.reduce(
    (sum, item) => sum + (Number(item.quantity) || 0),
    0,
  );
  const stockPicked = data.warehouses
    .filter((item) => picked.includes(item.id))
    .reduce((sum, item) => sum + (Number(item.quantity) || 0), 0);
  const sku = data.sku_fields.find((item) => item.source === skuField);

  return (
    <div className="flex flex-col gap-3">
      <span className="text-xs font-bold uppercase tracking-wider text-neutral-text-secondary">
        Правило источника
      </span>

      <CurrentRules rules={rules} disabled={disabled || saving} onDrop={drop} />

      {applied.length > 0 ? (
        <p className="flex items-start gap-1.5 rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800">
          <Icon name="task_alt" className="mt-0.5 shrink-0 text-base" />
          <span>
            Включили: {applied.join("; ")}. Источник пересчитается на ближайшей
            синхронизации.
          </span>
        </p>
      ) : null}

      {data.suggestions.map((suggestion, index) => (
        <div
          key={index}
          className="flex flex-col gap-2 rounded-lg border border-sky-200 bg-sky-50 p-3"
        >
          <div className="text-sm font-bold text-neutral-text">
            {ruleLabel(suggestion.rules, suggestion.name)}
          </div>
          {suggestion.covers === 0 ? (
            <p className="flex items-start gap-1.5 text-sm font-bold text-rose-700">
              <Icon name="warning" className="mt-0.5 shrink-0 text-base" />
              Этот тип цены объявлен в 1С, но не проставлен ни у одного товара.
              Включив его, вы обнулите каталог.
            </p>
          ) : null}
          <p className="text-sm text-neutral-text">
            Сейчас цена у{" "}
            <b className="tabular-nums">{suggestion.with_price_now}</b> из{" "}
            <b className="tabular-nums">{suggestion.total}</b>. С правилом будет у{" "}
            <b className="tabular-nums">{suggestion.with_price_after}</b>
            {suggestion.still_without_price > 0 ? (
              <>
                , без цены останется{" "}
                <b className="tabular-nums">{suggestion.still_without_price}</b>
              </>
            ) : null}
            .
            {/* У 1С цена есть у всех, и «станет у стольких же» ничего не
                говорит. Главное число там — у скольких она станет ДРУГОЙ. */}
            {suggestion.changes > 0 ? (
              <>
                {" "}
                Цена изменится у{" "}
                <b className="tabular-nums">{suggestion.changes}</b>.
              </>
            ) : null}
          </p>

          {suggestion.samples.length > 0 ? (
            <ul className="flex flex-col gap-1">
              {suggestion.samples.map((sample) => (
                <li
                  key={sample.sku}
                  className="flex flex-wrap items-baseline gap-x-2 text-sm text-neutral-text-secondary"
                >
                  <span className="text-neutral-text">{sample.name}</span>
                  {sample.price_before ? (
                    <span className="tabular-nums line-through">
                      {rublesLabel(sample.price_before)}
                    </span>
                  ) : null}
                  <span className="font-bold text-neutral-text tabular-nums">
                    {sample.is_custom ? "от " : ""}
                    {rublesLabel(sample.price)}
                  </span>
                  <code className="font-mono text-[11px]">{sample.sku}</code>
                </li>
              ))}
            </ul>
          ) : null}

          <p className="text-xs text-neutral-text-secondary">
            Сверьте примеры с витриной магазина: это те же числа, которые увидит
            покупатель.
          </p>

          <Action
            icon="tune"
            label="Включить правило"
            primary
            disabled={disabled || saving}
            onClick={() => void apply(suggestion.rules, ruleLabel(suggestion.rules, suggestion.name))}
          />
        </div>
      ))}

      {/*
        Склады. Выбор здесь не одного варианта из списка, а подмножества:
        магазин держит и «Витрину», и «Магазин на Ленина», а «Резерв» на
        витрину пускать нельзя. Поэтому галочки, а не кнопка на каждом складе.
      */}
      {data.warehouses.length > 0 ? (
        <div className="flex flex-col gap-2 rounded-lg border border-sky-200 bg-sky-50 p-3">
          <div className="text-sm font-bold text-neutral-text">
            Откуда считать остаток
          </div>
          <p className="text-sm text-neutral-text">
            Сейчас складываются все склады: получается{" "}
            <b className="tabular-nums">{quantityLabel(String(stockTotal))}</b>.
            {picked.length > 0 ? (
              <>
                {" "}
                С правилом останется{" "}
                <b className="tabular-nums">{quantityLabel(String(stockPicked))}</b>.
              </>
            ) : null}
          </p>
          <ul className="flex flex-col gap-1">
            {data.warehouses.map((warehouse) => (
              <li key={warehouse.id}>
                <label className="flex items-baseline gap-2 text-sm text-neutral-text">
                  <input
                    type="checkbox"
                    checked={picked.includes(warehouse.id)}
                    onChange={(event) =>
                      setPicked((current) =>
                        event.target.checked
                          ? [...current, warehouse.id]
                          : current.filter((id) => id !== warehouse.id),
                      )
                    }
                    className="size-4 shrink-0 self-center accent-primary"
                  />
                  <span className={warehouse.name ? "" : "font-mono text-[13px]"}>
                    {warehouseLabel(warehouse)}
                  </span>
                  <span className="text-neutral-text-secondary tabular-nums">
                    {quantityLabel(warehouse.quantity)} у {warehouse.products}{" "}
                    товаров
                  </span>
                </label>
              </li>
            ))}
          </ul>
          <p className="text-xs text-neutral-text-secondary">
            Резервы и служебные склады сюда попадать не должны: покупатель
            закажет то, чего не отгрузят.
          </p>
          <Action
            icon="tune"
            label="Считать только по отмеченным"
            primary
            disabled={disabled || saving || picked.length === 0}
            onClick={() =>
              void apply(
                { stock: { warehouses: picked } },
                `остаток со складов: ${data.warehouses
                  .filter((item) => picked.includes(item.id))
                  .map(warehouseLabel)
                  .join(", ")}`,
              )
            }
          />
        </div>
      ) : null}

      {/*
        Поле артикула. Единственное правило 1С, где ошибка не молчаливая: товар
        без артикула не загрузится вовсе. Но увидеть это надо ДО выбора, а не
        по числу пропавших товаров после синхронизации.
      */}
      {data.sku_fields.length > 0 ? (
        <div className="flex flex-col gap-2 rounded-lg border border-sky-200 bg-sky-50 p-3">
          <div className="text-sm font-bold text-neutral-text">Откуда брать артикул</div>
          <ul className="flex flex-col gap-1">
            {data.sku_fields.map((field) => (
              <li key={field.source}>
                <label className="flex items-baseline gap-2 text-sm text-neutral-text">
                  <input
                    type="radio"
                    name="sku-field"
                    checked={skuField === field.source}
                    onChange={() => setSkuField(field.source)}
                    className="size-4 shrink-0 self-center accent-primary"
                  />
                  <span>{field.source}</span>
                  <span className="text-neutral-text-secondary tabular-nums">
                    заполнено у {field.covers} из {field.total}
                  </span>
                </label>
              </li>
            ))}
          </ul>
          {sku && sku.covers < sku.total ? (
            <p className="flex items-start gap-1.5 text-sm font-bold text-rose-700">
              <Icon name="warning" className="mt-0.5 shrink-0 text-base" />
              У {sku.total - sku.covers} товаров это поле пустое: без артикула
              они не загрузятся вовсе.
            </p>
          ) : null}
          <Action
            icon="tune"
            label="Брать артикул отсюда"
            primary
            disabled={disabled || saving || !skuField}
            onClick={() =>
              void apply(
                { sku_field: { source: skuField } },
                `артикул из поля «${skuField}»`,
              )
            }
          />
        </div>
      ) : null}
    </div>
  );
}

/**
 * Что у источника включено сейчас.
 *
 * Без этого блока экран показывал только варианты, и админ не знал, стоит ли
 * уже что-нибудь: правило, включённое месяц назад коллегой, выглядело как
 * отсутствие правил. Снять его тоже было нечем — только сырым JSON через API.
 */
function CurrentRules({
  rules,
  disabled,
  onDrop,
}: {
  rules: Record<string, unknown>;
  disabled: boolean;
  onDrop: (key: string) => void;
}) {
  const keys = Object.keys(rules);
  if (keys.length === 0) return null;

  return (
    <ul className="flex flex-col gap-1.5">
      {keys.map((key) => (
        <li
          key={key}
          className="flex flex-wrap items-center gap-2 rounded-lg border border-neutral-border bg-white px-3 py-2 text-sm"
        >
          <Icon name="tune" className="shrink-0 text-base text-primary" />
          <span className="min-w-0 flex-1 text-neutral-text">
            {ruleLabel({ [key]: rules[key] })}
          </span>
          <button
            type="button"
            disabled={disabled}
            onClick={() => onDrop(key)}
            className="text-sm font-bold text-neutral-text-secondary transition-colors hover:text-rose-700 disabled:opacity-40"
          >
            Снять
          </button>
        </li>
      ))}
    </ul>
  );
}

/** Кнопка внутри подбора: тот же вид, что у действий заявки. */
function Action({
  icon,
  label,
  onClick,
  disabled,
  primary,
}: {
  icon: React.ComponentProps<typeof Icon>["name"];
  label: string;
  onClick: () => void;
  disabled?: boolean;
  primary?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className={`inline-flex h-10 items-center gap-2 rounded-lg px-4 text-sm font-bold shadow-sm transition-colors disabled:cursor-not-allowed disabled:opacity-40 ${
        primary
          ? "bg-primary text-white hover:bg-primary/90"
          : "border border-neutral-border bg-white text-neutral-text hover:bg-gray-50"
      }`}
    >
      <Icon name={icon} className="text-lg" />
      {label}
    </button>
  );
}
