import { readFileSync } from "node:fs";

import { CAP_BASE_URL } from "./env";

/**
 * Адрес challenge-эндпоинта капчи для формы входа.
 *
 * Повторяет `CAP_ENDPOINT` из services/frontend/globals.py, включая чтение
 * ключа из файла: в проде он приезжает docker-секретом
 * (`CAP_SITE_KEY_FILE=/run/secrets/cap_site_key`), а не переменной.
 *
 * Ключ сайта не тайна — он и так уезжает в HTML, потому что cap-widget обязан
 * знать, куда стучаться. Тайной остаётся то, что лежит рядом на стороне cap.
 * Но читать файл из клиентского бандла нельзя, поэтому модуль серверный.
 *
 * Пустая строка = капчи на форме нет. В проде это ошибка конфигурации, однако
 * ронять из-за неё рендер входа нельзя: без формы человек не войдёт вообще, а
 * без капчи войдёт — и защиту от перебора всё равно держит api-server.
 */
export function capEndpoint(): string {
  const key = readSiteKey();
  return key ? `${CAP_BASE_URL}/${key}/` : "";
}

function readSiteKey(): string {
  const path = process.env.CAP_SITE_KEY_FILE;
  if (path) {
    try {
      return readFileSync(path, "utf8").trim();
    } catch {
      // Файла нет или он недоступен — падаем на переменную ниже.
    }
  }
  return (process.env.CAP_SITE_KEY ?? "").trim();
}
