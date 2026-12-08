import {
  actionTotal,
  sourceHint,
  sourceRows,
  type BySource,
  type ProfileMetrics,
  type Uniques,
} from "@/lib/analytics";
import { DASH, num, pct } from "@/lib/format";
import { BarList } from "./BarList";
import { Card } from "./Card";
import { HintItem, InfoHint } from "./InfoHint";

/**
 * Профиль компании — своя воронка, до контактов.
 *
 * Это НЕ верх товарной воронки: к товару идут через его карточку в ленте, а
 * сюда — через карточку компании. Слитые в один блок, эти числа читались бы
 * как один путь.
 *
 * Чего здесь нет и почему: «минус N удалили из избранного» — на уровне
 * компании это шум: удаление из избранного не сообщает продавцу ничего, что он
 * мог бы поправить.
 */

type Row = {
  key: string;
  label: string;
  hint: string;
  value: string;
  tone?: "muted" | "accent";
};

export function ProfilePanel({
  profile,
  bySource,
}: {
  profile: ProfileMetrics | undefined;
  bySource: BySource | undefined;
}) {
  const ctr = pct(profile?.ctr);
  const shares = actionTotal(bySource, "share");

  const rows: Row[] = [
    {
      key: "impressions",
      label: "Показы карточки компании",
      hint: "в ленте и поиске",
      value: num(profile?.card_impressions),
    },
    {
      key: "views",
      label: "Открытия профиля",
      hint: "зашли на страницу компании",
      value: num(profile?.views),
    },
    {
      key: "ctr",
      label: "Открывают",
      hint: ctr
        ? "сколько показов заканчивается открытием"
        : "показов пока мало, чтобы считать",
      value: ctr ?? DASH,
      tone: ctr ? undefined : "muted",
    },
    {
      key: "contacts",
      label: "Нажали «показать контакты»",
      hint: "телефон или сообщение",
      value: num(profile?.contacts_clicks),
      tone: "accent",
    },
    {
      key: "favorites",
      label: "Добавили в избранное",
      hint: "за период",
      value: num(profile?.favorites_added),
    },
    {
      // Именно нажатия на кнопку, и подпись обязана говорить ровно это.
      // Куда ушла ссылка, мы знать не можем: в событии лежит выбранный пункт
      // системного меню, а не адресат и не факт доставки. Разрез по каналам
      // выдавал бы выбор пункта за результат, поэтому его здесь нет — видно
      // только нажатия и, отдельно, возвраты с источником «по ссылке».
      key: "shares",
      label: "Нажали «поделиться»",
      hint: "на профиле компании; куда ушла ссылка, мы не знаем",
      value: num(shares),
    },
  ];

  return (
    <Card
      // Якорь для врезки статистики на /profile: отдельного отчёта по профилю
      // нет, и ссылка оттуда ведёт сюда, а не на верх сводной.
      id="profile"
      title="Профиль компании"
      hint="Карточка компании в ленте и её страница. Это отдельный путь, который ведёт к вашим контактам."
    >
      <div className="mt-4 flex flex-col gap-3">
        {rows.map((row) => (
          <div
            key={row.key}
            className="flex items-baseline justify-between gap-3 border-b border-[#f6f7f8] pb-2.5 last:border-0 last:pb-0"
          >
            <div className="min-w-0">
              <p className="text-sm font-bold text-neutral-text">{row.label}</p>
              <p className="mt-0.5 text-xs text-neutral-text-secondary">
                {row.hint}
              </p>
            </div>
            <span
              className={`whitespace-nowrap text-lg font-bold ${
                row.tone === "muted"
                  ? "text-[#9aa7b4]"
                  : row.tone === "accent"
                    ? "text-primary"
                    : "text-neutral-text"
              }`}
            >
              {row.value}
            </span>
          </div>
        ))}
      </div>

      <Reach uniques={profile?.uniques ?? null} />
    </Card>
  );
}

/**
 * Охват — средний и максимальный ЗА ДЕНЬ, по уникальным устройствам.
 *
 * За период его не существует: уникальные не складываются, сумма по дням — это
 * не число людей, а сумма пересечений.
 *
 * Считаем по `devices_*`, а не по `accounts_*`: аккаунт есть только у вошедших,
 * а гость — это большая и самая ранняя часть аудитории, и метрика охвата,
 * которая его не видит, отвечает не на тот вопрос («сколько человек меня
 * видело», а не «сколько из них залогинено»). `users_*` не годится вовсе: там
 * id из mydb, то есть веб-кабинеты, и для трафика из приложения это всегда 0.
 * Цена — устройство, а не человек: телефон и планшет одного покупателя дают
 * два, и число слегка завышено; это сказано в подсказке.
 *
 * Блока нет вовсе, пока не было ни одного дня с устройствами: прочерк в этом
 * месте ничего не объясняет, а место занимает.
 */
