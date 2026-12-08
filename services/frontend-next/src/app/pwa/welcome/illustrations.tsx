import type { WelcomePageKey } from "@/lib/pwa-welcome";

/**
 * Картинки страниц вступления: схемы экранов, а не снимки.
 *
 * Снимки настоящих экранов здесь не подходят по двум причинам. Первая:
 * готовые скриншоты кабинета (`src/images/home/`) сняты с широкого окна, а
 * вступление читают с телефона в портрете, где такой снимок становится
 * нечитаемой полоской. Вторая: снимок устаревает на первой же правке экрана,
 * и заметит это никто, кроме нового человека, у которого картинка в
 * приложении не совпадает с тем, что он видит через минуту.
 *
 * Схема рисуется теми же токенами, что и кабинет (`fill-primary`,
 * `fill-neutral-border`), поэтому стареет вместе с ними, а не отдельно. Все
 * шесть в одном `viewBox` 320×240: контейнер на экране задаёт размер один раз,
 * и картинки сменяют друг друга без прыжка высоты.
 *
 * Внутри — только геометрия и пара подписей. Подписи настоящим текстом, а не
 * полосками, стоят там, где без слова схема не читается: «Новый заказ» на
 * уведомлении, «Опубликован» на плитке.
 */

export function Illustration({ page }: { page: WelcomePageKey }) {
  switch (page) {
    case "app":
      return <AppScene />;
    case "orders":
      return <OrdersScene />;
    case "qr":
      return <QrScene />;
    case "portfolio":
      return <PortfolioScene />;
    case "articles":
      return <ArticlesScene />;
    case "analytics":
      return <AnalyticsScene />;
  }
}

function Scene({ children }: { children: React.ReactNode }) {
  return (
    <svg
      viewBox="0 0 320 240"
      width="100%"
      height="100%"
      aria-hidden="true"
      focusable="false"
      className="block"
    >
      {children}
    </svg>
  );
}

/** Домашний экран телефона: среди ярлыков наш, и внизу панель разделов. */
function AppScene() {
  const columns = [40, 104, 168, 232];
  const rows = [30, 98];
  return (
    <Scene>
      {rows.map((y) =>
        columns.map((x) => {
          const ours = y === rows[0] && x === columns[1];
          return (
            <g key={`${x}-${y}`}>
              <rect
                x={x}
                y={y}
                width="48"
                height="48"
                rx="12"
                className={ours ? "fill-[#2f7d32]" : "fill-neutral-border"}
              />
              {ours ? (
                <text
                  x={x + 24}
                  y={y + 33}
                  textAnchor="middle"
                  fontSize="26"
                  fontWeight="700"
                  className="fill-white"
                >
                  Б
                </text>
              ) : null}
              <rect
                x={x + 8}
                y={y + 56}
                width="32"
                height="5"
                rx="2.5"
                className={ours ? "fill-neutral-text" : "fill-gray-200"}
              />
            </g>
          );
        }),
      )}
      {/* Кольцо вокруг нашего ярлыка: «вот он». */}
      <rect
        x={columns[1] - 7}
        y={rows[0] - 7}
        width="62"
        height="62"
        rx="17"
        fill="none"
        strokeWidth="2.5"
        className="stroke-primary"
      />

      {/* Панель разделов, как в кабинете: пять пунктов, первый текущий. */}
      <rect x="16" y="186" width="288" height="42" rx="12" className="fill-white" />
      <rect x="16" y="186" width="288" height="42" rx="12" fill="none" className="stroke-neutral-border" />
      {[0, 1, 2, 3, 4].map((index) => {
        const x = 16 + 288 / 10 + (288 / 5) * index;
        const active = index === 0;
        return (
          <g key={index}>
            <rect
              x={x - 9}
              y="194"
              width="18"
              height="14"
              rx="4"
              className={active ? "fill-primary" : "fill-gray-200"}
            />
            <rect
              x={x - 12}
              y="213"
              width="24"
              height="4"
              rx="2"
              className={active ? "fill-primary" : "fill-gray-200"}
            />
            {active ? (
              <rect x={x - 16} y="186" width="32" height="3" rx="1.5" className="fill-primary" />
            ) : null}
          </g>
        );
      })}
    </Scene>
  );
}

