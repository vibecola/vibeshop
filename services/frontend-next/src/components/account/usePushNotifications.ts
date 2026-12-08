"use client";

import { useCallback, useEffect, useState } from "react";

import { authedFetch } from "@/lib/auth-client";
import { SERVICE_WORKER_URL } from "@/lib/offline-pages";
import {
  applicationServerKey,
  pushSupport,
  readPushEnvironment,
  sameKey,
  type PushSupport,
} from "@/lib/push-notifications";

/**
 * Уведомления о новых заказах на этом устройстве и список всех устройств
 * логина (NEC-456).
 *
 * Состояние «включено на этом устройстве» — не флаг с сервера, а совпадение:
 * у браузера есть подписка, и её адрес есть в списке устройств логина. Обе
 * половины нужны. Подписка без строки на сервере — это второй аккаунт в том
 * же браузере или отключение из списка на другом телефоне; строка без
 * подписки — очищенные данные браузера.
 */

export type PushPlatform = "ios" | "android" | "windows" | "macos" | "linux" | "other";

export type PushDevice = {
  id: number;
  endpoint: string;
  platform: PushPlatform;
  device: string;
  browser: string | null;
  created_at: string;
  last_success_at: string | null;
};

export type PushState =
  | { status: "loading" }
  | { status: "unavailable" }
  | {
      status: "ready";
      support: PushSupport;
      publicKey: string;
      devices: PushDevice[];
      currentEndpoint: string | null;
    };

export type ActionResult = { ok: true } | { ok: false; message: string };

const BASE = "/api/users/me/push-subscriptions";
const SAVE_FAILED = "Не удалось сохранить настройку";
const REMOVE_FAILED = "Не удалось отключить устройство";
const TEST_FAILED = "Не удалось отправить проверочное уведомление";
/**
 * Сколько ждать `serviceWorker.ready`, прежде чем сдаться.
 *
 * Это обещание не разрешается никогда, если установка воркера упала (в его
 * `install` — `cache.addAll(PRECACHE_URLS)`, и одного неудавшегося запроса
 * хватает), а без предела `busy` оставался бы включённым навсегда: тумблер
 * недоступен, тоста нет, и вернуть его может только перезагрузка страницы.
 */
const SERVICE_WORKER_READY_TIMEOUT_MS = 10_000;

type HighEntropyNavigator = Navigator & {
  userAgentData?: {
    getHighEntropyValues(hints: string[]): Promise<{ model?: string; platformVersion?: string }>;
  };
};

async function detail(response: Response | null, fallback: string): Promise<string> {
  if (!response) return fallback;
  try {
    const body = (await response.json()) as { detail?: unknown };
    return typeof body.detail === "string" ? body.detail : fallback;
  } catch {
    return fallback;
  }
}

async function browserSubscription(): Promise<PushSubscription | null> {
  const registration = await navigator.serviceWorker.getRegistration();
  return (await registration?.pushManager.getSubscription()) ?? null;
}

