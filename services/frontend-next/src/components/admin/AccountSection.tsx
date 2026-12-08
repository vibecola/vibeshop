"use client";

import { useEffect, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { usePhone } from "@/components/cabinet/usePhone";
import { Icon } from "@/components/icons";
import { apiFetch } from "@/lib/auth-client";
import { errorFrom, formatDateTime } from "@/lib/company-profile";
import { validateContact } from "@/lib/contacts";
import { buildReferralLink } from "@/lib/referral";
import { useToast } from "@/components/ui/Toast";

/**
 * Управление учётной записью: логин, почта для входа, сброс пароля и (у
 * компании) партнёрская ссылка.
 *
 * Блок один на два админских профиля, компании и специалиста. Вопросы у них
 * дословно одни: чья это учётка, чем в неё входят и как вернуть в неё доступ.
 * Разное — только партнёрская ссылка, и она приезжает необязательными пропами,
 * а не флагом «я профиль компании»: флаг означал бы, что общий файл знает, кто
 * его открыл.
 *
 * Адрес входа виден только админу и намеренно: человек свой логин знает, а
 * админу это единственный способ понять, чью учётку он сейчас правит.
 */

type Props = {
  /**
   * Токен компании для партнёрской ссылки. `undefined` — раздела нет вовсе (у
   * специалиста своей ссылки на приложение не бывает), `null` — api-server его
   * не отдал.
   */
  refToken?: string | null;
  /**
   * Публичный адрес сайта, с которого начинается партнёрская ссылка.
   *
   * Пропом с сервера, а не `window.location.origin`: компонент рендерится и на
   * сервере, и расхождение разметки пришлось бы ровно на строку, которую
   * копируют и вставляют в чужой рекламный кабинет.
   */
  siteOrigin?: string;
  /** Имя пользователя; `null` — вход только по почте. */
  login: string | null;
  /** Почта для входа; `null` — не привязана. */
  loginEmail: string | null;
  userId: number;
  /**
   * Куда сообщить о привязанной почте. Родитель держит карточку целиком, и без
   * этого строка «Логин для входа» осталась бы со старым адресом до
   * перезагрузки страницы.
   */
  onEmailBound?: (email: string) => void;
};

export function AccountSection({
  refToken,
  siteOrigin,
  login,
  loginEmail,
  userId,
  onEmailBound,
}: Props) {
  const [reset, setReset] = useState<{ link: string; expiresAt: string } | null>(null);
  const [resetOpen, setResetOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const phone = usePhone();

  const referral =
    refToken !== undefined && siteOrigin ? buildReferralLink(refToken, siteOrigin) : null;

  async function requestResetToken(forceRegenerate: boolean) {
    setBusy(true);
    try {
      const response = await apiFetch(`/api/admin/users/${userId}/password-reset-token`, {
        method: "POST",
        body: forceRegenerate ? { force_regenerate: true } : {},
      });
      if (!response || !response.ok) {
        toast(await errorFrom(response, "Не удалось создать токен"), "error");
        return;
      }
      const data = (await response.json()) as { token: string; expires_at: string };
      setReset({
        link: `${window.location.origin}/recover-password/${data.token}`,
        expiresAt: data.expires_at,
      });
      setResetOpen(true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <section className="rounded-xl border-2 border-amber-200 bg-amber-50/50 p-4 md:p-6">
        <div className="mb-4 flex items-start gap-3">
          <span className="material-symbols-outlined mt-0.5 shrink-0 text-[22px] text-amber-500">
            shield_person
          </span>
          <div>
            <h3 className="text-base font-bold text-neutral-text">Управление аккаунтом</h3>
            <p className="mt-0.5 text-xs text-neutral-text-secondary">
              Действия доступны только администраторам
            </p>
          </div>
        </div>

        {login ? (
          <Row
            phone={phone}
            className="mb-4"
            icon={<span className="material-symbols-outlined text-lg text-amber-600">badge</span>}
            title={
              <p className="text-xs font-medium text-neutral-text-secondary">Логин для входа</p>
            }
          >
            <p
              className={`mt-0.5 font-mono text-sm font-medium text-neutral-text ${
                phone ? "break-all" : "truncate"
              }`}
            >
              {login}
            </p>
          </Row>
        ) : null}

        <EmailBinding
          phone={phone}
          userId={userId}
          current={loginEmail}
          hasLogin={!!login}
          onBound={onEmailBound}
        />

        {referral ? <ReferralLink phone={phone} link={referral} /> : null}

        <div className="mt-4 flex flex-wrap gap-3">
          <button
            type="button"
            disabled={busy}
            onClick={() => requestResetToken(false)}
            className="flex h-10 items-center gap-2 rounded-lg border border-gray-200 bg-white px-4 text-sm font-medium text-gray-700 transition-all hover:bg-gray-50 active:scale-95 disabled:opacity-60"
          >
            <span className="material-symbols-outlined text-lg">lock_reset</span>
            Сбросить пароль
          </button>
        </div>
      </section>

      {/* Шторка стоит всегда, а не по условию: закрытая она уезжает вниз
          переходом, и жест доводит её до края сам. Ссылка держится до конца
          ухода — стереть её в момент нажатия значило бы показать пустую рамку
          на весь уход. */}
      <ResetLinkSheet
        open={resetOpen}
        link={reset?.link ?? ""}
        expiresAt={reset?.expiresAt ?? ""}
        busy={busy}
        onRegenerate={() => requestResetToken(true)}
        onClose={() => setResetOpen(false)}
      />
    </>
  );
}

/**
 * Строка блока: значок, подпись, пояснение и содержимое.
 *
 * На широком экране — белая карточка со значком слева. На телефоне карточка
 * внутри карточки отдавала содержимому 175 пикселей из 320: две рамки, два
 * отступа и значок. Там строка без рамки, значок стоит в подписи, а поле
 * ввода получает всю ширину секции. Дерево разное, поэтому `phone`, а не
 * медиазапрос: CSS умеет прятать, но не переносить значок в другую строку.
 */
function Row({
  phone,
  icon,
  title,
  hint,
  className = "",
  children,
}: {
  phone: boolean;
  icon: React.ReactNode;
  title: React.ReactNode;
  hint?: React.ReactNode;
  className?: string;
  children: React.ReactNode;
}) {
  if (phone) {
    return (
      <div className={`border-t border-amber-200/70 pt-3.5 ${className}`}>
        <div className="flex items-center gap-1.5">
          {icon}
          {title}
        </div>
        {hint ? <p className="mt-0.5 text-xs text-gray-400">{hint}</p> : null}
        {children}
      </div>
    );
  }
  return (
    <div className={`rounded-xl border border-amber-200 bg-white p-3 ${className}`}>
      <div className="flex items-start gap-3">
        <div className="flex size-9 shrink-0 items-center justify-center rounded-lg border border-amber-200 bg-amber-50">
          {icon}
        </div>
        <div className="min-w-0 flex-1">
          {title}
          {hint ? <p className="mt-0.5 text-xs text-gray-400">{hint}</p> : null}
          {children}
        </div>
      </div>
    </div>
  );
}

/**
 * Привязка почты к учётной записи.
 *
 * Ручка `PUT /api/admin/users/{id}/email` пишет адрес сразу, без кода и без
 * письма: человек подтверждает владение ящиком кодом, админ подтверждает его
 * своим решением. Свой путь со всеми проверками у человека остаётся на
 * `/account`, и сервер держит обе двери одним методом сервиса, чтобы «свободен
 * ли адрес» не отвечалось по-разному в двух местах.
 *
 * Отвязки здесь нет намеренно: у аккаунта без имени пользователя почта
 * остаётся единственным способом войти, и кнопка «снять» отрезала бы вход.
 * Поэтому пустое поле не отправляется, а не отправляет `null`.
 */
function EmailBinding({
  phone,
  userId,
  current,
  hasLogin,
  onBound,
}: {
  phone: boolean;
  userId: number;
  current: string | null;
  hasLogin: boolean;
  onBound?: (email: string) => void;
}) {
  const [value, setValue] = useState(current ?? "");
  const [busy, setBusy] = useState(false);
  const toast = useToast();

  // Карточку профиля перезагружает родитель, и после сохранения приезжает уже
  // новый адрес. Без синхронизации поле осталось бы с набранным текстом даже
  // после отмены правок соседней кнопкой.
  useEffect(() => {
    setValue(current ?? "");
  }, [current]);

  const trimmed = value.trim();
  const changed = trimmed.toLowerCase() !== (current ?? "").toLowerCase();
  const valid = validateContact("email", trimmed) === null && !!trimmed;

  async function bind() {
    setBusy(true);
    try {
      const response = await apiFetch(`/api/admin/users/${userId}/email`, {
        method: "PUT",
        body: { email: trimmed },
      });
      if (!response || !response.ok) {
        toast(await errorFrom(response, "Не удалось привязать почту"), "error");
        return;
      }
      const data = (await response.json()) as { email: string };
      onBound?.(data.email);
      toast(current ? "Почта изменена" : "Почта привязана", "success");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Row
      phone={phone}
      className="mb-4"
      icon={<Icon name="mail" className="text-lg text-amber-600" />}
      title={
        <label
          htmlFor={`account-email-${userId}`}
          className="block text-xs font-medium text-neutral-text-secondary"
        >
          Почта для входа
        </label>
      }
      hint={
        current
          ? "По ней входят и восстанавливают пароль."
          : hasLogin
            ? "Почты нет. Сейчас вход только по логину и паролю."
            : "Почты нет. Восстановить пароль самостоятельно не получится."
      }
    >
      <div className="mt-2 flex flex-col gap-2 sm:flex-row">
        <input
          id={`account-email-${userId}`}
          type="email"
          inputMode="email"
          autoComplete="off"
          value={value}
          maxLength={255}
          placeholder="mail@example.com"
          onChange={(event) => setValue(event.target.value)}
          className="min-w-0 flex-1 rounded-lg border border-gray-200 bg-[#f6f7f8] px-3 py-2.5 font-mono text-sm text-neutral-text focus:outline-none focus:ring-2 focus:ring-primary/40"
        />
        <button
          type="button"
          // Кнопка гаснет на пустом поле и на неизменённом адресе: первое
          // прочиталось бы как «снять почту», второго сервер и так не
          // сделает.
          disabled={busy || !changed || !valid}
          onClick={bind}
          className="flex shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-lg bg-primary px-4 py-2.5 text-sm font-semibold text-white transition-[background-color,scale] duration-fast ease-settle hover:bg-primary-dark active:scale-95 disabled:opacity-50"
        >
          <Icon
            name={busy ? "progress_activity" : "link"}
            className={`text-lg ${busy ? "animate-spin" : ""}`}
          />
          {current ? "Сменить" : "Привязать"}
        </button>
      </div>
      {changed && trimmed && !valid ? (
        <p className="mt-1.5 text-xs text-red-500">Проверьте адрес почты.</p>
      ) : null}
    </Row>
  );
}

/**
 * Партнёрская ссылка AppMetrica с зашитыми `ref` и `company_name`.
 *
 * Ссылка ведёт в трекер, а не на сайт: по клику AppMetrica отправляет человека
 * в стор, а после установки возвращает нам постбэк с этими двумя параметрами —
 * только по ним установка и связывается с компанией
 * (api-server/docs/appmetrica-postback.md). Поэтому копировать надо целиком: без
 * параметров установка попадёт в общую корзину «компания неизвестна».
 */
function ReferralLink({ phone, link }: { phone: boolean; link: string }) {
  const [copied, setCopied] = useState(false);
  const toast = useToast();

  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(false), 2000);
    return () => clearTimeout(timer);
  }, [copied]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(link);
      setCopied(true);
    } catch {
      // clipboard недоступен без https и в старых браузерах — ссылка тут же
      // видна в поле, и её можно выделить руками.
      toast("Не удалось скопировать. Выделите ссылку и скопируйте вручную.", "error");
    }
  }

  return (
    <Row
      phone={phone}
      icon={<span className="material-symbols-outlined text-lg text-amber-600">share</span>}
      title={
        <p className="text-xs font-medium text-neutral-text-secondary">
          Реферальная ссылка на приложение
        </p>
      }
      hint="Переходы и установки по ней засчитываются этой компании."
    >
      <div className="mt-2 flex flex-col gap-2 sm:flex-row">
        <input
          type="text"
          readOnly
          value={link}
          aria-label="Реферальная ссылка"
          onFocus={(event) => event.target.select()}
          className="min-w-0 flex-1 truncate rounded-lg border border-gray-200 bg-[#f6f7f8] px-3 py-2.5 font-mono text-sm text-neutral-text focus:outline-none focus:ring-2 focus:ring-primary/40"
        />
        <button
          type="button"
          onClick={copy}
          className="flex shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-lg bg-primary px-4 py-2.5 text-sm font-semibold text-white transition-[background-color,scale] duration-fast ease-settle hover:bg-primary-dark active:scale-95"
        >
          <span className="material-symbols-outlined text-lg">
            {copied ? "check" : "content_copy"}
          </span>
          {copied ? "Скопировано" : "Скопировать"}
        </button>
      </div>
    </Row>
  );
}

/**
 * Одноразовая ссылка для смены пароля.
 *
 * Поверхность — общая шторка кабинета (`components/cabinet/BottomSheet`): на
 * телефоне снизу, выше 768px диалог посреди экрана. Своя рамка здесь была
 * копией той же двери, причём без замка прокрутки: страница профиля за окном
 * прокручивалась вместе с ним.
 */
function ResetLinkSheet({
  open,
  link,
  expiresAt,
  busy,
  onRegenerate,
  onClose,
}: {
  open: boolean;
  link: string;
  expiresAt: string;
  busy: boolean;
  onRegenerate: () => void;
  onClose: () => void;
}) {
  const [copied, setCopied] = useState(false);
  const toast = useToast();

  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(false), 2000);
    return () => clearTimeout(timer);
  }, [copied]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(link);
      setCopied(true);
    } catch {
      toast("Не удалось скопировать. Выделите ссылку и скопируйте вручную.", "error");
    }
  }

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title="Ссылка для смены пароля"
      subtitle="Действует 24 часа, срабатывает один раз"
      footer={
        <div className="flex items-center justify-between gap-3">
          <span className="flex min-w-0 items-center gap-1.5 text-xs text-neutral-text-secondary">
            <Icon name="schedule" className="shrink-0 text-base" />
            <span className="truncate">Истекает: {formatDateTime(expiresAt)}</span>
          </span>
          <button
            type="button"
            disabled={busy}
            onClick={onRegenerate}
            className="flex shrink-0 items-center gap-1.5 rounded-lg border border-gray-200 bg-white px-4 py-2 text-sm font-medium text-gray-600 transition-[background-color,scale] duration-fast ease-settle hover:bg-gray-50 active:scale-95 disabled:opacity-60"
          >
            <Icon
              name={busy ? "progress_activity" : "refresh"}
              className={`text-lg ${busy ? "animate-spin" : ""}`}
            />
            {busy ? "Создание..." : "Сгенерировать новый"}
          </button>
        </div>
      }
    >
      <div className="flex flex-col gap-4">
        <p className="text-sm text-neutral-text-secondary">
          Передайте эту ссылку пользователю любым способом. Ссылка действует{" "}
          <strong className="text-neutral-text">24 часа</strong> и может быть использована только
          один раз.
        </p>
        <div className="flex flex-col gap-2 sm:flex-row">
          <input
            type="text"
            readOnly
            value={link}
            aria-label="Ссылка для смены пароля"
            onFocus={(event) => event.target.select()}
            className="min-w-0 flex-1 truncate rounded-lg border border-gray-200 bg-[#f6f7f8] px-3 py-2.5 font-mono text-sm text-neutral-text focus:outline-none focus:ring-2 focus:ring-primary/40"
          />
          <button
            type="button"
            onClick={copy}
            className="flex h-11 shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-lg bg-primary px-4 text-sm font-semibold text-white transition-[background-color,scale] duration-fast ease-settle hover:bg-primary-dark active:scale-95"
          >
            <Icon name={copied ? "check" : "content_copy"} className="text-lg" />
            {copied ? "Скопировано" : "Скопировать"}
          </button>
        </div>
      </div>
    </BottomSheet>
  );
}
