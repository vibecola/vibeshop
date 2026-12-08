"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { SaveBar } from "@/components/cabinet/SaveBar";
import { usePhone } from "@/components/cabinet/usePhone";
import { useUnsavedGuard } from "@/components/cabinet/useUnsavedGuard";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import {
  formOf,
  normalize,
  NOTES_LIMIT,
  PLATFORM_NAMES,
  sameForm,
  saveSettings,
  validate,
  type AppVersionForm,
  type AppVersionSettings,
  type FieldName,
  type Platform,
} from "@/lib/admin-app-versions";
import { formatMoscow } from "@/lib/format";

/**
 * Настройки одной платформы.
 *
 * Форма на платформу своя, потому что сохраняются они порознь: ручка
 * `PATCH /admin/app-versions/{platform}` пишет одну строку, и общая кнопка
 * «Сохранить» означала бы два запроса, из которых второй может отказать после
 * успешного первого.
 *
 * «Не сохранено» считается сравнением с последним ответом сервера, а не
 * флагом: флаг расходится с правдой в ту же секунду, когда правку отменили
 * руками.
 */

type Props = {
  settings: AppVersionSettings;
  onSaved: (settings: AppVersionSettings) => void;
};

export function PlatformForm({ settings, onSaved }: Props) {
  const toast = useToast();
  const confirm = useConfirm();
  const phone = usePhone();
  const formRef = useRef<HTMLFormElement>(null);

  const platform: Platform = settings.platform;
  const name = PLATFORM_NAMES[platform];

  const [latest, setLatest] = useState("");
  const [notes, setNotes] = useState("");
  const [warnEnabled, setWarnEnabled] = useState(false);
  const [warn, setWarn] = useState("");
  const [blockEnabled, setBlockEnabled] = useState(false);
  const [block, setBlock] = useState("");
  const [fieldError, setFieldError] = useState<{ field: FieldName; message: string } | null>(
    null,
  );
  const [formError, setFormError] = useState("");
  const [saving, setSaving] = useState(false);

  /** Развернуть ответ сервера в поля. Он же «Отменить»: сохранённое состояние одно. */
  const reset = useCallback((from: AppVersionSettings) => {
    setLatest(from.latest_version ?? "");
    setNotes(from.release_notes ?? "");
    setWarnEnabled(Boolean(from.warn_below_version));
    setWarn(from.warn_below_version ?? "");
    setBlockEnabled(Boolean(from.block_below_version));
    setBlock(from.block_below_version ?? "");
    setFieldError(null);
    setFormError("");
  }, []);

  useEffect(() => {
    reset(settings);
  }, [reset, settings]);

  const form: AppVersionForm = useMemo(
    () => ({
      latest_version: normalize(latest),
      release_notes: normalize(notes),
      // Выключенный переключатель отправляет `null`: для сервера это снятие
      // порога, а не «поле не трогали».
      warn_below_version: warnEnabled ? normalize(warn) : null,
      block_below_version: blockEnabled ? normalize(block) : null,
    }),
    [block, blockEnabled, latest, notes, warn, warnEnabled],
  );

  const dirty = !sameForm(form, formOf(settings));
  // Пока идёт сохранение, уход не спрашивает: ответ сервера сам сбросит
  // «не сохранено», а вопрос в этот момент был бы ложным.
  useUnsavedGuard(dirty && !saving);

  const submit = useCallback(
    async (event: React.FormEvent) => {
      event.preventDefault();
      setFormError("");

      const invalid = validate(form, warnEnabled, blockEnabled);
      setFieldError(invalid);
      if (invalid) return;

      // Спрашиваем только про новую блокировку: она выключает приложение у
      // людей, и это единственное здесь необратимое для них действие.
      if (form.block_below_version && form.block_below_version !== settings.block_below_version) {
        const ok = await confirm({
          title: `Отключить старые версии ${name}?`,
          message:
            `Версии ниже ${form.block_below_version} будут заблокированы. ` +
            "Пользователи не смогут продолжить работу без обновления.",
          confirmLabel: "Включить блокировку",
          danger: true,
          icon: "warning",
        });
        if (!ok) return;
      }

      setSaving(true);
      try {
        onSaved(await saveSettings(platform, form));
        toast(`Настройки ${name} сохранены.`);
      } catch (e) {
        const message = e instanceof Error ? e.message : "Не удалось сохранить настройки.";
        setFormError(message);
        toast(message, "error");
      } finally {
        setSaving(false);
      }
    },
    [blockEnabled, confirm, form, name, onSaved, platform, settings.block_below_version, toast, warnEnabled],
  );

  const errorFor = (field: FieldName) =>
    fieldError?.field === field ? fieldError.message : "";

  return (
    // Обёртка нужна телефону: липкая полоса сохранения стоит рядом с формой,
    // а не внутри — карточка режет всё лишнее (`overflow-hidden`), и липкость
    // внутри неё не работала бы. Обёртка же и держит полосу: та уезжает
    // вместе со своей формой, а не висит над следующей.
    <div>
      <form
        ref={formRef}
        onSubmit={submit}
        noValidate
        className="overflow-hidden rounded-2xl border border-neutral-border bg-white shadow-sm"
      >
        <div className="flex items-start justify-between gap-4 border-b border-neutral-border px-5 py-5 sm:px-6">
          <div className="flex items-center gap-3">
            <div
              className={`flex size-11 shrink-0 items-center justify-center rounded-xl ${
                platform === "ios" ? "bg-violet-50 text-violet-600" : "bg-emerald-50 text-emerald-600"
              }`}
            >
              {/* У iOS в оригинале был инлайновый логотип Apple. Здесь он не
                  годится дважды: тела страниц кабинета рисуют значки шрифтом, а
                  в Material Symbols логотипа Apple нет вовсе. `smartphone`, а не
                  `phone_iphone`: сабсет шрифта собирается по именам, найденным в
                  исходниках, и незнакомое имя вышло бы на экран самим словом. */}
              <span className="material-symbols-outlined text-2xl">
                {platform === "ios" ? "smartphone" : "android"}
              </span>
            </div>
            <div>
              <h2 className="text-base font-bold text-neutral-text">{name}</h2>
              <p className="mt-0.5 text-xs text-neutral-text-secondary">
                Настройки применяются только к {name}
              </p>
            </div>
          </div>
          {dirty ? (
            <span className="rounded-full bg-amber-50 px-2.5 py-1 text-[11px] font-bold text-amber-700">
              Не сохранено
            </span>
          ) : null}
        </div>

        <div className="flex flex-col gap-6 p-5 sm:p-6">
          <section aria-labelledby={`${platform}-release-heading`}>
            <div className="mb-4">
              <h3 id={`${platform}-release-heading`} className="text-sm font-bold text-neutral-text">
                Новая версия
              </h3>
              <p className="mt-1 text-xs leading-5 text-neutral-text-secondary">
                Эту версию приложение предложит установить пользователям.
              </p>
            </div>

            <label
              htmlFor={`${platform}-latest-version`}
              className="text-sm font-semibold text-neutral-text"
            >
              Номер версии
            </label>
            <input
              id={`${platform}-latest-version`}
              type="text"
              inputMode="decimal"
              autoComplete="off"
              placeholder="Например, 2.4.0"
              value={latest}
              aria-invalid={errorFor("latest_version") ? true : undefined}
              onChange={(event) => {
                setLatest(event.target.value);
                setFieldError(null);
              }}
              className="mt-2 w-full rounded-xl border border-neutral-border bg-white px-4 py-3 text-sm font-bold text-neutral-text outline-none transition-colors focus:border-primary focus:ring-2 focus:ring-primary/20"
            />
            <p className="mt-1.5 text-xs text-neutral-text-secondary">Формат: X.Y.Z</p>
            <FieldError message={errorFor("latest_version")} />

            <div className="mt-4">
              <div className="flex items-center justify-between gap-3">
                <label
                  htmlFor={`${platform}-release-notes`}
                  className="text-sm font-semibold text-neutral-text"
                >
                  Что нового
                </label>
                <span className="text-xs text-neutral-text-secondary">
                  {notes.length} / {NOTES_LIMIT}
                </span>
              </div>
              <textarea
                id={`${platform}-release-notes`}
                rows={4}
                maxLength={NOTES_LIMIT}
                placeholder="Кратко опишите изменения в этой версии"
                value={notes}
                onChange={(event) => setNotes(event.target.value)}
                className="mt-2 w-full resize-y rounded-xl border border-neutral-border bg-white px-4 py-3 text-sm leading-5 text-neutral-text outline-none transition-colors focus:border-primary focus:ring-2 focus:ring-primary/20"
              />
            </div>
          </section>

          <div className="h-px bg-neutral-border" />

          <section aria-labelledby={`${platform}-support-heading`}>
            <div className="mb-4">
              <h3 id={`${platform}-support-heading`} className="text-sm font-bold text-neutral-text">
                Старые версии
              </h3>
              <p className="mt-1 text-xs leading-5 text-neutral-text-secondary">
                Пороги действуют только для версий строго ниже указанной.
              </p>
            </div>

            <div className="flex flex-col gap-3">
              <ThresholdBox
                tone="warn"
                icon="warning"
                title="Предупреждать"
                hint="Пользователь сможет продолжить работу."
                fieldLabel="Предупреждать версии ниже"
                placeholder="Например, 2.0.0"
                enabled={warnEnabled}
                onToggle={(next) => {
                  setWarnEnabled(next);
                  setFieldError(null);
                }}
                value={warn}
                onChange={(next) => {
                  setWarn(next);
                  setFieldError(null);
                }}
                error={errorFor("warn_below_version")}
                id={`${platform}-warn`}
              />
              <ThresholdBox
                tone="block"
                icon="block"
                title="Требовать обновление"
                hint="Доступ к приложению будет заблокирован."
                fieldLabel="Блокировать версии ниже"
                placeholder="Например, 1.8.0"
                enabled={blockEnabled}
                onToggle={(next) => {
                  setBlockEnabled(next);
                  setFieldError(null);
                }}
                value={block}
                onChange={(next) => {
                  setBlock(next);
                  setFieldError(null);
                }}
                error={errorFor("block_below_version")}
                id={`${platform}-block`}
              />
            </div>

            {formError ? (
              <p className="mt-3 text-sm font-medium text-error-text" role="alert">
                {formError}
              </p>
            ) : null}
          </section>

          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-neutral-border pt-5">
            <p className="text-xs text-neutral-text-secondary">
              {settings.updated_at
                ? `Обновлено ${formatMoscow(settings.updated_at)}`
                : "Изменений пока не было"}
            </p>
            {/* На телефоне кнопки живут в липкой полосе ниже: две формы в
                одном скролле, и кнопка в конце каждой означала бы прокрутку
                через всю форму после правки в её начале. */}
            {phone ? null : (
              <div className="flex items-center gap-2">
                {dirty ? (
                  <button
                    type="button"
                    disabled={saving}
                    onClick={() => reset(settings)}
                    className="inline-flex h-10 items-center justify-center rounded-lg border border-neutral-border px-4 text-sm font-semibold text-neutral-text-secondary transition-colors hover:bg-gray-50 disabled:opacity-50"
                  >
                    Отменить
                  </button>
                ) : null}
                <button
                  type="submit"
                  disabled={!dirty || saving}
                  className="inline-flex h-10 items-center justify-center gap-2 rounded-lg bg-primary px-5 text-sm font-bold text-white shadow-sm transition-colors hover:bg-primary-dark disabled:pointer-events-none disabled:opacity-50"
                >
                  <span className="material-symbols-outlined text-lg">save</span>
                  {saving ? "Сохраняем" : "Сохранить"}
                </button>
              </div>
            )}
          </div>
        </div>
      </form>
      {phone ? (
        <SaveBar
          dirty={dirty}
          saving={saving}
          // `requestSubmit`, а не вызов обработчика напрямую: полоса стоит
          // вне формы, а проверка и вопрос про блокировку живут в submit.
          onSave={() => formRef.current?.requestSubmit()}
          onCancel={() => reset(settings)}
        />
      ) : null}
    </div>
  );
}

