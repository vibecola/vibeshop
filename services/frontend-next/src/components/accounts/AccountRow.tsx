"use client";

import { Icon, type IconName } from "@/components/icons";
import { avatarShape, roleLabel, type SavedAccount } from "@/lib/accounts";

/**
 * Строка аккаунта — одна на переключатель кабинета и на страницу входа.
 *
 * Два места, где человек выбирает, под кем войти, обязаны показывать аккаунт
 * одинаково: логотип или портрет, имя, под ним роль и логин. Разойдясь, они
 * заставили бы узнавать один и тот же аккаунт дважды, по двум разным
 * приметам. Текущий аккаунт строкой не бывает: в панели он стоит шапкой, на
 * странице входа его нет вовсе.
 *
 * Логин в подписи не лишний. Две компании одного владельца часто названы
 * почти одинаково («Плитка Центр» и «Плитка Центр опт»), а логины у них
 * разные всегда.
 */

export function AccountAvatar({
  src,
  shape,
  size = "md",
  placeholder,
}: {
  src: string | null;
  shape: "square" | "circle";
  size?: "sm" | "md" | "lg";
  placeholder?: IconName;
}) {
  const box = size === "lg" ? "size-11" : size === "sm" ? "size-8" : "size-9";
  const icon = size === "lg" ? "text-[24px]" : "text-[20px]";
  const round = shape === "circle" ? "rounded-full" : "rounded-lg";
  return (
    <span
      className={`flex ${box} shrink-0 items-center justify-center overflow-hidden border border-gray-100 bg-white ${round}`}
    >
      {src ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={src}
          alt=""
          className={`size-full ${shape === "square" ? "object-contain p-0.5" : "object-cover"}`}
        />
      ) : (
        <Icon
          name={placeholder ?? (shape === "square" ? "storefront" : "person")}
          className={`${icon} text-gray-400`}
        />
      )}
    </span>
  );
}

type RowProps = {
  account: SavedAccount;
  /** Идёт переключение именно сюда: вместо стрелки крутится значок. */
  busy?: boolean;
  /** Идёт переключение куда-то: строки не нажимаются, чтобы не начать второе. */
  disabled?: boolean;
  onPick: () => void;
  /** Нет — крестика нет. */
  onForget?: () => void;
};

export function AccountRow({ account, busy, disabled, onPick, onForget }: RowProps) {
  const shape = avatarShape(account.user_type);
  const hint = account.expired ? "Вход истёк: нужен пароль" : null;

  return (
    <div
      className="group relative flex items-center rounded-xl transition-colors duration-fast hover:bg-gray-50"
    >
      <button
        type="button"
        onClick={onPick}
        disabled={disabled}
        className="flex min-w-0 flex-1 items-center gap-3 rounded-xl px-2.5 py-2 text-left transition-[scale] duration-fast ease-settle enabled:active:scale-[0.98] disabled:cursor-default"
      >
        <span className="relative">
          <AccountAvatar src={account.avatar} shape={shape} />
          {account.expired ? (
            <span className="absolute -right-1 -bottom-1 flex size-4 items-center justify-center rounded-full bg-amber-500 ring-2 ring-white">
              <Icon name="lock" className="text-[10px] text-white" />
            </span>
          ) : null}
        </span>
        <span className="flex min-w-0 flex-1 flex-col">
          <span className="truncate text-sm font-semibold leading-tight text-neutral-text">
            {account.name}
          </span>
          <span
            className={`mt-0.5 truncate text-xs leading-tight ${
              hint ? "text-amber-700" : "text-neutral-text-secondary"
            }`}
          >
            {hint ??
              // Логин повторять незачем, когда им аккаунт и назван: у админа
              // ни компании, ни анкеты.
              (!account.login || account.name === account.login
                ? roleLabel(account.user_type)
                : `${roleLabel(account.user_type)} · ${account.login}`)}
          </span>
        </span>
        {busy ? (
          <Icon name="progress_activity" className="shrink-0 animate-spin text-[20px] text-primary" />
        ) : null}
      </button>

      {onForget && !busy ? (
        // Крестик виден всегда на экране касания и по наведению с мышью:
        // наведения у пальца нет, и спрятанное под ним действие не найти.
        <button
          type="button"
          onClick={onForget}
          disabled={disabled}
          aria-label={`Убрать ${account.name} с этого устройства`}
          title="Убрать с этого устройства"
          className="mr-1 flex size-8 shrink-0 items-center justify-center rounded-lg text-gray-400 transition-[opacity,color,background-color] duration-fast hover:bg-gray-100 hover:text-neutral-text pointer-fine:opacity-0 pointer-fine:group-hover:opacity-100 pointer-fine:focus-visible:opacity-100"
        >
          <Icon name="close" className="text-[18px]" />
        </button>
      ) : null}
    </div>
  );
}