export function usePushNotifications() {
  const [state, setState] = useState<PushState>({ status: "loading" });
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let alive = true;
    (async () => {
      const keyResponse = await authedFetch(`${BASE}/key`);
      if (!keyResponse?.ok) throw new Error("key");
      const { public_key: publicKey } = (await keyResponse.json()) as { public_key: string };
      const listResponse = await authedFetch(BASE);
      if (!listResponse?.ok) throw new Error("list");
      const devices = (await listResponse.json()) as PushDevice[];
      const support = pushSupport(readPushEnvironment());
      const hasApi = support.kind === "ready" || support.kind === "denied";
      const subscription = hasApi ? await browserSubscription().catch(() => null) : null;
      if (!alive) return;
      setState({ status: "ready", support, publicKey, devices, currentEndpoint: subscription?.endpoint ?? null });
    })().catch(() => {
      if (alive) setState({ status: "unavailable" });
    });
    return () => {
      alive = false;
    };
  }, []);

  const thisDevice =
    state.status === "ready" && state.currentEndpoint
      ? (state.devices.find((device) => device.endpoint === state.currentEndpoint) ?? null)
      : null;

  const enable = useCallback(async (): Promise<ActionResult> => {
    if (state.status !== "ready") return { ok: false, message: SAVE_FAILED };
    setBusy(true);
    try {
      // Разрешение спрашивается первым действием после нажатия: iOS показывает
      // вопрос только в ответ на жест, и сетевой запрос перед ним этот жест
      // «съел» бы.
      const permission = await Notification.requestPermission();
      if (permission !== "granted") {
        setState({ ...state, support: pushSupport(readPushEnvironment()) });
        return { ok: false, message: "Уведомления не разрешены" };
      }

      await navigator.serviceWorker.register(SERVICE_WORKER_URL);
      let readyTimer: ReturnType<typeof setTimeout> | undefined;
      const readyTimeout = new Promise<never>((_, reject) => {
        readyTimer = setTimeout(
          () => reject(new Error("service worker не готов")),
          SERVICE_WORKER_READY_TIMEOUT_MS,
        );
      });
      const registration = await Promise.race([navigator.serviceWorker.ready, readyTimeout]);
      clearTimeout(readyTimer);
      const key = applicationServerKey(state.publicKey);
      let subscription = await registration.pushManager.getSubscription();
      if (subscription && !sameKey(subscription.options.applicationServerKey, key)) {
        // Ключи сервера сменили: старой подписке новые уведомления не дойдут,
        // а подписаться с другим ключом поверх неё браузер не даст.
        await subscription.unsubscribe();
        subscription = null;
      }
      subscription ??= await registration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: key,
      });

      const hints = await (navigator as HighEntropyNavigator).userAgentData
        ?.getHighEntropyValues(["model", "platformVersion"])
        .catch(() => undefined);
      const json = subscription.toJSON();
      const response = await authedFetch(BASE, {
        method: "PUT",
        json: {
          endpoint: subscription.endpoint,
          keys: json.keys,
          device_model: hints?.model || null,
          platform_version: hints?.platformVersion || null,
          is_touch: navigator.maxTouchPoints > 1,
        },
      });
      if (!response?.ok) return { ok: false, message: await detail(response, SAVE_FAILED) };

      const device = (await response.json()) as PushDevice;
      setState({
        ...state,
        currentEndpoint: subscription.endpoint,
        devices: [device, ...state.devices.filter((item) => item.id !== device.id)],
      });
      return { ok: true };
    } catch {
      return { ok: false, message: SAVE_FAILED };
    } finally {
      setBusy(false);
    }
  }, [state]);

  const removeDevice = useCallback(
    async (id: number): Promise<ActionResult> => {
      if (state.status !== "ready") return { ok: false, message: REMOVE_FAILED };
      setBusy(true);
      try {
        const response = await authedFetch(`${BASE}/${id}`, { method: "DELETE" });
        // 404 — устройство уже отключили с другого телефона: цель достигнута.
        if (!response?.ok && response?.status !== 404) {
          return { ok: false, message: await detail(response, REMOVE_FAILED) };
        }
        setState({ ...state, devices: state.devices.filter((device) => device.id !== id) });
        return { ok: true };
      } catch {
        return { ok: false, message: REMOVE_FAILED };
      } finally {
        setBusy(false);
      }
    },
    [state],
  );

  // Подписку в самом браузере не отменяем: ею может пользоваться второй
  // аккаунт в том же браузере. Сервер просто перестаёт слать на этот адрес.
  const disable = useCallback(async (): Promise<ActionResult> => {
    if (!thisDevice) return { ok: true };
    return removeDevice(thisDevice.id);
  }, [removeDevice, thisDevice]);

  const sendTest = useCallback(
    async (id: number): Promise<ActionResult> => {
      setBusy(true);
      try {
        const response = await authedFetch(`${BASE}/${id}/test`, { method: "POST" });
        if (response?.ok) return { ok: true };
        // 410 — сервер уже удалил мёртвую подписку: убрать её и с экрана.
        if (response?.status === 410 && state.status === "ready") {
          setState({ ...state, devices: state.devices.filter((device) => device.id !== id) });
        }
        return { ok: false, message: await detail(response, TEST_FAILED) };
      } catch {
        return { ok: false, message: TEST_FAILED };
      } finally {
        setBusy(false);
      }
    },
    [state],
  );

  return { state, busy, thisDevice, enable, disable, removeDevice, sendTest };
}
