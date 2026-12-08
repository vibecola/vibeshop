"use client";

import { useCallback, useEffect, useState } from "react";

import {
  PROMPT_EVENT,
  PROMPT_SLOT,
  detectInstallTarget,
  readInstallEnvironment,
  readInstalledOnDevice,
  type InstallPromptEvent,
  type InstallTarget,
} from "@/lib/pwa-install";

type PromptWindow = Window & { [PROMPT_SLOT]?: InstallPromptEvent | null };

/**
 * Что это за устройство и как на него ставится кабинет.
 *
 * До эффекта ответа нет (`null`): User-Agent и класс `pwa-standalone` известны
 * только в браузере, а первый кадр обязан совпасть с серверным. Те, кто рисует
 * по этому ответу, до него показывают нейтральное состояние, а не чужую
 * инструкцию.
 */
export function usePwaInstall() {
  const [target, setTarget] = useState<InstallTarget | null>(null);
  /** Установка состоялась при нас: браузер прислал `appinstalled`. */
  const [justInstalled, setJustInstalled] = useState(false);

  useEffect(() => {
    let installedOnDevice = false;
    let alive = true;
    const sync = () => {
      setTarget(detectInstallTarget(readInstallEnvironment(installedOnDevice)));
      setJustInstalled(document.documentElement.classList.contains("pwa-installed"));
    };
    sync();
    // Ответ «уже установлено» приходит позже первого кадра: до него шторка
    // показывает то же, что показала бы без него.
    void readInstalledOnDevice().then((installed) => {
      if (!alive || !installed) return;
      installedOnDevice = true;
      sync();
    });
    // Событие от браузера может прийти и после нас: страница уже открыта, а
    // проверка манифеста ещё идёт.
    window.addEventListener(PROMPT_EVENT, sync);
    return () => {
      alive = false;
      window.removeEventListener(PROMPT_EVENT, sync);
    };
  }, []);

  /**
   * Показать системное окно. `null` — показать нечего: события нет или оно уже
   * израсходовано (браузер разрешает один `prompt()` на событие).
   */
  const prompt = useCallback(async (): Promise<"accepted" | "dismissed" | null> => {
    const holder = window as PromptWindow;
    const event = holder[PROMPT_SLOT];
    if (!event) return null;
    try {
      await event.prompt();
      const choice = await event.userChoice;
      return choice.outcome;
    } catch {
      return null;
    } finally {
      holder[PROMPT_SLOT] = null;
      window.dispatchEvent(new Event(PROMPT_EVENT));
    }
  }, []);

  return { target, justInstalled, prompt };
}