/** Список заказов и уведомление о новом поверх него. */
function OrdersScene() {
  const cards = [68, 122, 176];
  return (
    <Scene>
      {cards.map((y, index) => (
        <g key={y}>
          <rect x="16" y={y} width="288" height="46" rx="12" className="fill-white" />
          <rect x="16" y={y} width="288" height="46" rx="12" fill="none" className="stroke-neutral-border" />
          <rect x="30" y={y + 12} width={index === 1 ? 110 : 132} height="7" rx="3.5" className="fill-neutral-text" />
          <rect x="30" y={y + 27} width="84" height="5" rx="2.5" className="fill-gray-200" />
          <rect
            x="222"
            y={y + 14}
            width="68"
            height="18"
            rx="9"
            className={index === 0 ? "fill-primary/15" : "fill-gray-100"}
          />
          <rect
            x="236"
            y={y + 21}
            width="40"
            height="4"
            rx="2"
            className={index === 0 ? "fill-primary" : "fill-neutral-text-secondary"}
          />
        </g>
      ))}

      {/* Уведомление: тень отдельным прямоугольником, фильтры SVG не нужны. */}
      <rect x="28" y="20" width="264" height="44" rx="12" className="fill-neutral-text/10" transform="translate(0 4)" />
      <rect x="28" y="20" width="264" height="44" rx="12" className="fill-white" />
      <rect x="40" y="29" width="26" height="26" rx="7" className="fill-[#2f7d32]" />
      <text x="53" y="47" textAnchor="middle" fontSize="15" fontWeight="700" className="fill-white">
        Б
      </text>
      <text x="76" y="39" fontSize="12" fontWeight="700" className="fill-neutral-text">
        Новый заказ
      </text>
      <rect x="76" y="46" width="150" height="5" rx="2.5" className="fill-gray-200" />
      <rect x="252" y="30" width="28" height="4" rx="2" className="fill-gray-200" />
    </Scene>
  );
}

/** Код клиента в рамке камеры. Рисунок модулей условный: это не настоящий код. */
function QrScene() {
  const pattern = [
    "1111111010101111111",
    "1000001001101000001",
    "1011101110001011101",
    "1011101011001011101",
    "1011101101101011101",
    "1000001010001000001",
    "1111111010101111111",
    "0000000110000000000",
    "1101011011010110110",
    "0110100101101001011",
    "1010111010110110101",
    "0000000111001011010",
    "1111111010101101101",
    "1000001101011010011",
    "1011101011101111010",
    "1011101100010101101",
    "1011101010111011011",
    "1000001101101101010",
    "1111111011010110111",
  ];
  const size = 7;
  const originX = 160 - (pattern.length * size) / 2;
  const originY = 120 - (pattern.length * size) / 2;
  const frame = { left: 72, top: 36, right: 248, bottom: 204, arm: 26 };

  return (
    <Scene>
      <rect x="88" y="52" width="144" height="136" rx="10" className="fill-white" />
      {pattern.map((row, y) =>
        Array.from(row).map((cell, x) =>
          cell === "1" ? (
            <rect
              key={`${x}-${y}`}
              x={originX + x * size}
              y={originY + y * size}
              width={size}
              height={size}
              className="fill-neutral-text"
            />
          ) : null,
        ),
      )}

      {/* Углы рамки камеры. */}
      <path
        d={[
          `M${frame.left} ${frame.top + frame.arm} V${frame.top} H${frame.left + frame.arm}`,
          `M${frame.right - frame.arm} ${frame.top} H${frame.right} V${frame.top + frame.arm}`,
          `M${frame.right} ${frame.bottom - frame.arm} V${frame.bottom} H${frame.right - frame.arm}`,
          `M${frame.left + frame.arm} ${frame.bottom} H${frame.left} V${frame.bottom - frame.arm}`,
        ].join(" ")}
        fill="none"
        strokeWidth="6"
        strokeLinecap="round"
        strokeLinejoin="round"
        className="stroke-primary"
      />
      {/* Линия сканера. */}
      <rect x="84" y="118" width="152" height="4" rx="2" className="fill-primary/70" />
    </Scene>
  );
}