function FieldError({ message }: { message: string }) {
  if (!message) return null;
  return (
    <p className="mt-1.5 text-xs font-medium text-error-text" role="alert">
      {message}
    </p>
  );
}

/**
 * Порог с переключателем. Поле версии показывается только включённым: выключенный
 * порог отправляет `null`, и оставленное на экране число обещало бы обратное.
 */
function ThresholdBox({
  tone,
  icon,
  title,
  hint,
  fieldLabel,
  placeholder,
  enabled,
  onToggle,
  value,
  onChange,
  error,
  id,
}: {
  tone: "warn" | "block";
  icon: string;
  title: string;
  hint: string;
  fieldLabel: string;
  placeholder: string;
  enabled: boolean;
  onToggle: (next: boolean) => void;
  value: string;
  onChange: (next: string) => void;
  error: string;
  id: string;
}) {
  const warn = tone === "warn";
  return (
    <div
      className={`rounded-xl border p-4 ${
        warn ? "border-amber-100 bg-amber-50/60" : "border-red-100 bg-red-50/60"
      }`}
    >
      {/* Строка целиком — цель нажатия, не только тумблер 44×24: по нему на
          телефоне промахиваются через раз. */}
      <label
        htmlFor={`${id}-enabled`}
        className="flex min-h-11 cursor-pointer items-start justify-between gap-4"
      >
        <span className="flex gap-3">
          <span
            className={`material-symbols-outlined mt-0.5 text-xl ${
              warn ? "text-amber-600" : "text-error-text"
            }`}
          >
            {icon}
          </span>
          <span>
            <span className="text-sm font-bold text-neutral-text">{title}</span>
            <span className="mt-0.5 block text-xs leading-5 text-neutral-text-secondary">
              {hint}
            </span>
          </span>
        </span>
        {/* `relative` обязателен: скрытый флажок позиционирован абсолютно, и без
            своего родителя он ложился бы относительно оболочки кабинета — вне
            прокрутки `<main>`, — а фокус на нём утаскивал бы оболочку вверх. */}
        <span className="relative inline-flex h-11 shrink-0 items-center">
          <input
            id={`${id}-enabled`}
            type="checkbox"
            role="switch"
            checked={enabled}
            onChange={(event) => onToggle(event.target.checked)}
            className="peer sr-only"
          />
          <span
            className={`relative block h-6 w-11 rounded-full bg-gray-200 transition-colors after:absolute after:left-0.5 after:top-0.5 after:size-5 after:rounded-full after:bg-white after:shadow-sm after:transition-transform after:content-[''] peer-checked:after:translate-x-5 peer-focus-visible:ring-2 peer-focus-visible:ring-primary/25 ${
              warn ? "peer-checked:bg-amber-500" : "peer-checked:bg-red-600"
            }`}
          />
        </span>
      </label>

      {enabled ? (
        <div className="mt-3">
          <label htmlFor={`${id}-version`} className="text-xs font-semibold text-neutral-text">
            {fieldLabel}
          </label>
          <input
            id={`${id}-version`}
            type="text"
            inputMode="decimal"
            autoComplete="off"
            placeholder={placeholder}
            value={value}
            aria-invalid={error ? true : undefined}
            onChange={(event) => onChange(event.target.value)}
            className={`mt-1.5 w-full rounded-lg border bg-white px-3 py-2.5 text-sm font-bold text-neutral-text outline-none transition-colors focus:ring-2 ${
              warn
                ? "border-amber-200 focus:border-amber-500 focus:ring-amber-500/20"
                : "border-red-200 focus:border-red-500 focus:ring-red-500/20"
            }`}
          />
          <FieldError message={error} />
        </div>
      ) : null}
    </div>
  );
}
