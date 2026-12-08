import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

import { visitorIp } from "../src/lib/visitor-ip.ts";

/**
 * Трекер Umami: события и идентификация не могут снова пропасть молча.
 *
 * Зачем это герметично. Поломка, ради которой тест заведён, не видна ни на
 * экране, ни в консоли, ни в отчёте о просмотрах: тег трекера носил
 * `id="umami"`, браузер отдавал этот элемент как `window.umami`, трекер считал
 * имя занятым и своего API не ставил. Просмотры шли как шли, а `track` и
 * `identify` выходили на проверке «это функция?». Одиннадцать дней без единого
 * события никто не заметил: заметить было нечем.
 *
 * Сторожатся четыре вещи, и все держатся на нескольких файлах сразу:
 *   • ни у одного элемента нет id, совпадающего с глобалом трекера;
 *   • мимо `lib/umami.ts` к `window.umami` никто не ходит: там очередь ранних
 *     вызовов и проверка, что это правда трекер;
 *   • оба тега трекера ограничены хостом сайта: локальная сборка с боевым
 *     website id иначе пишет в боевую статистику;
 *   • `distinctId` не называет никто: он разрывает сессию на входе, и воронка
 *     от регистрации до первого товара обрывается (разбор в `lib/umami.ts`).
 */

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const SRC = join(ROOT, "src");

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) walk(full, out);
    else if (/\.tsx?$/.test(name)) out.push(full);
  }
  return out;
}

/** Комментарии убираются: поломку с id они описывают дословно. */
function code(path) {
  return readFileSync(path, "utf8")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/(^|[^:])\/\/.*$/gm, "$1");
}

const files = walk(SRC);
const rel = (path) => relative(ROOT, path).replaceAll("\\", "/");

test("ни один элемент не занимает имя window.umami своим id", () => {
  const offenders = files.filter((path) => /\bid=(["'`]|\{["'`])umami["'`]/.test(code(path)));
  assert.deepEqual(offenders.map(rel), []);
});

test("к window.umami ходят только через lib/umami.ts", () => {
  const offenders = files
    .filter((path) => rel(path) !== "src/lib/umami.ts")
    .filter((path) => /\bwindow\.umami\b|\bumami\.(track|identify)\(/.test(code(path)));
  assert.deepEqual(offenders.map(rel), []);
});

test("оба тега трекера шлют события только с хоста сайта", () => {
  for (const name of ["TrackerScripts.tsx", "PublicRuntime.tsx"]) {
    const source = code(join(SRC, "components", "site", name));
    assert.match(source, /data-domains=\{UMAMI_TRACKED_HOST\}/, name);
  }
});

test("рекордера нет в админке, а адрес его знают только два тега", () => {
  // Карты нажатий собираются с публичных страниц и кабинетов. Админка в них
  // не нужна: её экраны видит только команда, а пишет она поверх чужих данных.
  const tags = ["src/lib/env.ts", "src/components/site/PublicRuntime.tsx", "src/components/site/TrackerScripts.tsx"];
  const offenders = files
    .filter((path) => !tags.includes(rel(path)))
    .filter((path) => /UMAMI_RECORDER_URL|recorder\.js/.test(code(path)));
  assert.deepEqual(offenders.map(rel), []);

  // В кабинетном теге рекордер выключен, пока оболочка не попросит сама.
  assert.match(code(join(SRC, "components", "site", "TrackerScripts.tsx")), /recorder = false/);
  const admin = files.filter((path) => rel(path).startsWith("src/components/admin/") || rel(path).startsWith("src/app/admin/"));
  assert.deepEqual(admin.filter((path) => /<TrackerScripts\s+recorder/.test(code(path))).map(rel), []);
});

test("серверное событие несёт адрес посетителя из X-Real-IP, а не из начала X-Forwarded-For", () => {
  const headers = new Headers({
    "x-real-ip": "95.24.10.7",
    "x-forwarded-for": "8.8.8.8, 95.24.10.7",
  });
  assert.equal(visitorIp(headers), "95.24.10.7");
  assert.equal(visitorIp(new Headers({ "x-real-ip": " 2a00:1450::1 " })), "2a00:1450::1");
});

test("без X-Real-IP или с мусором в нём адреса нет, и Umami определяет его как раньше", () => {
  assert.equal(visitorIp(new Headers({ "x-forwarded-for": "95.24.10.7" })), undefined);
  assert.equal(visitorIp(new Headers({ "x-real-ip": "unknown" })), undefined);
  assert.equal(visitorIp(new Headers({ "x-real-ip": "" })), undefined);
});

test("событие «Скачать» кладёт адрес посетителя в тело", () => {
  const source = code(join(SRC, "lib", "appstore.ts"));
  assert.match(source, /const ip = visitorIp\(request\.headers\)/);
  assert.match(source, /\.\.\.\(ip \? \{ ip \} : \{\}\)/);
});

test("distinctId трекеру не передаёт никто", () => {
  // Единственный способ его назвать — строка первым аргументом `identify`.
  const lib = code(join(SRC, "lib", "umami.ts"));
  assert.doesNotMatch(lib, /identify\?\.\(\s*["'`\w]+\s*,/);
  assert.match(lib, /identify\?: \(data: Record<string, unknown>\) => void/);
});
