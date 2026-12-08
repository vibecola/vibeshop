import assert from "node:assert/strict";
import test from "node:test";

import {
  GUIDES,
  detectInstallTarget,
  guideChoices,
  installSubtitle,
  isIos,
} from "../src/lib/pwa-install.ts";
import { isIosDevice } from "../src/lib/push-notifications.ts";

const IOS = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko)";
const UA = {
  safari26: `${IOS} Version/26.0 Mobile/15E148 Safari/604.1`,
  safari17: `${IOS} Version/17.5 Mobile/15E148 Safari/604.1`,
  chromeIos: `${IOS} CriOS/128.0.6613.98 Mobile/15E148 Safari/604.1`,
  firefoxIos: `${IOS} FxiOS/130.0 Mobile/15E148 Safari/605.1.15`,
  operaIos: `${IOS} Version/18.0 Mobile/15E148 Safari/604.1 OPT/5.0.0`,
  yandexIos: `${IOS} Version/18.0 YaBrowser/24.7.5.467.10 SA/3 Mobile/15E148 Safari/604.1`,
  edgeIos: `${IOS} Version/18.0 EdgiOS/128.0.2739.60 Mobile/15E148 Safari/604.1`,
  webviewIos: `${IOS} Mobile/15E148`,
  ipad: "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Safari/605.1.15",
  macSafari17:
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Safari/605.1.15",
  macSafari16:
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 Safari/605.1.15",
  chromeAndroid:
    "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Mobile Safari/537.36",
  samsung:
    "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) SamsungBrowser/26.0 Chrome/122.0.0.0 Mobile Safari/537.36",
  yandexAndroid:
    "Mozilla/5.0 (Linux; arm_64; Android 14; SM-A546E) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 YaBrowser/24.7.3.82.00 SA/3 Mobile Safari/537.36",
  firefoxAndroid: "Mozilla/5.0 (Android 14; Mobile; rv:130.0) Gecko/130.0 Firefox/130.0",
  webviewAndroid:
    "Mozilla/5.0 (Linux; Android 14; Pixel 8 Build/UQ1A; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/128.0.0.0 Mobile Safari/537.36",
  telegramAndroid:
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Mobile Safari/537.36 Telegram-Android/11.2.0",
  chromeWindows:
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
  yandexWindows:
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 YaBrowser/24.7.0.0 Safari/537.36",
  firefoxWindows: "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:130.0) Gecko/20100101 Firefox/130.0",
};

function detect(userAgent, extra = {}) {
  const phone = /iPhone|Android/.test(userAgent);
  return detectInstallTarget({
    userAgent,
    maxTouchPoints: phone ? 5 : 0,
    standalone: false,
    canPrompt: false,
    installedOnDevice: false,
    ...extra,
  });
}

test("браузеры на iPhone получают каждый свою инструкцию", () => {
  assert.equal(detect(UA.safari26).guide, "ios-safari");
  assert.equal(detect(UA.safari17).guide, "ios-safari-legacy");
  assert.equal(detect(UA.chromeIos).guide, "ios-chrome");
  assert.equal(detect(UA.firefoxIos).guide, "ios-firefox");
  assert.equal(detect(UA.operaIos).guide, "ios-opera");
  assert.equal(detect(UA.yandexIos).guide, "ios-yandex");
  for (const ua of [UA.safari26, UA.chromeIos, UA.yandexIos]) {
    assert.deepEqual({ os: detect(ua).os, kind: detect(ua).kind }, { os: "ios", kind: "guide" });
  }
});

test("незнакомый браузер на iPhone и iPad получают общие шаги без слов про стороны экрана", () => {
  assert.equal(detect(UA.edgeIos).guide, "ios-other");
  assert.equal(detect(UA.ipad, { maxTouchPoints: 5 }).guide, "ios-other");
  assert.equal(GUIDES["ios-other"].anchor, null);
  for (const step of GUIDES["ios-other"].steps) {
    assert.doesNotMatch(step.text, /слева|внизу|нижней/, step.text);
  }
});

test("окно внутри приложения отправляют во внешний браузер", () => {
  assert.equal(detect(UA.webviewIos).guide, "in-app");
  assert.equal(detect(UA.webviewAndroid).guide, "in-app");
  assert.equal(detect(UA.telegramAndroid).guide, "in-app");
  assert.equal(GUIDES["in-app"].mode, "open-in-browser");
});

