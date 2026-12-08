/**
 * Локальный запуск продовой сборки — повторение стадии runner из Dockerfile.
 *
 * `next start` здесь не годится: сборка идёт с `output: "standalone"`, и Next
 * сам пишет об этом предупреждением. Прод запускает `node server.js` из
 * `.next/standalone`, а тот первым делом делает `chdir` в свою папку. Оттуда
 * не видно ни `public`, ни `.next/static` (standalone их не включает — в
 * образе они докладываются отдельным COPY), ни `.env.local`: файлы окружения
 * Next ищет в рабочем каталоге, а он уже другой.
 *
 * Отсюда обе половины скрипта: разложить статику рядом с сервером и передать
 * переменные окружения явно. Без второго `CAP_SITE_KEY` не доезжает,
 * `capEndpoint()` возвращает пустую строку, и форма входа рисуется без капчи —
 * молча, потому что пустой ключ там намеренно не роняет страницу.
 *
 * Порт по умолчанию 3002, а не 3000: на 3000 сидит сам cap, туда
 * `services/nginx/dev.conf` шлёт challenge и redeem.
 */

import { spawn } from "node:child_process";
import { cp, access } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import path from "node:path";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");

// Тот же каталог, что выбрал `next build`: distDir в next.config.ts читает эту
// переменную. Прогону e2e она нужна, чтобы собираться в .next-e2e и не вышибать
// чанки у работающего `npm run dev` — та самая поломка, о которой предупреждает
// CLAUDE.md. По умолчанию .next, то есть обычный локальный запуск не меняется.
const distDir = process.env.NEXT_DIST_DIR ?? ".next";
const standalone = path.join(root, distDir, "standalone");

try {
  await access(path.join(standalone, "server.js"));
} catch {
  console.error(`Нет ${distDir}/standalone/server.js — сначала npm run build.`);
  process.exit(1);
}

// Те же два COPY, что делает runner в Dockerfile.
await cp(path.join(root, distDir, "static"), path.join(standalone, distDir, "static"), {
  recursive: true,
});
await cp(path.join(root, "public"), path.join(standalone, "public"), { recursive: true });

const port = process.env.PORT ?? "3002";
const envFile = path.join(root, ".env.local");

const child = spawn(
  process.execPath,
  [`--env-file-if-exists=${envFile}`, path.join(standalone, "server.js")],
  { stdio: "inherit", env: { ...process.env, PORT: port } },
);

child.on("exit", (code, signal) => process.exit(signal ? 1 : (code ?? 0)));
