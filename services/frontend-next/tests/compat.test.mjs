import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

/**
 * Возможности, у которых движки расходятся, не появляются без запасного пути.
 *
 * Зачем это герметично, а не браузерным набором. Браузерный прогон отвечает на
 * вопрос «работает ли на том, что мы запустили», и три движка Playwright — это
 * три СВЕЖИХ движка. Человек с Safari 16 на позапрошлом айфоне в этот набор не
 * попадает никогда, а именно у него `navigator.locks` нет, `:has()` нет и
 * `structuredClone` в старых сборках отсутствует.
 *
 * Поэтому проверка читает исходники и требует одного: у каждой такой
 * возможности либо есть запасной путь рядом, либо она стоит в списке ниже с
 * объяснением, почему без него можно. Это не запрет — это требование ответить
 * на вопрос вслух. Стоит секунду и ловит целый класс до того, как он доедет до
 * человека, — тот же приём, которым уже сторожат шкалу движения и вибро-такты.
 *
 * Что сюда НЕ входит: возможности, поддержанные везде, где мы работаем.
 * Список должен оставаться коротким, иначе его начнут пополнять не глядя.
 */

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const SRC = join(ROOT, "src");

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) walk(full, out);
    else if (/\.(tsx?|css)$/.test(name)) out.push(full);
  }
  return out;
}

/**
 * Комментарии из просмотра убираются.
 *
 * В этом сервисе комментарии длиннее кода и постоянно называют возможности по
 * имени: `BottomNav` объясняет, почему `visualViewport` тут не годится, а
 * `CreatedCodesSheet` — почему в нём НЕ зовут `navigator.clipboard`. Проверка
 * по сырому тексту ловила ровно эти объяснения и требовала запасного пути к
 * тому, чего в файле нет. Тест, падающий на комментарии, чинят удалением
 * комментария — то есть он вредит.
 */
