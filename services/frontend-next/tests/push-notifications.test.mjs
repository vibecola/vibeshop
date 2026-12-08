import assert from "node:assert/strict";
import test from "node:test";

import {
  applicationServerKey,
  enabledSince,
  isIosDevice,
  lastDelivery,
  pushSupport,
  sameKey,
  supportMessage,
} from "../src/lib/push-notifications.ts";

const IPHONE =
  "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1";
const MAC_SAFARI =
  "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Safari/605.1.15";
const ANDROID =
  "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Mobile Safari/537.36";

const capable = {
  userAgent: ANDROID,
  maxTouchPoints: 0,
  standalone: false,
  hasPushManager: true,
  hasServiceWorker: true,
  hasNotification: true,
  permission: "default",
};

test("iPhone во вкладке просят добавить сайт на экран «Домой»", () => {
  const env = { ...capable, userAgent: IPHONE, maxTouchPoints: 5, hasPushManager: false };
  assert.deepEqual(pushSupport(env), { kind: "ios-install" });
});

test("iPad, представившийся Mac, узнаётся по сенсорному экрану", () => {
  assert.equal(isIosDevice(MAC_SAFARI, 5), true);
  assert.equal(isIosDevice(MAC_SAFARI, 0), false);
  assert.deepEqual(pushSupport({ ...capable, userAgent: MAC_SAFARI, maxTouchPoints: 5 }), { kind: "ios-install" });
});

test("сайт на экране «Домой» старой iOS просит обновить систему", () => {
  const env = { ...capable, userAgent: IPHONE, maxTouchPoints: 5, standalone: true, hasPushManager: false };
  assert.deepEqual(pushSupport(env), { kind: "ios-update" });
});

test("сайт на экране «Домой» свежей iOS готов", () => {
  assert.deepEqual(pushSupport({ ...capable, userAgent: IPHONE, maxTouchPoints: 5, standalone: true }), {
    kind: "ready",
  });
});

test("Android и Mac во вкладке готовы без объяснений", () => {
  assert.deepEqual(pushSupport(capable), { kind: "ready" });
  assert.deepEqual(pushSupport({ ...capable, userAgent: MAC_SAFARI }), { kind: "ready" });
});

test("без PushManager вне iOS уведомления не поддерживаются", () => {
  assert.deepEqual(pushSupport({ ...capable, hasPushManager: false }), { kind: "unsupported" });
});

test("запрет разрешения различает iOS и остальных", () => {
  assert.deepEqual(pushSupport({ ...capable, permission: "denied" }), { kind: "denied", ios: false });
  const ios = { ...capable, userAgent: IPHONE, maxTouchPoints: 5, standalone: true, permission: "denied" };
  assert.deepEqual(pushSupport(ios), { kind: "denied", ios: true });
});

test("объяснения есть у каждого отказа и написаны без тире и технических слов", () => {
  assert.equal(supportMessage({ kind: "ready" }), null);
  const refusals = [
    { kind: "ios-install" },
    { kind: "ios-update" },
    { kind: "unsupported" },
    { kind: "denied", ios: true },
    { kind: "denied", ios: false },
  ];
  for (const support of refusals) {
    const message = supportMessage(support);
    assert.ok(message, `нет текста для ${JSON.stringify(support)}`);
    assert.doesNotMatch(message, /—|PWA|push|standalone|браузер/i, message);
  }
});

test("ключ сервера раскладывается в те же байты и сравнивается с ключом подписки", () => {
  const bytes = new Uint8Array(65).map((_, index) => (index === 0 ? 4 : index));
  const encoded = Buffer.from(bytes).toString("base64url");

  const decoded = applicationServerKey(encoded);
  assert.deepEqual([...decoded], [...bytes]);

  assert.equal(sameKey(bytes.buffer, decoded), true);
  const other = new Uint8Array(bytes);
  other[10] = 0;
  assert.equal(sameKey(other.buffer, decoded), false);
  assert.equal(sameKey(null, decoded), false);
});

test("даты устройства — по Москве", () => {
  assert.equal(enabledSince("2026-09-15T10:00:00Z"), "Включено 15 сентября");
  assert.equal(lastDelivery(null), "Уведомлений ещё не было");
  assert.equal(lastDelivery("2026-09-15T11:05:00Z"), "Последнее уведомление: 15 сентября, 14:05");
});
