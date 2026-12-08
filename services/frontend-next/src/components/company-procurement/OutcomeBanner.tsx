"use client";

import Link from "next/link";
import { useState } from "react";
import { BTN_LINE, BTN_PRIMARY } from "./field";

import { Icon } from "@/components/icons";
import type { CompanyRequest } from "@/lib/procurement-company";
import { closedLabel, telHref } from "@/lib/procurement-company-logic";

/**
 * Итог заявки для компании, ответившей на неё. Кого выбрали вместо неё, компания
 * не узнаёт: ни имени, ни цены победителя здесь нет и быть не должно.
 */
export function OutcomeBanner({
  request,
}:{ request: CompanyRequest }) {
  switch (request.outcome) {
    case "won":
      return <WonBanner request={request} />;
    case "lost":
      return (
        <Note
          icon="info"
          title="Заявка закрыта"
          text={closedText(request.closed_at)}
        >
          <Link prefetch={false} href="/procurement" className={`${BTN_LINE} max-md:w-full`}>
            К новым заявкам
          </Link>
        </Note>
      );
    case "cancelled":
      return <Note icon="cancel" title="Дизайнер удалил заявку" />;
    default:
      return null;
  }
}

function closedText(closedAt: string | null): string | undefined {
  const day = closedLabel(closedAt);
  return day ? `Закрыта ${day}.` : undefined;
}

function Note({
  icon,
  title,
  text,
  children,
}: {
  icon: "info" | "cancel";
  title: string;
  text?: string;
  children?: React.ReactNode;
}) {
  return (
    <section
      aria-label={title}
      className="flex flex-wrap items-center gap-3 rounded-[20px] border border-[#E4E7EC] bg-[#F7F9FC] p-4 md:flex-nowrap md:gap-4 md:p-5"
    >
      <Icon name={icon} className="shrink-0 self-start text-2xl text-[#4B5563]" />
      <div className="min-w-0 flex-1 basis-[calc(100%-3rem)] md:basis-auto">
        <h2 className="text-[17px] font-bold text-[#14171F]">{title}</h2>
        {text ? <p className="mt-1 text-sm leading-5 text-[#4B5563]">{text}</p> : null}
      </div>
      {children}
    </section>
  );
}

function WonBanner({ request }: { request: CompanyRequest }) {
  const name = request.contact.name ?? request.specialist.full_name;
  const phone = request.my_offer?.status === "accepted" ? request.contact.phone : null;

  return (
    <section
      aria-labelledby="won-title"
      className="flex min-w-0 flex-col gap-3.5 rounded-[20px] border border-[#A9D8B6] bg-[#E1F5E6] p-4 lg:flex-row lg:items-center lg:justify-between md:px-5 md:py-[18px]"
    >
      <div className="flex min-w-0 items-start gap-3.5">
        <span className="flex size-11 shrink-0 items-center justify-center rounded-[14px] bg-[#22A04B] text-white shadow-[0_0_0_4px_rgba(34,160,75,0.18)]">
          <Icon name="check" className="text-xl" />
        </span>
        <div className="min-w-0 flex-1">
          <h2 id="won-title" className="text-lg font-extrabold leading-tight text-[#14602F]">
            Дизайнер выбрал ваше предложение
          </h2>
          <p className="mt-0.5 text-[13px] leading-snug text-[#17733A]">
            {name}
            {phone ? ` · ${phone} · свяжитесь для согласования счёта и доставки.` : ""}
          </p>
        </div>
      </div>

      <div className="flex min-w-0 flex-wrap items-center gap-3 rounded-[16px] border border-[#BFE3CA] bg-white/90 p-3 sm:flex-nowrap sm:px-4">
        <Avatar url={request.specialist.avatar_url} name={name} />
        <div className="min-w-0 flex-1">
          <p className="text-[15px] font-bold text-[#14171F]">{name}</p>
          {phone ? <p className="text-[13px] font-semibold tabular-nums text-[#374151]">{phone}</p> : null}
        </div>
        {phone ? (
          <a
            href={telHref(phone)}
            className="inline-flex h-11 min-w-11 shrink-0 items-center justify-center gap-2 rounded-[12px] bg-[#17733A] px-4 text-sm font-bold text-white shadow-xs transition-[scale,background-color] duration-fast ease-out hover:bg-[#14602F] active:scale-[0.97] max-sm:w-full"
          >
            <Icon name="call" className="text-lg" />
            Позвонить
          </a>
        ) : null}
      </div>
    </section>
  );
}

export function Avatar({ url, name }: { url: string | null; name: string }) {
  const [broken, setBroken] = useState(false);
  const initials = name.trim().split(/\s+/).slice(0, 2).map((part) => part[0]).join("").toUpperCase();
  if (url && !broken) {
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img
        src={url}
        alt=""
        // Картинка, упавшая до гидратации, своего onError уже не пришлёт.
        ref={(img) => {
          if (img && img.complete && img.naturalWidth === 0) setBroken(true);
        }}
        onError={() => setBroken(true)}
        className="size-12 shrink-0 rounded-full object-cover"
      />
    );
  }
  return (
    <span
      aria-hidden="true"
      className="flex size-12 shrink-0 items-center justify-center rounded-full bg-proc-neutral text-[15px] font-semibold text-proc-secondary"
    >
      {initials || <Icon name="person" className="text-xl" />}
    </span>
  );
}
