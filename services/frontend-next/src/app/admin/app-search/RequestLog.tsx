"use client";

import { usePhone } from "@/components/cabinet/usePhone";

/**
 * Журнал запросов вкладки: номер, страница, код, время, сколько пришло и
 * сколько найдено. Один на товары и на три остальные вкладки — колонки у них
 * те же, и две таблицы разошлись бы в первой же правке.
 *
 * На телефоне — строки, а не таблица: шесть колонок в 320px не помещаются, а
 * таблица с боковой прокруткой прячет код ответа, ради которого журнал и
 * смотрят.
 */

export type RequestLogRow = {
  n: number;
  page: number;
  status: string;
  ok: boolean;
  ms: number;
  items: number;
  found: string;
};

export function RequestLog({ rows }: { rows: RequestLogRow[] }) {
  const phone = usePhone();
  if (rows.length === 0) return null;

  if (phone) {
    return (
      <ul className="flex flex-col divide-y divide-neutral-border text-xs text-neutral-text-secondary">
        {rows.map((row) => (
          <li key={row.n} className="flex flex-wrap gap-x-3 py-2 tabular-nums">
            <span>#{row.n}</span>
            <span>page {row.page}</span>
            <span className={`font-bold ${row.ok ? "text-green-700" : "text-red-600"}`}>
              {row.status}
            </span>
            <span>{row.ms} мс</span>
            <span>hits {row.items}</span>
            <span>found {row.found}</span>
          </li>
        ))}
      </ul>
    );
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-xs text-neutral-text-secondary">
        <thead>
          <tr>
            {["#", "page", "Код", "мс", "hits", "found"].map((head) => (
              <th key={head} className="whitespace-nowrap px-2 py-1 text-left font-semibold">
                {head}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.n} className="border-t border-neutral-border tabular-nums">
              <td className="whitespace-nowrap px-2 py-1">{row.n}</td>
              <td className="whitespace-nowrap px-2 py-1">{row.page}</td>
              <td
                className={`whitespace-nowrap px-2 py-1 font-bold ${row.ok ? "text-green-700" : "text-red-600"}`}
              >
                {row.status}
              </td>
              <td className="whitespace-nowrap px-2 py-1">{row.ms}</td>
              <td className="whitespace-nowrap px-2 py-1">{row.items}</td>
              <td className="whitespace-nowrap px-2 py-1">{row.found}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
