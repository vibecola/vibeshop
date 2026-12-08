#!/usr/bin/env node
/**
 * IndexNow: сообщить Яндексу и Bing, что адреса сайта появились или изменились.
 *
 *   node scripts/indexnow.mjs --sitemap              # все адреса из sitemap.xml
 *   node scripts/indexnow.mjs URL [URL...]           # перечисленные адреса
 *   node scripts/indexnow.mjs --file urls.txt        # по адресу в строке
 *   ... --dry-run                                    # только показать, что ушло бы
 *
 * Ключ — `public/<ключ>.txt`: поисковик скачивает его с сайта и так убеждается,
 * что адреса шлёт владелец. Ключ публичный по устройству протокола, секрета в
 * нём нет; сменить — значит положить новый файл и поправить `KEY` ниже.
 *
 * **Это уведомление, а не переобход.** Поисковик ставит адреса в обычную
 * очередь и сам решает, когда их забрать; Google протокол не поддерживает
 * вовсе. Слать стоит только то, что правда изменилось: новые и переименованные
 * товары после импорта, новые статьи. Ежедневная рассылка всей карты сайта —
 * верный способ приучить поисковик игнорировать наши уведомления.
 *
 * Один запрос — до 10 000 адресов (предел протокола), и все они должны
 * лежать на том же хосте, что и ключ.
 */

import { readFileSync } from "node:fs";

const HOST = "erablaga.ru";
const KEY = "a11b755eb15f5fd6e6d7ad53f49dee9c";
const KEY_LOCATION = `https://${HOST}/${KEY}.txt`;
const BATCH = 10_000;
/**
 * Яндекс и Bing принимают сами и пересылают адреса остальным участникам
 * протокола. Шлём в оба: так Яндекс не зависит от того, дошла ли пересылка.
 */
const ENDPOINTS = ["https://yandex.com/indexnow", "https://www.bing.com/indexnow"];

async function sitemapUrls() {
  const response = await fetch(`https://${HOST}/sitemap.xml`, { signal: AbortSignal.timeout(120_000) });
  if (!response.ok) throw new Error(`sitemap.xml: HTTP ${response.status}`);
  const xml = await response.text();
  return [...xml.matchAll(/<loc>([^<]+)<\/loc>/g)].map((m) => m[1].trim());
}

async function collect(args) {
  if (args.includes("--sitemap")) return sitemapUrls();
  const file = args.indexOf("--file");
  if (file !== -1) {
    return readFileSync(args[file + 1], "utf8")
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter((line) => line && !line.startsWith("#"));
  }
  return args.filter((arg) => !arg.startsWith("--"));
}

async function checkKey() {
  const response = await fetch(KEY_LOCATION, { signal: AbortSignal.timeout(15_000) });
  const body = response.ok ? (await response.text()).trim() : "";
  if (body !== KEY) {
    throw new Error(`${KEY_LOCATION} не отдаёт ключ (HTTP ${response.status}) — выкачен ли файл?`);
  }
}

async function submit(endpoint, urlList) {
  const response = await fetch(endpoint, {
    method: "POST",
    headers: { "Content-Type": "application/json; charset=utf-8" },
    body: JSON.stringify({ host: HOST, key: KEY, keyLocation: KEY_LOCATION, urlList }),
    signal: AbortSignal.timeout(60_000),
  });
  const text = await response.text().catch(() => "");
  return `${response.status}${text ? ` ${text.slice(0, 200)}` : ""}`;
}

const args = process.argv.slice(2);
const dryRun = args.includes("--dry-run");
const all = await collect(args);
const urls = [...new Set(all)].filter((url) => {
  try {
    return new URL(url).host === HOST;
  } catch {
    return false;
  }
});
const skipped = all.length - urls.length;
console.log(`адресов: ${urls.length}${skipped ? ` (отброшено чужих/битых и повторов: ${skipped})` : ""}`);
if (!urls.length) process.exit(1);

if (dryRun) {
  console.log(urls.slice(0, 10).join("\n"));
  if (urls.length > 10) console.log(`… и ещё ${urls.length - 10}`);
  process.exit(0);
}

await checkKey();
let failed = false;
for (let start = 0; start < urls.length; start += BATCH) {
  const batch = urls.slice(start, start + BATCH);
  for (const endpoint of ENDPOINTS) {
    const status = await submit(endpoint, batch);
    // 200 — принято, 202 — принято, ключ ещё проверяется. Остальное — отказ.
    const ok = status.startsWith("200") || status.startsWith("202");
    failed ||= !ok;
    console.log(`${ok ? "ok " : "ERR"} ${endpoint} [${start + 1}–${start + batch.length}]: ${status}`);
  }
}
process.exit(failed ? 1 : 0);
