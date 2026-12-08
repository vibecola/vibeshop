#!/usr/bin/env node
/**
 * Заменить шрифтовые значки на компонент Icon в перечисленных файлах.
 *
 *     node scripts/codemod-icons.mjs src/app/'(public)'/components/PhoneSlider.tsx ...
 *     node scripts/codemod-icons.mjs --dry ...   # показать замены, не писать
 *
 * Правится `<span className="material-symbols-outlined msi" …>arrow_back</span>`
 * в TSX. Скриптом, а не руками, по двум причинам: мест около сотни, а в
 * content/legal значки лежат внутри HTML-строк, которые по правилу из CLAUDE.md
 * перенесены из Jinja символ в символ — их вычитывают дифом, и диф должен быть
 * механическим.
 *
 * Что переносится в Icon: имя (литерал или выражение), остаток className после
 * вычёркивания `material-symbols-outlined` и `msi` (их ставит сам компонент) и
 * style. `aria-hidden="true"` отбрасывается — компонент ставит его сам, когда
 * не передан title.
 *
 * Импорт скрипт не добавляет намеренно: он ставится один раз на файл и его
 * место зависит от порядка импортов, а испортить его молча дороже, чем дописать
 * руками. После прогона `npm run typecheck` покажет, где Icon не объявлен.
 */

import fs from "node:fs";

const SPAN = /<span\b([^>]*?)>\s*(\{[^}]*\}|[a-z0-9_]+)\s*<\/span>/g;
const CLASS = /className=(?:"([^"]*)"|\{`([^`]*)`\})/;
const STYLE = /\bstyle=(\{\{[^}]*\}\})/;

const dry = process.argv.includes("--dry");
const files = process.argv.slice(2).filter((arg) => arg !== "--dry");

let total = 0;

for (const file of files) {
  const before = fs.readFileSync(file, "utf8");
  let count = 0;

  const after = before.replace(SPAN, (match, attrs, body) => {
    if (!/material-symbols-outlined/.test(attrs)) return match;

    const className = (attrs.match(CLASS)?.[1] ?? attrs.match(CLASS)?.[2] ?? "")
      .split(/\s+/)
      .filter((token) => token && token !== "material-symbols-outlined" && token !== "msi")
      .join(" ");

    // Шаблонная строка в className означает вычисляемый класс (`${busy ? …}`) —
    // такую замену собрать вслепую нельзя, оставляем файл человеку.
    if (attrs.match(CLASS)?.[2] !== undefined && className) {
      console.error(`${file}: className собирается выражением, пропускаю: ${match.trim().slice(0, 80)}`);
      return match;
    }

    const name = body.startsWith("{") ? `name=${body}` : `name="${body}"`;
    const rest = [
      name,
      className ? `className="${className}"` : "",
      attrs.match(STYLE) ? `style=${attrs.match(STYLE)[1]}` : "",
    ].filter(Boolean);

    count += 1;
    return `<Icon ${rest.join(" ")} />`;
  });

  if (count) {
    total += count;
    console.log(`${file}: ${count}`);
    if (!dry) fs.writeFileSync(file, after, "utf8");
  }
}

console.log(`${dry ? "Нашлось" : "Заменено"}: ${total}`);