function code(text) {
  return text.replace(/\/\*[\s\S]*?\*\//g, " ").replace(/^\s*\/\/.*$/gm, " ");
}

/**
 * Файлы, которые проверка не смотрит.
 *
 * Список короткий намеренно: каждая строка здесь — дырка, и у неё обязана быть
 * причина, а не удобство.
 */
const EXEMPT = {
  // Длинные юридические документы — порт из Jinja СИМВОЛ В СИМВОЛ, и их не
  // переписывают в JSX (CLAUDE.md). Внутри есть инлайновый onclick с
  // `localStorage.removeItem` — кнопка сброса согласия на куки. Обернуть его в
  // try означало бы начать править эти строки, чего правило прямо запрещает, а
  // цена отказа здесь — одна неработающая кнопка в юридическом документе у
  // человека в приватном режиме, который согласия и не давал.
  "src/content/legal/": "порт документов символ в символ",
};

const FILES = walk(SRC)
  .map((full) => ({
    path: relative(ROOT, full).split("\\").join("/"),
    text: code(readFileSync(full, "utf8")),
  }))
  .filter((file) => !Object.keys(EXEMPT).some((prefix) => file.path.startsWith(prefix)));

/**
 * Что ищем и что считается запасным путём.
 *
 * `fallback` — выражение, наличие которого рядом в ТОМ ЖЕ файле означает, что
 * про отсутствие возможности подумали. Проверка грубая по устройству: она не
 * доказывает, что запасной путь верный, она доказывает, что он есть. Доказать
 * верность может только прогон, и он есть отдельно (`session-refresh.spec.ts`
 * гоняет вкладку с удалённым `navigator.locks`).
 */
const GUARDED = [
  {
    name: "navigator.locks",
    find: /navigator\.locks/,
    // Web Locks нет в Safari до 15.4. Без проверки на существование вызов
    // падает, и обновление токена не случается вовсе.
    fallback: /!navigator\.locks|navigator\.locks\s*\?|typeof navigator/,
    why: "Web Locks нет в Safari до 15.4",
  },
  {
    name: "navigator.clipboard",
    find: /navigator\.clipboard/,
    // Буфера обмена нет вне защищённого контекста и он отклоняется без жеста
    // человека. Отказ обязан быть пойман: иначе кнопка «Скопировать» роняет
    // необработанное исключение и молчит.
    fallback: /try\s*\{|\.catch\(/,
    why: "буфер недоступен вне https и может отказать",
  },
  {
    name: "visualViewport",
    find: /visualViewport/,
    // Его нет в старых сборках и он не приходит вовсе в некоторых webview.
    fallback: /\?\.|if\s*\(!?\s*vv|typeof/,
    why: "не приходит в части webview",
  },
  {
    name: "localStorage",
    find: /localStorage\.(get|set|remove)Item/,
    // В приватном режиме и при «блокировать данные сайтов» сам ДОСТУП кидает
    // исключение — не запись, а обращение к объекту.
    fallback: /try\s*\{/,
    why: "в приватном режиме доступ бросает исключение",
  },
  {
    name: "navigator.vibrate",
    find: /navigator\.vibrate/,
    // На iOS его нет вовсе, и это норма, а не поломка: вибро-отклик —
    // украшение, и его отсутствие обязано проходить молча.
    fallback: /typeof navigator|navigator\.vibrate\s*\?|"vibrate" in|'vibrate' in/,
    why: "на iOS Vibration API нет вовсе",
  },
  {
    name: "BarcodeDetector",
    find: /BarcodeDetector/,
    // Встроенного распознавания нет в Safari (любой iPhone), в Firefox и в
    // Chrome на Windows, то есть на ноутбуке у стойки выдачи. Запасной путь —
    // jsQR тем же файлом.
    fallback: /import\(["']jsqr["']\)/,
    why: "нет в Safari, Firefox и Chrome на Windows",
  },
  {
    name: "getUserMedia",
    find: /getUserMedia/,
    // Вне защищённого контекста `navigator.mediaDevices` нет вовсе, и
    // обращение к методу роняет экран вместо ответа «камера недоступна».
    fallback: /mediaDevices\?\.|media\?\.getUserMedia|isSecureContext/,
    why: "mediaDevices нет вне https",
  },
];

for (const feature of GUARDED) {
  test(`${feature.name}: есть запасной путь (${feature.why})`, () => {
    const used = FILES.filter((file) => feature.find.test(file.text));
    assert.ok(
      used.length > 0,
      `${feature.name} больше нигде не используется — строку из списка пора убрать`,
    );

    const bare = used.filter((file) => !feature.fallback.test(file.text));
    assert.deepEqual(
      bare.map((file) => file.path),
      [],
      `${feature.name} без запасного пути: ${feature.why}`,
    );
  });
}

/**
 * Возможности, которые ломают не работу, а только вид.
 *
 * Их держат отдельно, потому что запасной путь у них другой природы: код тут ни
 * при чём, отвечает CSS, и «запасной путь» означает, что без этого свойства
 * страница остаётся пригодной. Проверить это программой нельзя, поэтому здесь
 * не запрет, а потолок: пока таких мест единицы, их держат в голове; когда их
 * станет много, список заставит на них посмотреть.
 */
const COSMETIC = [
  {
    name: ":has()",
    find: /:has\(/g,
    limit: 3,
    why: "нет в Safari до 15.4 и в Firefox до 121",
  },
  {
    name: "@container",
    find: /@container[^-]/g,
    limit: 3,
    why: "нет в Safari до 16 и в Firefox до 110",
  },
  {
    name: "backdrop-filter",
    find: /backdrop-blur|backdrop-filter|backdrop-saturate/g,
    // Потолок — это храповик: он равен сегодняшнему числу, и поднимать его
    // можно, но только руками и посмотрев, во что размытие обойдётся там, где
    // его не нарисуют.
    limit: 47,
    why: "на слабых телефонах стоит кадров, а в части webview не работает",
  },
];

for (const feature of COSMETIC) {
  test(`${feature.name}: не расползлось (${feature.why})`, () => {
    const count = FILES.reduce(
      (sum, file) => sum + (file.text.match(feature.find)?.length ?? 0),
      0,
    );
    assert.ok(
      count <= feature.limit,
      `${feature.name} встречается ${count} раз при потолке ${feature.limit}. ` +
        `Это не запрет: подними потолок осознанно, посмотрев, что будет там, где ${feature.why}.`,
    );
  });
}

/**
 * Чего в коде быть не должно вовсе.
 *
 * Не «пока не поддержано», а «поддержано настолько неровно, что запасной путь
 * дороже отказа». Каждая строка — решение, а не догадка.
 */
const FORBIDDEN = [
  {
    name: 'scrollTo({ behavior: "instant" })',
    find: /behavior:\s*["']instant["']/,
    why: "WebKit это значение не принимает и весь вызов уходит впустую — страница остаётся на месте",
  },
  {
    name: "navigator.share",
    find: /navigator\.share\b/,
    why: "нет на десктопных Firefox и Chrome; кнопка «Поделиться» там просто не сработает",
  },
];

for (const feature of FORBIDDEN) {
  test(`${feature.name}: не появилось`, () => {
    const used = FILES.filter((file) => feature.find.test(file.text)).map((f) => f.path);
    assert.deepEqual(used, [], `${feature.name}: ${feature.why}`);
  });
}
