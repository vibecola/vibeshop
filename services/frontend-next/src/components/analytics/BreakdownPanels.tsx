"use client";

import { useEffect, useRef, useState } from "react";
import {
  breakdownRows,
  fetchBreakdown,
  fetchCityNames,
  type BreakdownResponse,
  type Dimension,
  type Scope,
} from "@/lib/analytics";
import { num } from "@/lib/format";
import { BarList } from "./BarList";
import { Card, ColumnLabel } from "./Card";
import { SegmentedControl } from "./SegmentedControl";

/**
 * Разрезы `breakdown_daily` на сводной странице.
 *
 * Измерения в агрегате СКЛАДЫВАЮТСЯ, а не перемножаются: событие с городом и
 * платформой даёт две строки, а не одну комбинацию. Поэтому пересечений вроде
 * «показы из Ростова на iPhone» здесь нет и не будет, и два измерения нельзя
 * рисовать одной таблицей — только рядом.
 *
 * Разреза «куда поделились» (`share_channel`) здесь нет намеренно, и это не
 * пробел: в поле лежит пункт, который человек ткнул в системном меню, — не
 * адресат и не факт доставки. Честное про шеринг показывается и так: число
 * нажатий и, отдельно, приходы с источником «по ссылке».
 */

/**
 * Как с вами связываются.
 *
 * Список — КОНКРЕТНЫЙ контакт (`contact`), а не канал: компания видит подписи,
 * которые вписала сама («ВКонтакте», «Макс»), и гадать, что скрыто за словом
 * «мессенджер», ей не нужно. Канал (`contact_method`) остаётся запасным
 * вариантом: `contact_id` шлют не все сборки, и без отката список был бы пустым
 * у всех, кто ещё не обновился. Показывается ровно один из двух — рядом они
 * дублируют друг друга, потому что канал выводится из контакта.
 *
 * **Колонки «Что сделали» здесь больше нет, и это не потеря.** Действие почти
 * целиком выводится из канала: у телефона это «раскрыли» и «позвонили», у
 * мессенджера и сайта — только «открыли ссылку», у почты «скопировали». Стоя
 * рядом со списком каналов, такая колонка пересказывала его же другими словами
 * и читалась при этом как воронка, которой не является: у одного события ровно
 * одно `contact_action`, то есть «позвонили» не подмножество «раскрыли», а
 * другие нажатия.
 *
 * Информация в ней была ровно одна, и только про телефон: раскрыли номер, но не
 * нажали «позвонить». Она осталась строкой под списком. Посчитать её именно по
 * телефонным контактам нельзя — измерения в агрегате складываются, а не
 * перемножаются, пересечения «канал × действие» не существует, — но `reveal` и
 * `call` бывают только у телефона, поэтому их общие числа и есть телефонная
 * история. Это вывод из того, как устроено приложение, а не гарантия схемы:
 * появится «позвонить» у чего-то ещё — строка начнёт врать, и её придётся
 * считать иначе.
 */
export function ContactsPanel({
  contacts,
  methods,
  actions,
  contactsClicks,
}: {
  contacts: BreakdownResponse | null;
  methods: BreakdownResponse | null;
  actions: BreakdownResponse | null;
  contactsClicks: number | undefined;
}) {
  const contactRows = breakdownRows(contacts?.total, "contact");
  const methodRows = breakdownRows(methods?.total, "contact_method");

  const byContact = contactRows.length > 0;
  const firstRows = byContact ? contactRows : methodRows;

  // Из всех действий берём два. `copy` и `open` не показываются вовсе:
  // «открыли ссылку» у WhatsApp — это и есть «нажали на WhatsApp», уже
  // посчитанное в списке выше.
  const action = (value: string) =>
    actions?.total.find((row) => row.value === value)?.count ?? 0;
  const reveal = action("reveal");
  const call = action("call");

  if (!firstRows.length && !reveal && !call) return null;

  // Крупное число справа — все нажатия, а список заполняется только со сборок,
  // которые шлют `contact_id` (или хотя бы `contact_method`). Разница между
  // заголовком и суммой полосок обязана быть подписана: без неё человек
  // складывает столбик, получает меньше заголовка и решает, что мы где-то
  // потеряли его нажатия.
  const unknown = (rows: { value: number }[]) => {
    if (contactsClicks === undefined || !rows.length) return 0;
    const known = rows.reduce((sum, row) => sum + row.value, 0);
    return Math.max(contactsClicks - known, 0);
  };
  const unknownFirst = unknown(firstRows);

  return (
    <Card
      title="Как с вами связываются"
      hint="На какой контакт нажимали. Считаются нажатия, а не разговоры: что было дальше в телефоне или мессенджере, мы не видим."
      aside={
        <div className="text-right">
          <p className="text-[32px] font-bold leading-none text-neutral-text">
            {num(contactsClicks)}
          </p>
          <p className="mt-1 text-xs text-neutral-text-secondary">
            нажатий на контакты
          </p>
        </div>
      }
    >
      <div className="mt-5">
        <ColumnLabel>{byContact ? "Какой контакт" : "Каким каналом"}</ColumnLabel>
        <BarList
          rows={firstRows}
          empty="Канал связи приложение начало присылать не сразу, у старых нажатий его нет."
        />
        {unknownFirst ? (
          <p className="mt-3 text-[12.5px] leading-relaxed text-neutral-text-secondary">
            Ещё {num(unknownFirst)} нажатий сюда не попали: старые версии
            приложения не присылали, на что именно нажали. Это не потерянные
            нажатия, они посчитаны в числе справа.
          </p>
        ) : null}
        {byContact ? (
          <p className="mt-3 text-[12.5px] leading-relaxed text-neutral-text-secondary">
            Названия берутся из контактов вашего профиля. Переименуете там,
            изменится и здесь, история не раздвоится.
          </p>
        ) : null}
      </div>

      {/* Единственное, что добавляла к каналам колонка «Что сделали», и только
          про телефон. Отдельным блоком, а не строкой в списке: это не ещё один
          канал, а вывод по одному из них. */}
      {reveal ? (
        <div className="mt-5 rounded-lg bg-[#f9fafb] p-4">
          <p className="text-sm font-bold text-neutral-text">
            Номер раскрыли {num(reveal)} раз, из них нажали «позвонить»{" "}
            {num(call)}
          </p>
          <p className="mt-1.5 text-[12.5px] leading-relaxed text-neutral-text-secondary">
            Разрыв между этими числами это обычная картина, а не поломка.
            Номер чаще переписывают и звонят из телефона, мимо приложения. У
            мессенджеров и сайта такого разрыва не бывает: там нажатие сразу
            открывает ссылку, и раскрывать нечего.
          </p>
        </div>
      ) : null}
    </Card>
  );
}

