import { headers } from "next/headers";

import { FontIcons } from "@/components/icons/FontIcons";
import { ServiceWorkerRegistration } from "@/components/site/ServiceWorkerRegistration";
import { TrackerScripts } from "@/components/site/TrackerScripts";
import { sidebarEnterCompact } from "@/lib/cabinet-sidebar";
import { IS_DEV } from "@/lib/env";
import type { Company, EmailStatus, User } from "@/lib/session";

import { CabinetChrome, type CabinetNavItem } from "./CabinetChrome";
import { CabinetProviders } from "./CabinetProviders";

/**
 * Кабинет компании целиком: трекер, провайдеры, сайдбар.
 *
 * Серверный компонент — потому что теги `<script>` трекера должны попасть в
 * ответ, а не появиться после гидрации. Всё интерактивное отсюда уходит в
 * `CabinetChrome` и `CabinetProviders`, оба клиентские.
 */

/** Разделы, скрытые на проде: пункт меню виден только в dev, страницы остаются. */
const DEV_ONLY = ["/services"];

const ALL_NAV: CabinetNavItem[] = [
  { href: "/products", icon: "chair", label: "Товары" },
  { href: "/discounts", icon: "sell", label: "Промокод", short: "Промокод" },
  { href: "/services", icon: "design_services", label: "Услуги" },
  { href: "/orders", icon: "shopping_bag", label: "Заказы" },
  // Не `chair`, как у дизайнера: у компании он уже значок «Товаров».
  { href: "/procurement", icon: "request_quote", label: "Комплектация", procurement: true },
  { href: "/videos", icon: "movie", label: "Видео" },
  { href: "/analytics", icon: "bar_chart", label: "Аналитика" },
  { href: "/catalog-import", icon: "upload_file", label: "Импорт каталога" },
  { href: "/support", icon: "support_agent", label: "Тех. поддержка", support: true },
  { href: "/profile", icon: "settings", label: "Профиль компании", short: "Профиль" },
];

const NAV = IS_DEV ? ALL_NAV : ALL_NAV.filter((item) => !DEV_ONLY.includes(item.href));

/**
 * Что закреплено в нижней панели на телефоне, слева направо.
 *
 * Порядок свой, не как в сайдбаре: в сайдбаре пункты стоят по логике раздела,
 * в панели — по частоте нажатий. Остальные три раздела уходят в «Ещё» вместе с
 * «Аккаунтом» и «Выйти».
 */
const BOTTOM_NAV = ["/products", "/orders", "/analytics", "/profile"];

type Props = {
  user: User;
  company: Company | null;
  /** Текущий путь — для подсветки активного пункта. */
  current: string;
  emailStatus: EmailStatus;
  /** api-server не ответил: каркас отдан без данных. */
  offline?: boolean;
  /**
   * Свернуть сайдбар в иконки. Нужно заказам: их экран уже поделён на список и
   * деталь, и полноразмерное меню рядом отнимает у списка последнюю колонку.
   */
  compactSidebar?: boolean;
  children: React.ReactNode;
};

export async function CabinetShell({
  user,
  company,
  current,
  emailStatus,
  offline = false,
  compactSidebar = false,
  children,
}: Props) {
  const title = company?.name ?? "Панель управления";
  // Ширина сайдбара на прошлой странице кабинета: с неё начинается первый кадр,
  // чтобы смена ширины была переходом, а не подменой. Подробности — в
  // src/lib/cabinet-sidebar.ts.
  const head = await headers();
  const enterCompact = sidebarEnterCompact(
    head.get("referer"),
    head.get("host"),
    compactSidebar,
  );

  return (
    <>
      <TrackerScripts recorder />
      <FontIcons />
      <ServiceWorkerRegistration />
      <CabinetProviders user={user} company={company} offline={offline}>
        <CabinetChrome
          title={title}
          subtitle="Компания"
          avatar={{ src: company?.logo ?? null, shape: "square", placeholderIcon: "storefront" }}
          nav={user.procurement ? NAV : NAV.filter((item) => !item.procurement)}
          current={current}
          emailStatus={emailStatus}
          emailProblem={user.email_problem}
          privacyConsentVersion={
            user.privacy_consent_required ? (user.privacy_policy_version ?? null) : null
          }
          compact={compactSidebar}
          enterCompact={enterCompact}
          bottomNav={BOTTOM_NAV}
          userId={user.id || null}
          audience="company"
        >
          {children}
        </CabinetChrome>
      </CabinetProviders>
    </>
  );
}
