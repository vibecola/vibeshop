"use client";

import { useEffect, useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { Icon } from "@/components/icons";
import { useToast } from "@/components/ui/Toast";
import {
  phonePretty,
  searchCustomerOrders,
  type OrderDetail,
  type OtherOrderPreview,
} from "@/lib/orders";

import { OrderTicket } from "./OrderTicket";

/**
 * «Все заказы клиента» с поиском по составу.
 *
 * Ищет api-server (`/customer-orders?q=`) по артикулу и названию товара внутри
 * заказов этого клиента — не Typesense: заказов там нет, и появиться они не
 * должны.
 *
 * Запрос короче двух символов не отправляется: по одной букве ответ — это почти
 * весь список клиента, отсортированный случайно с точки зрения спрашивающего.
 * Оригинал в этом месте показывал подсказку и оставлял прошлую выдачу на
 * экране; здесь она тоже остаётся — стирать её значит мигать пустотой на каждой
 * первой букве.
 *
 * Поверхность — общая шторка кабинета (`components/cabinet/BottomSheet`): на
 * телефоне снизу, выше 768px диалог посреди экрана. Своя рамка здесь была
 * копией той же двери, но со своим затемнением, своим Escape и без замка
 * прокрутки под собой. Строка поиска стоит в `toolbar`, а не в теле: список
 * заказов клиента длиннее экрана, и в теле она уезжала бы вверх ровно тогда,
 * когда ею пользуются.
 *
 * Шторка не размонтируется: она уезжает вниз переходом, а жест доводит её до
 * края сам. Поэтому запрос сторожит `open` — пока в неё не заглянули, заказы
 * клиента никому не нужны.
 */

const MIN_QUERY = 2;

export function CustomerOrdersSheet({
  open,
  order,
  onClose,
  onOpenOrder,
}: {
  open: boolean;
  order: OrderDetail;
  onClose: () => void;
  onOpenOrder: (id: number) => void;
}) {
  const showToast = useToast();
  const [text, setText] = useState("");
  const [applied, setApplied] = useState("");
  const [orders, setOrders] = useState<OtherOrderPreview[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loaded, setLoaded] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const seq = useRef(0);

  useEffect(() => {
    if (open) inputRef.current?.focus();
  }, [open]);

  // Закрыли — поиск сбрасывается: вернувшись за другим заказом, человек видит
  // весь список, а не остаток прошлого запроса.
  useEffect(() => {
    if (!open) setText("");
  }, [open]);

  // Дебаунс ввода. Слишком короткий запрос не уезжает вовсе — но и не стирает
  // уже показанное.
  useEffect(() => {
    const trimmed = text.trim();
    if (trimmed.length === 1) return;
    const timer = setTimeout(() => setApplied(trimmed), 300);
    return () => clearTimeout(timer);
  }, [text]);

  useEffect(() => {
    if (!open) return;
    let alive = true;
    const my = ++seq.current;
    setLoading(true);
    searchCustomerOrders(order.id, applied)
      .then((data) => {
        if (!alive || my !== seq.current) return;
        setOrders(data.orders ?? []);
        setTotal(data.total_count ?? 0);
        setLoaded(true);
      })
      .catch(() => {
        if (!alive || my !== seq.current) return;
        showToast("Не удалось загрузить заказы клиента", "error");
      })
      .finally(() => {
        if (alive && my === seq.current) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [open, order.id, applied, showToast]);

  const trimmed = text.trim();
  const hint =
    trimmed.length === 1
      ? "Введите ещё хотя бы один символ."
      : trimmed
        ? "Поиск по артикулу и названию товаров."
        : "Все заказы клиента, новые сверху.";

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      wide
      title="Заказы клиента"
      subtitle={order.customer_name || phonePretty(order.phone)}
      toolbar={
        <>
          <div className="relative">
            <Icon name="search" className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[20px] text-gray-400" />
            <input
              ref={inputRef}
              type="text"
              autoComplete="off"
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="Поиск по артикулу или названию товара…"
              className="w-full rounded-xl border-none bg-[#f0f2f4] py-2.5 pl-10 pr-10 text-sm text-[#111418] placeholder-[#94a3b8] transition-all focus:bg-white focus:outline-none focus:ring-2 focus:ring-primary"
            />
            {text ? (
              <button
                type="button"
                onClick={() => {
                  setText("");
                  inputRef.current?.focus();
                }}
                className="absolute right-2 top-1/2 flex size-7 -translate-y-1/2 items-center justify-center rounded-md text-gray-400 hover:bg-gray-100 hover:text-[#111418]"
              >
                <Icon name="close" className="text-[18px]" />
              </button>
            ) : null}
          </div>
          <div className="mt-2 flex items-center justify-between text-[11px] text-[#94a3b8]">
            <span>{hint}</span>
            <span>{total ? `Найдено: ${total}` : ""}</span>
          </div>
        </>
      }
    >
      {loading && !loaded ? (
        <div className="flex items-center justify-center py-12 text-sm text-[#94a3b8]">
          Загрузка…
        </div>
      ) : orders.length ? (
        // Список выходит за отступы тела шторки: строки заказов читаются
        // полосами во всю ширину, у них своё поле и своя верхняя черта.
        <div className="ticket-list ticket-list--sheet -mx-4 -my-4 md:-mx-6 md:-my-5">
          {orders.map((o) => (
            <OrderTicket
              key={o.id}
              order={o}
              query={applied}
              onOpen={(id) => {
                onClose();
                onOpenOrder(id);
              }}
            />
          ))}
        </div>
      ) : (
        <div className="flex flex-col items-center justify-center px-6 py-12 text-center">
          <Icon name="search_off" className="mb-2 text-[48px] text-gray-300" />
          <p className="mb-1 font-semibold text-[#111418]">Ничего не найдено</p>
          <p className="text-sm text-[#617589]">
            Попробуйте другой артикул или часть названия.
          </p>
        </div>
      )}
    </BottomSheet>
  );
}