function Reach({ uniques }: { uniques: Uniques | null }) {
  if (!uniques || uniques.devices_per_day_max === 0) return null;

  return (
    <div className="mt-4 rounded-lg bg-[#f9fafb] p-4">
      <p className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-[0.05em] text-neutral-text-secondary">
        Разных людей в день
        {/* Подпись под числом объясняет, почему не сумма за период. Здесь —
            другое и не менее спрашиваемое: кого именно считают за «человека» и
            в какую сторону это число ошибается. */}
        <InfoHint label="Что такое «разных людей в день»">
          Сколько <b>разных людей</b> за сутки открывали страницу компании, а не
          сколько раз её открыли. Один человек, зашедший пять раз, считается
          один раз.
          <br />
          <br />
          Считаем по устройствам, поэтому <b>гости тоже попадают</b>: входить в
          аккаунт не нужно. Обратная сторона в том, что телефон и планшет одного
          человека дают двоих. Число скорее чуть завышено, чем занижено.
          <br />
          <br />
          Событий с сайта здесь нет: их шлёт только приложение.
        </InfoHint>
      </p>
      <div className="mt-1.5 flex items-baseline gap-3">
        <span className="text-2xl font-bold text-neutral-text">
          {uniques.devices_per_day_avg.toLocaleString("ru-RU", {
            maximumFractionDigits: 1,
          })}
        </span>
        {/* «В лучший день» читалось как отдельная непонятная величина: неясно,
            что это максимум того же числа и что день ищется внутри выбранного
            периода. Пишем явно — «в среднем за сутки» рядом с «больше всего за
            сутки». */}
        <span className="text-[13px] font-bold text-neutral-text-secondary">
          в среднем за сутки, больше всего{" "}
          {num(uniques.devices_per_day_max)}
        </span>
      </div>
      {/* Определение метрики переехало в подсказку у заголовка: на экране оно
          нужно один раз. Здесь остаётся то, что подсказку не заменяет, — почему
          на экране среднее и максимум, а не итог за период. Вопрос «а сколько
          всего человек за месяц?» задают раньше, чем открывают пояснение. */}
      <p className="mt-1.5 text-xs leading-relaxed text-neutral-text-secondary">
        Больше всего это самый людный день внутри периода. Числа за весь период
        тут нет. Если сложить дни, один человек посчитается столько раз, сколько
        дней он заходил.
      </p>
    </div>
  );
}

/**
 * Откуда приходят на профиль.
 *
 * Разрез есть только у компании: товары и ролики уезжают в аналитику
 * отдельными наборами id, и своего by_source в ответе сводки не оставляют.
 * Поэтому заголовок говорит именно про профиль — иначе блок читался бы как
 * источники всего трафика компании.
 */
export function SourcesPanel({ bySource }: { bySource: BySource | undefined }) {
  const rows = sourceRows(bySource, "view");

  // Расшифровываем ТОЛЬКО показанные источники, а не весь справочник: в нём два
  // десятка поверхностей, и подсказка из двадцати строк не читается, а половина
  // из них к этой компании отношения не имеет. Незнакомый ключ строку не
  // получает — выдумывать значение хуже, чем промолчать.
  const explained = rows
    .map((row) => ({ ...row, hint: sourceHint(row.key) }))
    .filter((row) => row.hint);

  return (
    <Card
      title="Откуда приходят"
      hint="Открытия страницы компании по тому месту, откуда на неё нажали. Источник «по ссылке» это возвраты по репостам: что было со ссылкой дальше, мы не знаем."
      titleHint={
        explained.length ? (
          <InfoHint label="Что значат источники">
            Где человек нажал на компанию перед тем, как открыть её страницу:
            {explained.map((row) => (
              <HintItem key={row.key} term={row.label}>
                {row.hint}
              </HintItem>
            ))}
          </InfoHint>
        ) : null
      }
    >
      <div className="mt-4">
        <BarList rows={rows} empty="Профиль за этот период не открывали." />
      </div>
    </Card>
  );
}