/** Плитки портфолио: три проекта и место под новый. */
function PortfolioScene() {
  return (
    <Scene>
      {/* Проект 1: комната, тёплые тона. */}
      <rect x="20" y="24" width="134" height="92" rx="12" className="fill-[#e9e1d6]" />
      <rect x="34" y="40" width="40" height="30" rx="4" className="fill-[#f7f3ec]" />
      <rect x="46" y="76" width="82" height="22" rx="8" className="fill-[#b9a58d]" />
      <rect x="46" y="94" width="8" height="10" rx="2" className="fill-[#8c7a63]" />
      <rect x="120" y="94" width="8" height="10" rx="2" className="fill-[#8c7a63]" />
      <rect x="28" y="32" width="66" height="16" rx="8" className="fill-primary" />
      <text x="61" y="43.5" textAnchor="middle" fontSize="9" fontWeight="700" className="fill-white">
        Опубликован
      </text>

      {/* Проект 2: кухня, холодные тона. */}
      <rect x="166" y="24" width="134" height="92" rx="12" className="fill-[#dfe6e4]" />
      <rect x="180" y="66" width="106" height="30" rx="4" className="fill-[#9fb1ac]" />
      <rect x="180" y="40" width="106" height="8" rx="2" className="fill-[#c6d2cf]" />
      <rect x="194" y="52" width="18" height="10" rx="2" className="fill-[#c6d2cf]" />
      <rect x="220" y="52" width="18" height="10" rx="2" className="fill-[#c6d2cf]" />

      {/* Проект 3: спальня. */}
      <rect x="20" y="128" width="134" height="92" rx="12" className="fill-[#e6e2ea]" />
      <rect x="44" y="160" width="86" height="34" rx="6" className="fill-[#b8aec4]" />
      <rect x="52" y="150" width="70" height="14" rx="4" className="fill-[#d5cddd]" />
      <rect x="30" y="140" width="10" height="54" rx="3" className="fill-[#d5cddd]" />

      {/* Новый проект. */}
      <rect
        x="166"
        y="128"
        width="134"
        height="92"
        rx="12"
        fill="none"
        strokeWidth="2"
        strokeDasharray="6 5"
        className="stroke-primary/60"
      />
      <rect x="219" y="160" width="28" height="4" rx="2" className="fill-primary" />
      <rect x="231" y="148" width="4" height="28" rx="2" className="fill-primary" />
      <rect x="203" y="188" width="60" height="5" rx="2.5" className="fill-primary/40" />
    </Scene>
  );
}

/** Редактор статьи: заголовок, абзац, фото, товар. */
function ArticlesScene() {
  return (
    <Scene>
      <rect x="20" y="20" width="280" height="200" rx="14" className="fill-white" />
      <rect x="20" y="20" width="280" height="200" rx="14" fill="none" className="stroke-neutral-border" />

      {/* Заголовок и абзац. */}
      <rect x="40" y="40" width="168" height="10" rx="4" className="fill-neutral-text" />
      <rect x="40" y="62" width="240" height="5" rx="2.5" className="fill-gray-200" />
      <rect x="40" y="73" width="224" height="5" rx="2.5" className="fill-gray-200" />
      <rect x="40" y="84" width="150" height="5" rx="2.5" className="fill-gray-200" />

      {/* Фото. */}
      <rect x="40" y="100" width="116" height="66" rx="8" className="fill-primary/10" />
      <path
        d="M52 154 L80 126 L98 144 L110 134 L144 154 Z"
        className="fill-primary/40"
      />
      <circle cx="128" cy="116" r="6" className="fill-primary/50" />

      {/* Карточка товара рядом с фото. */}
      <rect x="168" y="100" width="112" height="66" rx="8" className="fill-gray-100" />
      <rect x="178" y="110" width="30" height="30" rx="6" className="fill-neutral-border" />
      <rect x="216" y="112" width="54" height="6" rx="3" className="fill-neutral-text-secondary" />
      <rect x="216" y="124" width="40" height="5" rx="2.5" className="fill-gray-200" />
      <rect x="216" y="136" width="30" height="6" rx="3" className="fill-neutral-text" />
      <rect x="178" y="148" width="92" height="10" rx="5" className="fill-primary/15" />

      {/* Ещё строки и курсор. */}
      <rect x="40" y="182" width="232" height="5" rx="2.5" className="fill-gray-200" />
      <rect x="40" y="194" width="118" height="5" rx="2.5" className="fill-gray-200" />
      <rect x="163" y="190" width="2" height="13" rx="1" className="fill-primary" />
    </Scene>
  );
}

/** Две карточки с числами и столбики по дням. */
function AnalyticsScene() {
  const bars = [46, 64, 40, 84, 104, 78, 126];
  const baseline = 214;
  return (
    <Scene>
      {[24, 166].map((x, index) => (
        <g key={x}>
          <rect x={x} y="20" width="130" height="54" rx="12" className="fill-white" />
          <rect x={x} y="20" width="130" height="54" rx="12" fill="none" className="stroke-neutral-border" />
          <rect x={x + 14} y="32" width="58" height="5" rx="2.5" className="fill-gray-200" />
          <rect x={x + 14} y="46" width={index === 0 ? 62 : 48} height="12" rx="4" className="fill-neutral-text" />
          <rect x={x + 90} y="46" width="28" height="12" rx="6" className="fill-[#2f7d32]/15" />
          <rect x={x + 97} y="51" width="14" height="3" rx="1.5" className="fill-[#2f7d32]" />
        </g>
      ))}

      {bars.map((height, index) => {
        const x = 32 + index * 38;
        const recent = index >= bars.length - 2;
        return (
          <rect
            key={index}
            x={x}
            y={baseline - height}
            width="26"
            height={height}
            rx="6"
            className={recent ? "fill-primary" : "fill-primary/25"}
          />
        );
      })}
      <rect x="24" y={baseline + 2} width="272" height="2" rx="1" className="fill-neutral-border" />
    </Scene>
  );
}
