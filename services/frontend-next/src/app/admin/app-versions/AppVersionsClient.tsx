"use client";

import { useCallback, useEffect, useState } from "react";

import {
  fetchSettings,
  PLATFORMS,
  type AppVersionSettings,
  type Platform,
} from "@/lib/admin-app-versions";

import { PlatformForm } from "./PlatformForm";

/**
 * Версии приложения — две независимые формы, iOS и Android.
 *
 * Загрузка одна на обе: ручка отдаёт список из двух строк, и два запроса
 * подряд означали бы экран, наполовину загруженный и наполовину нет.
 * Сохранение при этом раздельное — см. `PlatformForm`.
 */

type State = "loading" | "ready" | "error";

export function AppVersionsClient() {
  const [state, setState] = useState<State>("loading");
  const [settings, setSettings] = useState<Record<Platform, AppVersionSettings> | null>(null);

  const load = useCallback(async () => {
    setState("loading");
    try {
      setSettings(await fetchSettings());
      setState("ready");
    } catch {
      setState("error");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const onSaved = useCallback((saved: AppVersionSettings) => {
    setSettings((prev) => (prev ? { ...prev, [saved.platform]: saved } : prev));
  }, []);

  return (
    <div className="flex max-w-6xl flex-col gap-5">
      <section className="rounded-2xl border border-blue-100 bg-blue-50/70 px-5 py-4">
        <div className="flex items-start gap-3">
          <span className="material-symbols-outlined mt-0.5 text-[22px] text-primary">info</span>
          <div>
            <h2 className="text-sm font-bold text-neutral-text">Как применяются ограничения</h2>
            <p className="mt-1 text-sm leading-5 text-neutral-text-secondary">
              Версии ниже порога предупреждения продолжат работать. Версии ниже порога
              блокировки не смогут пользоваться приложением до обновления.
            </p>
          </div>
        </div>
      </section>

      {state === "loading" ? (
        <div className="grid gap-5 lg:grid-cols-2" aria-live="polite">
          {PLATFORMS.map((platform) => (
            <div
              key={platform}
              className="animate-pulse rounded-2xl border border-neutral-border bg-white p-6 shadow-sm"
            >
              <div className="mb-6 flex items-center gap-3">
                <div className="size-11 rounded-xl bg-gray-200" />
                <div className="flex flex-col gap-2">
                  <div className="h-4 w-24 rounded bg-gray-200" />
                  <div className="h-3 w-36 rounded bg-gray-100" />
                </div>
              </div>
              <div className="flex flex-col gap-4">
                <div className="h-16 rounded-xl bg-gray-100" />
                <div className="h-28 rounded-xl bg-gray-100" />
                <div className="h-24 rounded-xl bg-gray-100" />
              </div>
            </div>
          ))}
        </div>
      ) : null}

      {state === "error" ? (
        <div
          className="rounded-2xl border border-red-100 bg-white px-6 py-10 text-center shadow-sm"
          role="alert"
        >
          <span className="material-symbols-outlined text-[36px] text-error-text">cloud_off</span>
          <h2 className="mt-3 text-base font-bold text-neutral-text">
            Не удалось загрузить настройки
          </h2>
          <p className="mt-1 text-sm text-neutral-text-secondary">
            Проверьте соединение и попробуйте ещё раз.
          </p>
          <button
            type="button"
            onClick={() => void load()}
            className="mt-4 inline-flex h-10 items-center justify-center rounded-lg bg-primary px-5 text-sm font-bold text-white transition-colors hover:bg-primary-dark"
          >
            Повторить
          </button>
        </div>
      ) : null}

      {state === "ready" && settings ? (
        <div className="grid items-start gap-5 lg:grid-cols-2">
          {PLATFORMS.map((platform) => (
            <PlatformForm key={platform} settings={settings[platform]} onSaved={onSaved} />
          ))}
        </div>
      ) : null}
    </div>
  );
}
