/**
 * `/r/{ref}` — партнёрская ссылка компании: считаем переход и уводим в
 * AppMetrica.
 *
 * ============================================================
 * Что здесь появилось и чего это стоит
 * ============================================================
 *
 * Ссылку раньше копировали сразу на трекер AppMetrica. Установки по ней
 * считаются постбэком, а переходы не считает никто: `ref` для AppMetrica —
 * чужой проброшенный параметр, и в её кабинете клики видны только по трекеру
 * целиком. Этот роут даёт недостающий знаменатель — см. src/lib/referral.ts и
 * миграцию 025 сервиса аналитики.
 *
 * Цена — доступность: прежняя ссылка вела в Яндекс напрямую и работала при
 * лежащем сайте, теперь наш аптайм стал аптаймом всех партнёрских креативов.
 * Отсюда главное правило этого файла: **редирект отдаётся всегда**. Ни
 * неизвестный токен, ни молчащий api-server, ни упавшая mydb не превращаются в
 * страницу с ошибкой — в худшем случае теряется подпись компании в ссылке, а
 * сама установка привяжется всё равно: её компанию разрешает постбэк, отдельно
 * и позже.
 *
 * ============================================================
 * Почему ответ api-server всё-таки ждём
 * ============================================================
 *
 * Событие можно было бы отправить и не дожидаясь (процесс живёт, это обычный
 * Node в контейнере, а не serverless). Но `company_name` нужен ДО редиректа —
 * он едет в ссылку, — так что один запрос делает оба дела сразу. Ждём его с
 * коротким таймаутом: внутри docker-сети это единицы миллисекунд, а верхняя
 * граница выбрана так, чтобы задержка редиректа осталась незаметной. Не успел —
 * уводим без подписи, потому что человек на том конце ждёт магазин, а не нас.
 *
 * Бот-фильтра здесь нет намеренно. Мессенджеры разворачивают ссылки
 * превьюшниками, и часть переходов заведомо не люди — но отсев, написанный
 * вслепую, вырежет заодно и живых. Сначала смотрим, кто к нам ходит: UA
 * сохраняется сырым (см. миграцию 025), решение по нему принимается потом.
 */
import { isIos, storeRedirect, type Platform } from "@/lib/appstore";
import { INTERNAL_API_BASE_URL } from "@/lib/env";
import { buildAppmetricaLink, REF_TOKEN_RE, slugifyCompanyName } from "@/lib/referral";

// Ответ зависит от User-Agent и меняет данные — кэшировать нечего.
export const dynamic = "force-dynamic";

/**
 * Потолок ожидания api-server. Внутри docker-сети запрос занимает единицы
 * миллисекунд; эта граница нужна на случай, когда api-server не отвечает
 * вовсе — тогда переход не запишется, но человек уедет в магазин почти без
 * задержки.
 */
const CLICK_TIMEOUT_MS = 700;

type ClickResponse = { company_id: number | null; company_name: string };

function platformFrom(userAgent: string): Platform {
  if (isIos(userAgent)) return "ios";
  if (userAgent.includes("Android")) return "android";
  return "desktop";
}

/**
 * Записать переход и узнать название компании.
 *
 * `null` означает «не узнали» — и это не то же самое, что «компании нет»:
 * ссылка всё равно откроется, просто без подписи. Различать эти два случая
 * здесь незачем, потому что делать с ними надо одно и то же.
 */
async function recordClick(
  ref: string,
  platform: Platform,
  userAgent: string,
): Promise<ClickResponse | null> {
  try {
    const response = await fetch(`${INTERNAL_API_BASE_URL}/api/am-click`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ref,
        // Ключ дедупликации на стороне воркера: пачку, не успевшую
        // подтвердиться до рестарта, он перечитает, и без ключа переход
        // посчитался бы дважды.
        click_uid: crypto.randomUUID(),
        platform,
        user_agent: userAgent,
        clicked_ts: Date.now(),
      }),
      signal: AbortSignal.timeout(CLICK_TIMEOUT_MS),
      cache: "no-store",
    });
    if (!response.ok) return null;
    return (await response.json()) as ClickResponse;
  } catch {
    // Таймаут, недоступный api-server, битый JSON — ссылка партнёра важнее
    // строки в отчёте.
    return null;
  }
}

export async function GET(
  request: Request,
  { params }: { params: Promise<{ ref: string }> },
) {
  const { ref } = await params;
  // По коротким ссылкам ходят сканеры и переборщики: до api-server такое
  // пускать незачем, а 404 здесь честен — это не ссылка, а мусор в адресе.
  if (!REF_TOKEN_RE.test(ref)) {
    return new Response("Not Found", {
      status: 404,
      headers: { "Cache-Control": "no-store" },
    });
  }

  const userAgent = request.headers.get("user-agent") ?? "";
  const info = await recordClick(ref, platformFrom(userAgent), userAgent);

  // Подпись ставим, только когда компания известна: slugifyCompanyName без
  // настоящего id подставил бы запасное `company_0`, то есть выдумал бы
  // компанию с несуществующим номером в чужом рекламном кабинете.
  const companyName =
    info && info.company_id
      ? slugifyCompanyName(info.company_name, info.company_id)
      : "";

  return storeRedirect(buildAppmetricaLink(ref, companyName));
}
