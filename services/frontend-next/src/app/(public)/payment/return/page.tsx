import type { Metadata } from "next";

import { Icon } from "@/components/icons";
import { AuthShell } from "@/components/site/AuthShell";
import { rublesExact } from "@/lib/format";

/**
 * Возвратная страница эквайринга — порт
 * services/frontend/templates/payment_return.html.
 *
 * Обычно этот адрес перехватывает нативное приложение: `/payment/*` объявлен
 * universal link в apple-app-site-association. Сюда попадают те, у кого
 * перехват не сработал, поэтому страница обязана объясниться словами и ничего
 * не требовать: увести человека обратно в приложение программно нельзя.
 *
 * Банк присылает один адрес на оба исхода, а сам исход кладёт в параметры
 * (`Success`, `ErrorCode`, `Amount`), поэтому страница одна, а не пара
 * success/fail. Разбирает их сервер: клиентского состояния здесь нет вовсе,
 * ответ целиком определяется строкой запроса.
 *
 * Сессии у страницы нет и быть не должно. Возврат из банка приходит в тот
 * браузер, который открыл платёж, а это может быть системный webview без куки
 * кабинета; спрашивать «кто пришёл» значило бы показать вошедшему исход, а
 * остальным вход вместо ответа. Ничего личного здесь и не печатается, кроме
 * суммы, которую принёс сам банк.
 */

type Query = Record<string, string | string[] | undefined>;

/** Повтор параметра в адресе — берём первый, как это делает `QueryParams.get` у FastAPI. */
function first(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

/**
 * Успех — это ДВА условия сразу, а не одно.
 *
 * `Success=true` без `ErrorCode=0` банк присылает и на частичных сценариях,
 * поэтому оба параметра проверяются вместе. Отсутствующий `ErrorCode`
 * считается нулём: так же читал его оригинал, и так же ведёт себя банк, когда
 * ошибки не было.
 *
 * Любое сомнение трактуется как неуспех: «оплата не прошла» при списанных
 * деньгах человек проверит в приложении через минуту, а «оплата прошла» при
 * отклонённом платеже он не проверит вовсе.
 */
function isPaid(query: Query): boolean {
  return (
    first(query.Success)?.toLowerCase() === "true" &&
    (first(query.ErrorCode) ?? "0") === "0"
  );
}

/**
 * Сумма приходит в копейках целым числом. Считаем её из целого, а не делением
 * с округлением: деньги на экране обязаны совпадать с деньгами в чеке до
 * копейки, а `money()` из `lib/format.ts` округляет до рублей и здесь не
 * годится.
 *
 * Само форматирование живёт в `rublesExact` из `lib/format.ts` — там же, где
 * его берёт раздел платежей в админке. Здесь остаётся то, чего в общей функции
 * быть не должно: разбор строки запроса. Число сюда приносит банк через адрес,
 * а не наш сервер, и доверять ему как числу нельзя.
 *
 * Ноль и мусор дают null — тогда сумма просто не называется. Врать о сумме
 * хуже, чем промолчать о ней.
 */
function amountRub(raw: string | undefined): string | null {
  if (!raw || !/^\d+$/.test(raw.trim())) return null;
  const kopecks = Number(raw.trim());
  if (!Number.isSafeInteger(kopecks) || kopecks <= 0) return null;

  return rublesExact(kopecks);
}

export async function generateMetadata({
  searchParams,
}: {
  searchParams: Promise<Query>;
}): Promise<Metadata> {
  const paid = isPaid(await searchParams);
  return {
    title: {
      absolute: paid ? "Оплата прошла — Благоустрой" : "Оплата не прошла — Благоустрой",
    },
    // В индексе странице делать нечего: исход и сумма лежат в адресе, и
    // попавший в выдачу URL — это чужой платёж на витрине. `/payment/` уже
    // стоит в Disallow (`lib/public-pages.ts`), заголовок X-Robots-Tag
    // добавляет next.config.ts, мета здесь — третий барьер. На половине
    // FastAPI все три ставил middleware `mark_noindex`, до которого запрос
    // сюда больше не доходит.
    robots: { index: false, follow: false },
  };
}

// Страница целиком — функция строки запроса, кэшировать её нечего.
export const dynamic = "force-dynamic";

export default async function PaymentReturnPage({
  searchParams,
}: {
  searchParams: Promise<Query>;
}) {
  const query = await searchParams;
  const paid = isPaid(query);
  const amount = paid ? amountRub(first(query.Amount)) : null;

  return (
    <AuthShell>
      <div className="overflow-hidden rounded-xl border border-neutral-border bg-neutral-surface shadow-xl dark:border-gray-700 dark:bg-[#1a2632]">
        <div className="flex flex-col items-center gap-4 px-5 py-7 text-center sm:px-8 sm:py-9">
          <div
            className={`flex h-16 w-16 items-center justify-center rounded-2xl ${
              paid
                ? "bg-green-100 dark:bg-green-900/40"
                : "bg-red-100 dark:bg-red-900/40"
            }`}
          >
            <Icon
              name={paid ? "check_circle" : "error"}
              className={`text-[32px] ${paid ? "text-green-600" : "text-red-500"}`}
            />
          </div>

          <div>
            <h1 className="mb-2 text-xl leading-tight font-black tracking-[-0.02em] text-neutral-text sm:text-2xl dark:text-white">
              {paid ? "Оплата прошла" : "Оплата не прошла"}
            </h1>
            <p className="text-[13px] leading-relaxed text-neutral-text-secondary sm:text-sm dark:text-gray-400">
              {paid ? (
                // Без суммы «Обновится в течение минуты» остаётся без
                // подлежащего: в оригинале это предложение начиналось с
                // баланса, и когда банк суммы не прислал, читать его было не о
                // чем.
                amount ? (
                  <>Баланс пополнен на {amount}&nbsp;₽. Обновится в течение минуты.</>
                ) : (
                  <>Баланс обновится в течение минуты.</>
                )
              ) : (
                // Тире из оригинала убрано по правилу о тексте: в узкой
                // карточке оно переносится в начало строки и читается как
                // маркер списка.
                <>Платёж отклонён или отменён. Деньги не списаны. Попробуйте ещё раз.</>
              )}
            </p>
          </div>

          {/* Подсказка, а не кнопка: вернуть человека в приложение страница не
              может. Ссылка «назад» тут увела бы его на страницу банка. */}
          <p className="flex items-center justify-center gap-1.5 text-[13px] text-neutral-text-secondary sm:text-sm dark:text-gray-400">
            <Icon name="arrow_back" className="text-[18px]" />
            Вернитесь в приложение
          </p>
        </div>
      </div>
    </AuthShell>
  );
}
