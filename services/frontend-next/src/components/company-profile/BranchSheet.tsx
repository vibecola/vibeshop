"use client";

import { useEffect, useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { mapLink, parseCoordinates } from "@/lib/coordinates";
import {
  branchLabel,
  pluralPhones,
  pluralPhonesVerb,
  suggestAddress,
  type AddressSuggestion,
  type Branch,
} from "@/lib/company-profile";

import { FIELD } from "@/components/cabinet/sections";

/**
 * Точка продаж: одна поверхность на оба размера экрана.
 *
 * `BottomSheet` — та же рамка, что у загрузки ролика, формы звонка и вопроса
 * про удаление фото: снизу на телефоне, диалогом посреди экрана выше md. Своё
 * модальное окно здесь было ровно потому, что общей рамки ещё не было; на
 * телефоне оно вставало посреди экрана с полями по 46 пикселей и без края, за
 * который его убирают.
 *
 * Кнопка сохранения включается, только когда адрес выбран из подсказок и у
 * точки есть координаты: без них сервер не определит город, и точка тихо
 * останется «вне городов». Когда DaData знает адрес, но не его координаты
 * (придорожное «тер автодорога …, 2-й км, д 28»), под адресом появляется
 * поле для координат из Яндекс Карт — `lib/coordinates.ts`. Адрес остаётся
 * строкой из подсказки, город сервер выводит из введённой точки.
 *
 * Удаление спрашивает прямо здесь, подменяя подвал, а не вторым окном поверх
 * шторки: диалог над шторкой — две поверхности одна на другой, и непонятно,
 * которая из них закроется первой.
 */

const SUGGEST_DEBOUNCE_MS = 300;

export type BranchPayload = {
  address: { value: string; lat: number; lon: number };
  name: string | null;
};

type Props = {
  open: boolean;
  onClose: () => void;
  /** `null` — создание новой точки. */
  branch: Branch | null;
  /** Сколько номеров привязано к точке: их удалит вместе с ней сервер. */
  phoneCount: number;
  onSave: (branchId: number | null, payload: BranchPayload) => Promise<Branch | null>;
  onDelete: (branchId: number) => Promise<boolean>;
};

export function BranchSheet({
  open,
  onClose,
  branch,
  phoneCount,
  onSave,
  onDelete,
}: Props) {
  const [address, setAddress] = useState(branch?.address ?? "");
  const [name, setName] = useState(branch?.name ?? "");
  const [picked, setPicked] = useState<AddressSuggestion | null>(
    branch
      ? { value: branch.address ?? "", lat: branch.address_lat, lon: branch.address_lon }
      : null,
  );
  /** Координаты руками — только для адреса из подсказки без своих координат. */
  const [coordsText, setCoordsText] = useState("");
  const [suggestions, setSuggestions] = useState<AddressSuggestion[]>([]);
  /** Почему подсказок нет. Пусто — значит сервис ответил. */
  const [suggestError, setSuggestError] = useState("");
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const requestId = useRef(0);

  useEffect(() => {
    function onDocumentClick(event: MouseEvent) {
      if (!containerRef.current?.contains(event.target as Node)) {
        setSuggestions([]);
        setSuggestError("");
      }
    }
    document.addEventListener("click", onDocumentClick);
    return () => document.removeEventListener("click", onDocumentClick);
  }, []);

  // Подсказки просим только когда адрес ещё не выбран: после выбора запрос
  // вернул бы тот же адрес и открыл список поверх готового поля.
  useEffect(() => {
    const query = address.trim();
    if (!query || picked) {
      setSuggestions([]);
      setSuggestError("");
      return;
    }
    const timer = setTimeout(() => {
      const id = ++requestId.current;
      setLoading(true);
      void suggestAddress(query)
        .then((result) => {
          if (id !== requestId.current) return;
          setSuggestions(result.items);
          setSuggestError(result.error);
        })
        .finally(() => {
          if (id === requestId.current) setLoading(false);
        });
    }, SUGGEST_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [address, picked]);

  const editing = branch !== null;
  const current = picked && picked.value === address.trim() ? picked : null;
  const needsCoords = !!current && (current.lat == null || current.lon == null);
  const manual = needsCoords ? parseCoordinates(coordsText) : null;
  const point =
    current?.lat != null && current.lon != null
      ? { lat: current.lat, lon: current.lon }
      : manual?.ok
        ? { lat: manual.lat, lon: manual.lon }
        : null;
  const ready = !!current && point !== null;

  async function save() {
    if (!ready || !picked || !point) return;
    setBusy(true);
    const saved = await onSave(branch?.id ?? null, {
      address: { value: picked.value, ...point },
      name: name.trim() || null,
    });
    setBusy(false);
    if (saved) onClose();
  }

  async function remove() {
    if (!branch) return;
    setBusy(true);
    const ok = await onDelete(branch.id);
    setBusy(false);
    if (ok) onClose();
  }

  const footer = confirmDelete ? (
    <div className="flex gap-2">
      <button
        type="button"
        disabled={busy}
        onClick={() => setConfirmDelete(false)}
        className="h-12 flex-1 rounded-xl border border-gray-200 bg-white text-[15px] font-bold text-gray-700 transition-[scale,background-color] duration-fast ease-out active:scale-[0.98] disabled:opacity-50 md:hover:bg-gray-50"
      >
        Оставить
      </button>
      <button
        type="button"
        disabled={busy}
        onClick={remove}
        className="h-12 flex-1 rounded-xl bg-red-500 text-[15px] font-bold text-white transition-[scale,background-color] duration-fast ease-out active:scale-[0.98] disabled:opacity-60 md:hover:bg-red-600"
      >
        {busy ? "Удаление..." : "Удалить точку"}
      </button>
    </div>
  ) : (
    <div className="flex gap-2.5">
      {editing ? (
        <button
          type="button"
          disabled={busy}
          onClick={() => setConfirmDelete(true)}
          aria-label="Удалить точку продаж"
          className="flex size-12 shrink-0 items-center justify-center rounded-xl border border-red-200 bg-white text-red-500 transition-[scale,background-color] duration-fast ease-out active:scale-95 disabled:opacity-50 md:hover:bg-red-50"
        >
          <span className="material-symbols-outlined text-[19px]">delete</span>
        </button>
      ) : null}
      <button
        type="button"
        disabled={!ready || busy}
        onClick={save}
        className="flex h-12 flex-1 items-center justify-center gap-2 rounded-xl bg-primary text-[15px] font-bold text-white transition-[scale,background-color] duration-fast ease-out enabled:active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-40 md:hover:enabled:bg-blue-600"
      >
        {busy ? "Сохранение..." : editing ? "Сохранить точку" : "Добавить точку"}
      </button>
    </div>
  );

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      dismissible={!busy}
      title={editing ? "Точка продаж" : "Новая точка продаж"}
      subtitle="Город определяется по адресу"
      footer={footer}
    >
      {confirmDelete ? (
        <div className="flex flex-col gap-3">
          <p className="text-[15px] font-bold leading-snug text-neutral-text">
            Удалить «{branch ? branchLabel(branch) : ""}»?
          </p>
          <p className="text-sm leading-relaxed text-neutral-text-secondary">
            Точка и её адрес пропадут из профиля компании.
            {phoneCount
              ? ` Вместе с ней ${pluralPhonesVerb(phoneCount)} ${pluralPhones(phoneCount)}.`
              : ""}
          </p>
        </div>
      ) : (
        <div className="flex flex-col gap-4">
          <div>
            <label
              htmlFor="branch-address"
              className="mb-1.5 block text-[13px] font-bold text-gray-700"
            >
              Адрес <span className="text-red-500">*</span>
            </label>
            <div ref={containerRef} className="relative">
              <span className="material-symbols-outlined pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-xl text-gray-400">
                location_on
              </span>
              <input
                id="branch-address"
                type="text"
                value={address}
                autoComplete="off"
                maxLength={500}
                placeholder="Начните вводить адрес"
                onChange={(event) => {
                  setAddress(event.target.value);
                  setPicked(null);
                }}
                onKeyDown={(event) => {
                  if (event.key === "Escape") {
                    setSuggestions([]);
                    setSuggestError("");
                  }
                }}
                className={`${FIELD} pl-10 pr-10`}
              />
              {loading ? (
                <span className="material-symbols-outlined pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 animate-spin text-lg text-gray-400">
                  progress_activity
                </span>
              ) : null}
              {/* Отказ сервиса стоит на месте списка подсказок: человек ждёт
                  ответа именно здесь, и «ничего не нашлось» на этом месте
                  отправило бы его править верный адрес. */}
              {suggestError ? (
                <p className="mt-1.5 rounded-xl bg-amber-50 px-3 py-2.5 text-[13px] leading-snug text-amber-700">
                  {suggestError} Адрес можно ввести позже, когда подсказки
                  вернутся.
                </p>
              ) : null}
              {suggestions.length > 0 ? (
                <div className="mt-1.5 max-h-64 overflow-y-auto rounded-xl border border-gray-200">
                  {suggestions.map((item, index) => {
                    const noCoords = item.lat == null || item.lon == null;
                    return (
                      <button
                        key={`${item.value}-${index}`}
                        type="button"
                        onMouseDown={(event) => {
                          event.preventDefault();
                          setAddress(item.value);
                          setPicked(item);
                          setSuggestions([]);
                          setSuggestError("");
                          setCoordsText("");
                        }}
                        className="flex min-h-[52px] w-full items-center gap-2.5 border-b border-gray-100 px-3 text-left transition-colors last:border-0 md:hover:bg-gray-50"
                      >
                        <span className="material-symbols-outlined shrink-0 text-lg text-gray-400">
                          location_on
                        </span>
                        <span className="min-w-0 text-[15px] leading-snug text-gray-700">
                          {item.value}
                          {noCoords ? (
                            <span className="text-xs text-amber-500"> · без координат</span>
                          ) : null}
                        </span>
                      </button>
                    );
                  })}
                </div>
              ) : null}
            </div>
            {needsCoords ? null : (
              <p className="mt-1.5 text-xs leading-snug text-gray-400">
                Выберите адрес из подсказок: координаты подставятся сами.
              </p>
            )}
          </div>

          {/* DaData знает адрес, но не знает, где он стоит: придорожные
              «км» и дома, которых нет в ФИАС. Уточнять улицу бесполезно —
              адрес уже полный, — поэтому точку берут из карт руками. */}
          {needsCoords ? (
            <div>
              <label
                htmlFor="branch-coords"
                className="mb-1.5 block text-[13px] font-bold text-gray-700"
              >
                Координаты точки <span className="text-red-500">*</span>
              </label>
              <p className="mb-2 rounded-xl bg-amber-50 px-3 py-2.5 text-[13px] leading-snug text-amber-700">
                Адрес найден, но где он на карте, сервис адресов не знает. Откройте{" "}
                <a
                  href="https://yandex.ru/maps/"
                  target="_blank"
                  rel="noopener noreferrer"
                  className="font-bold underline"
                >
                  Яндекс Карты
                </a>
                , нажмите на здание и скопируйте координаты из карточки места.
              </p>
              <input
                id="branch-coords"
                type="text"
                inputMode="text"
                value={coordsText}
                autoComplete="off"
                maxLength={2000}
                placeholder="47.290363, 39.527542"
                onChange={(event) => setCoordsText(event.target.value)}
                className={FIELD}
              />
              {manual?.ok ? (
                <p className="mt-1.5 text-xs leading-snug text-gray-500">
                  {manual.swapped ? "Поменяли местами: широта" : "Широта"} {manual.lat},
                  долгота {manual.lon} ·{" "}
                  <a
                    href={mapLink(manual.lat, manual.lon)}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="font-bold text-primary"
                  >
                    проверить на карте
                  </a>
                </p>
              ) : manual ? (
                <p className="mt-1.5 text-xs leading-snug text-red-500">{manual.error}</p>
              ) : (
                <p className="mt-1.5 text-xs leading-snug text-gray-400">
                  Два числа через запятую или ссылка на точку.
                </p>
              )}
            </div>
          ) : null}

          <div>
            <label
              htmlFor="branch-name"
              className="mb-1.5 block text-[13px] font-bold text-gray-700"
            >
              Название точки
            </label>
            <input
              id="branch-name"
              type="text"
              value={name}
              maxLength={100}
              placeholder="Напр.: Главный офис, склад"
              onChange={(event) => setName(event.target.value)}
              className={FIELD}
            />
            <p className="mt-1.5 text-xs leading-snug text-gray-400">
              Необязательно. Без названия точку подписывает адрес.
            </p>
          </div>

          {editing && phoneCount ? (
            <div className="flex items-start gap-2.5 rounded-xl border border-gray-100 bg-gray-50 p-3">
              <span className="material-symbols-outlined mt-0.5 shrink-0 text-lg text-gray-400">
                call
              </span>
              <p className="text-xs leading-snug text-neutral-text-secondary">
                К этой точке привязано {pluralPhones(phoneCount)}. Номера правятся в
                блоке «Телефоны».
              </p>
            </div>
          ) : null}
          {/* Город точки не вводится — сервер определяет его по координатам адреса. */}
        </div>
      )}
    </BottomSheet>
  );
}