test("Android: шаги через меню только у Firefox, остальным хватает окна браузера", () => {
  assert.equal(detect(UA.firefoxAndroid).guide, "android-firefox");
  assert.equal(GUIDES["android-firefox"].mode, "steps");
  // Chrome, Samsung и Яндекс ставят своим окном. Шагов для них нет намеренно:
  // без окна человек чаще всего уже установил кабинет, и инструкция «как
  // установить» ему не нужна, а для Samsung она ещё и была неверной.
  for (const ua of [UA.chromeAndroid, UA.samsung, UA.yandexAndroid]) {
    assert.equal(detect(ua).guide, "android-chromium");
  }
  assert.equal(GUIDES["android-chromium"].mode, "prompt-only");
  assert.equal(GUIDES["android-chromium"].steps.length, 0);
});

test("установленному на устройство, но открытому во вкладке, не предлагают ставить заново", () => {
  assert.equal(detect(UA.chromeAndroid, { installedOnDevice: true }).kind, "installed");
  assert.equal(detect(UA.samsung, { installedOnDevice: true, canPrompt: true }).kind, "installed");
  assert.equal(detect(UA.chromeAndroid).kind, "guide");
});

test("компьютер: Chromium, Safari с Dock и те, кто ставить не умеет", () => {
  assert.equal(detect(UA.chromeWindows).guide, "desktop-chromium");
  assert.equal(detect(UA.yandexWindows).guide, "desktop-chromium");
  assert.equal(detect(UA.macSafari17).guide, "desktop-safari");
  assert.equal(detect(UA.macSafari16).guide, "unsupported");
  assert.equal(detect(UA.firefoxWindows).guide, "unsupported");
  assert.equal(detect(UA.chromeWindows).os, "desktop");
});

test("системное окно установки важнее шагов, а установленному не предлагают ничего", () => {
  assert.equal(detect(UA.chromeAndroid, { canPrompt: true }).kind, "prompt");
  assert.equal(detect(UA.samsung, { canPrompt: true }).kind, "prompt");
  assert.equal(detect(UA.chromeWindows, { canPrompt: true }).kind, "prompt");
  assert.equal(detect(UA.safari26, { standalone: true }).kind, "installed");
  assert.equal(detect(UA.chromeAndroid, { standalone: true, canPrompt: true }).kind, "installed");
});

test("iOS узнаётся так же, как в уведомлениях", () => {
  for (const ua of Object.values(UA)) {
    for (const touch of [0, 5]) {
      assert.equal(isIos(ua, touch), isIosDevice(ua, touch), `${touch}: ${ua}`);
    }
  }
});

test("после «Поделиться» у всех браузеров iPhone одни и те же три шага", () => {
  const tail = (id) => GUIDES[id].steps.slice(-3);
  const expected = tail("ios-safari");
  assert.match(expected[0].key.label, /Показать\nбольше/);
  for (const id of ["ios-chrome", "ios-firefox", "ios-opera", "ios-yandex", "ios-other"]) {
    assert.deepEqual(tail(id), expected, id);
  }
});

test("у каждой инструкции есть шаги и слова без тире и технических терминов", () => {
  for (const guide of Object.values(GUIDES)) {
    assert.equal(GUIDES[guide.id], guide);
    assert.ok(guide.name && guide.forName, guide.id);
    if (guide.mode === "unsupported" || guide.mode === "prompt-only") {
      assert.equal(guide.steps.length, 0);
      continue;
    }
    assert.ok(guide.steps.length >= 2, `${guide.id}: шагов меньше двух`);
    const texts = [guide.name, guide.forName, guide.note ?? "", ...guide.steps.map((step) => step.text)];
    for (const text of texts) {
      assert.doesNotMatch(text, /—|PWA|standalone|веб-приложени/i, `${guide.id}: ${text}`);
    }
  }
});

test("«Другой браузер» предлагает только инструкции своей системы", () => {
  for (const os of ["ios", "android", "desktop"]) {
    const choices = guideChoices(os);
    assert.equal(new Set(choices).size, choices.length);
    for (const id of choices) assert.ok(GUIDES[id], id);
    assert.ok(installSubtitle(os));
  }
  assert.ok(guideChoices("ios").every((id) => id.startsWith("ios-") || id === "in-app"));
  assert.ok(guideChoices("android").every((id) => id.startsWith("android-") || id === "in-app"));
  // Определённая инструкция обязана быть в списке, иначе галочке негде стоять.
  for (const ua of Object.values(UA)) {
    const target = detect(ua, { maxTouchPoints: ua === UA.ipad ? 5 : /iPhone|Android/.test(ua) ? 5 : 0 });
    assert.ok(guideChoices(target.os).includes(target.guide), `${target.os}: ${target.guide}`);
  }
});
