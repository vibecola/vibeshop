"use client";

import { useCallback, useEffect, useState } from "react";

import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import {
  fetchThreshold,
  HIGH_THRESHOLD,
  saveThreshold,
  type VisualSearchThreshold,
} from "@/lib/admin-visual-search";
import { num } from "@/lib/format";

/**
 * Порог похожести фотопоиска.
 *
 * Весь экран — одно число, и это не заглушка: ниже этого порога товар не
 * попадает в выдачу поиска по фотографии, а больше настроек у фотопоиска
 * сейчас нет. Порядок работы тот же, что в оригинале: читаем значение,
 * правим, сохраняем; на очень высоком пороге спрашиваем подтверждение, потому
 * что выдача после него почти всегда пустая.
 */

type State = "loading" | "ready" | "error";

export function VisualSearchClient() {
  const toast = useToast();
  const confirm = useConfirm();

  const [state, setState] = useState<State>("loading");
  const [saved, setSaved] = useState<VisualSearchThreshold | null>(null);
  const [value, setValue] = useState("");
  const [fieldError, setFieldError] = useState("");
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    setState("loading");
    try {
      const data = await fetchThreshold();
      setSaved(data);
      setValue(String(data.similarity_threshold_percent));
      setFieldError("");
      setState("ready");
    } catch {
      setState("error");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const submit = useCallback(
    async (event: React.FormEvent) => {
      event.preventDefault();
      setFieldError("");

      const percent = Number(value.replace(",", "."));
      if (!Number.isFinite(percent) || percent < 0 || percent > 100) {
        setFieldError("Введите значение от 0 до 100.");
        return;
      }

      if (percent >= HIGH_THRESHOLD) {
        const ok = await confirm({
          title: "Высокий порог похожести",
          message:
            "При значении 100% похожие товары перестанут попадать в выдачу. Сохранить этот порог?",
          confirmLabel: "Сохранить",
          danger: true,
          icon: "warning",
        });
        if (!ok) return;
      }

      setSaving(true);
      try {
        const data = await saveThreshold(percent);
        setSaved(data);
        setValue(String(data.similarity_threshold_percent));
        toast("Порог похожести сохранён.");
      } catch (e) {
        toast(e instanceof Error ? e.message : "Не удалось сохранить порог.", "error");
      } finally {
        setSaving(false);
      }
    },
    [confirm, toast, value],
  );

  return (
    <section className="max-w-2xl">
      <div className="overflow-hidden rounded-2xl border border-neutral-border bg-white shadow-sm">
        <div className="border-b border-neutral-border px-5 py-5 sm:px-6">
          <div className="flex items-start gap-3">
            <div className="flex size-11 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary">
              <span className="material-symbols-outlined text-2xl">image_search</span>
            </div>
            <div>
              <h2 className="text-base font-bold text-neutral-text">Порог похожести</h2>
              <p className="mt-1 text-sm leading-5 text-neutral-text-secondary">
                Товары с похожестью ниже этого значения не попадут в результаты поиска по фото.
              </p>
            </div>
          </div>
        </div>

        {state === "loading" ? (
          <div className="flex items-center gap-2 px-5 py-6 text-sm text-neutral-text-secondary sm:px-6">
            <span className="material-symbols-outlined animate-spin text-lg">
              progress_activity
            </span>
            Загружаем настройку
          </div>
        ) : null}

        {state === "error" ? (
          <div className="flex flex-col items-center gap-2 px-5 py-8 text-center sm:px-6">
            <span className="material-symbols-outlined text-[32px] text-error-text">
              error_outline
            </span>
            <p className="text-sm font-semibold text-neutral-text">
              Не удалось загрузить настройку
            </p>
            <button
              type="button"
              onClick={() => void load()}
              className="mt-1 text-sm font-bold text-primary transition-colors hover:text-primary-dark"
            >
              Повторить
            </button>
          </div>
        ) : null}

        {state === "ready" ? (
          <form className="p-5 sm:p-6" onSubmit={submit} noValidate>
            <label
              htmlFor="similarity-threshold-percent"
              className="block text-sm font-bold text-neutral-text"
            >
              Минимальная похожесть, %
            </label>
            <div className="mt-2 flex max-w-sm items-center gap-3">
              <input
                id="similarity-threshold-percent"
                name="similarity_threshold_percent"
                type="number"
                min={0}
                max={100}
                step={0.1}
                inputMode="decimal"
                required
                value={value}
                aria-invalid={fieldError ? true : undefined}
                onChange={(event) => {
                  setValue(event.target.value);
                  setFieldError("");
                }}
                className="w-full rounded-xl border border-neutral-border bg-white px-4 py-3 text-lg font-bold text-neutral-text outline-none transition-colors focus:border-primary focus:ring-2 focus:ring-primary/20"
              />
              <span className="text-base font-bold text-neutral-text-secondary" aria-hidden="true">
                %
              </span>
            </div>

            {fieldError ? (
              <p className="mt-2 text-sm text-error-text" role="alert">
                {fieldError}
              </p>
            ) : null}

            <p className="mt-2 text-xs leading-5 text-neutral-text-secondary">
              Допустимый диапазон: от 0 до 100. Чем выше порог, тем меньше товаров будет в
              выдаче.
            </p>

            <div className="mt-6 flex flex-wrap items-center gap-3">
              <button
                type="submit"
                disabled={saving}
                className="inline-flex h-10 items-center justify-center gap-2 rounded-lg bg-primary px-5 text-sm font-bold text-white shadow-sm transition-colors hover:bg-primary-dark disabled:pointer-events-none disabled:opacity-50"
              >
                <span className="material-symbols-outlined text-lg">save</span>
                {saving ? "Сохраняем" : "Сохранить"}
              </button>
              <span className="text-sm text-neutral-text-secondary" aria-live="polite">
                {saved ? `Текущее значение: ${num(saved.similarity_threshold_percent)}%` : null}
              </span>
            </div>
          </form>
        ) : null}
      </div>
    </section>
  );
}