const AUDIENCE_TABS = [
  { value: "city" as const, label: "Города" },
  { value: "platform" as const, label: "Устройства" },
];

const SCOPE_TABS = [
  { value: "products" as const, label: "Товары" },
  { value: "profile" as const, label: "Профиль" },
  { value: "video_posts" as const, label: "Видео" },
];

const AUDIENCE_HINT: Record<"city" | "platform", string> = {
  city: "Город тот, который человек выбрал в приложении. По карте мы его не определяем. У кого город не выбран, показы идут без него.",
  platform: "С какого устройства смотрели. Сайт сюда не попадает: числа шлёт только приложение.",
};

/**
 * Города и устройства.
 *
 * Разрез считается по набору объектов, поэтому переключатель «Товары / Профиль
 * / Видео» — не украшение: у одной компании весь трафик на товарах, у другой на
 * профиле, и один зашитый разрез половине показывал бы пустоту.
 */
export function AudiencePanel({
  companyId,
  days,
  initial,
  initialCityNames,
}: {
  companyId: number;
  days: number;
  initial: BreakdownResponse | null;
  initialCityNames: Record<string, string>;
}) {
  const [dimension, setDimension] = useState<Extract<Dimension, "city" | "platform">>(
    "city",
  );
  const [scope, setScope] = useState<Scope>("products");
  const [data, setData] = useState<BreakdownResponse | null>(initial);
  const [cityNames, setCityNames] =
    useState<Record<string, string>>(initialCityNames);
  const [busy, setBusy] = useState(false);

  // Первый прогон пропускаем: ровно этот разрез уже приехал с сервера.
  const skip = useRef(true);

  useEffect(() => {
    if (skip.current) {
      skip.current = false;
      return;
    }
    let alive = true;
    setBusy(true);
    fetchBreakdown(companyId, days, dimension, scope)
      .then((next) => {
        if (alive) setData(next);
      })
      .catch((error) => {
        console.error("analytics:", error);
        if (alive) setData(null);
      })
      .finally(() => {
        if (alive) setBusy(false);
      });
    return () => {
      alive = false;
    };
  }, [companyId, days, dimension, scope]);

  // Имена городов сервер прислал только для первого кадра — их ровно столько,
  // сколько было строк на экране. Переключив разрез, можно наткнуться на id,
  // которого в этом словаре нет; тогда справочник тянется целиком, один раз за
  // жизнь страницы. Тянуть его сразу значило бы возить сотни городов ради пяти
  // строк, которые обычно и так подписаны.
  const cityFetch = useRef(false);
  useEffect(() => {
    if (dimension !== "city" || cityFetch.current || !data) return;
    const missing = data.total.some(
      (row) => row.value && cityNames[row.value] === undefined,
    );
    if (!missing) return;

    cityFetch.current = true;
    fetchCityNames()
      .then(setCityNames)
      .catch((error) => console.error("analytics:", error));
  }, [dimension, data, cityNames]);

  const rows = breakdownRows(data?.total, dimension, cityNames);

  return (
    <Card
      title="Города и устройства"
      hint={AUDIENCE_HINT[dimension]}
      aside={
        <SegmentedControl
          ariaLabel="Измерение"
          options={AUDIENCE_TABS}
          value={dimension}
          onChange={setDimension}
          size="sm"
        />
      }
    >
      <div className="mt-4">
        <SegmentedControl
          ariaLabel="По каким объектам"
          options={SCOPE_TABS}
          value={scope}
          onChange={setScope}
          size="sm"
        />
      </div>

      <div
        className={`mt-5 transition-opacity ${busy ? "opacity-60" : ""}`}
        aria-busy={busy}
      >
        <BarList
          rows={rows}
          empty="За этот период по этим объектам событий с таким признаком не было."
        />
      </div>

      <p className="mt-4 text-[12.5px] leading-relaxed text-neutral-text-secondary">
        Города и устройства считаются отдельно друг от друга. Поэтому узнать,
        сколько показов было из Ростова именно на iPhone, здесь нельзя.
      </p>
    </Card>
  );
}
