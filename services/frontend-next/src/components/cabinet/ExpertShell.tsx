import { AvailabilityBanner, AvailabilityChip } from "@/components/availability/AvailabilityChip";
import { AvailabilityProvider } from "@/components/availability/AvailabilityContext";
import { FontIcons } from "@/components/icons/FontIcons";
import { TrackerScripts } from "@/components/site/TrackerScripts";
import type { EmailStatus, Specialist, User } from "@/lib/session";

import { CabinetChrome, type CabinetNavItem } from "./CabinetChrome";
import { CabinetProviders } from "./CabinetProviders";

/**
 * Кабинет специалиста — порт templates/experts/dashboard.html.
 *
 * Роль («эксперт» или «мастер») здесь известна на сервере, и это главное
 * отличие от оригинала. Там меню приезжало полным, а лишние пункты прятал
 * auth-guard.js после ответа `/api/specialists/me` — плюс инлайновый скрипт в
 * шаблоне, который угадывал роль по localStorage, чтобы пункты не мигали. Оба
 * костыля не переносятся: сервер знает роль до первого байта, и меню сразу
 * рисуется тем, каким должно быть.
 *
 * Разделы, которых у мастеров нет (сборные интерьеры, статьи, аналитика),
 * закрыты не только меню: `requireSpecialistUser` уводит с их адресов на
 * портфолио — спрятанный пункт сам по себе не защищает от прямой ссылки.
 */

const EXPERT_ONLY: CabinetNavItem[] = [
  { href: "/expert/interiors", icon: "scene", label: "Сборные интерьеры", short: "Интерьеры" },
  { href: "/expert/articles", icon: "article", label: "Мои статьи", short: "Статьи" },
  { href: "/expert/procurement", icon: "chair", label: "Комплектация", procurement: true },
];

// Разделы только мастера. Прайс — отдельный экран: работ у мастера два-три
// десятка, и в профиле они превратили бы шесть секций в бесконечную ленту.
// Занятости в меню нет намеренно: это не раздел, а статус — он стоит меткой
// под именем (`AvailabilityChip`) и секцией в профиле.
const MASTER_ONLY: CabinetNavItem[] = [
  { href: "/expert/services", icon: "request_quote", label: "Услуги и цены", short: "Цены" },
];

function navFor(isMaster: boolean, procurement: boolean): CabinetNavItem[] {
  return [
    { href: "/expert/portfolio", icon: "home_work", label: "Портфолио" },
    ...(isMaster ? [] : EXPERT_ONLY.filter((item) => procurement || !item.procurement)),
    // Видео грузят и эксперты, и мастера — в отличие от статей и интерьеров.
    { href: "/expert/videos", icon: "movie", label: "Мои видео" },
    { href: "/expert/profile", icon: "badge", label: "Мой профиль", short: "Профиль" },
    ...(isMaster ? MASTER_ONLY : []),
    { href: "/expert/catalog", icon: "storefront", label: "Каталог товаров" },
    { href: "/expert/favorites", icon: "favorite", label: "Избранное" },
    // Аналитика построена вокруг портфолио, которого у мастера нет, — пункт
    // скрыт вместе с разделом. `requireSpecialistUser` уводит его и с прямого
    // адреса: спрятанный пункт сам по себе от ссылки не защищает.
    ...(isMaster
      ? []
      : ([{ href: "/expert/analytics", icon: "bar_chart", label: "Аналитика" }] satisfies CabinetNavItem[])),
    { href: "/expert/support", icon: "support_agent", label: "Тех. поддержка", support: true },
  ];
}

/**
 * Что закреплено в нижней панели на телефоне, слева направо. Порядок задан
 * частотой нажатий, а не порядком меню: в сайдбаре пункты стоят по логике
 * раздела, в панели — по тому, куда жмут.
 *
 * Все четыре адреса теперь принадлежат этому сервису: интерьеры и профиль
 * переехали последними. Дыр в панели не осталось — раньше нажатие на них
 * уносило человека в старый кабинет с бургером, где панели нет вовсе. У
 * компании то же самое лечилось только переездом `/profile` —
 * `notes/cabinet-shell.md`. Правило отсюда общее: **адрес, закреплённый в
 * панели, обязан отвечать из Next**, иначе панель исчезает ровно там, куда
 * только что нажали.
 *
 * У мастера своя тройка: интерьеров и статей у него нет (`navFor`), зато
 * есть портфолио, ролики и профиль. Раньше панели у него не было вовсе и на
 * телефоне он получал бургер с выезжающим меню — единственный из трёх
 * кабинетов, — а кнопка бургера была 32px. Три вкладки рядом с «Ещё» читаются
 * как панель не хуже четырёх; появятся его разделы — встанут сюда.
 */
const BOTTOM_NAV = [
  "/expert/portfolio",
  "/expert/interiors",
  "/expert/articles",
  "/expert/profile",
];

const MASTER_BOTTOM_NAV = ["/expert/portfolio", "/expert/videos", "/expert/profile"];

type Props = {
  user: User;
  specialist: Specialist | null;
  current: string;
  emailStatus: EmailStatus;
  offline?: boolean;
  /**
   * Экран редактора: на телефоне без нижней панели и без шапки с бургером.
   * Панель стояла бы вплотную над полосой блоков статьи и полосой публикации
   * работы, ровно под пальцем при наборе, — `notes/screen-articles.md`.
   */
  editor?: boolean;
  children: React.ReactNode;
};

export function ExpertShell({
  user,
  specialist,
  current,
  emailStatus,
  offline = false,
  editor = false,
  children,
}: Props) {
  const isMaster = specialist?.role === "master";
  // Тот же порядок запасных имён, что в auth-guard.js: имя из профиля, логин,
  // почта — и только потом родовое «Эксперт».
  const title = specialist?.full_name || user.username || user.email || "Эксперт";
  const avatar = specialist?.avatar_thumbnail || specialist?.avatar || null;

  return (
    <>
      {/* Меню кабинета и общие диалоги ещё рисуют значки лигатурами шрифта —
          как и у компании с админкой, значит и preload с выводом из перевода
          нужны здесь те же. Без них страницы эксперта грузили шрифт последним
          и показывали имена иконок словами. */}
      <FontIcons />
      <TrackerScripts recorder />
      <CabinetProviders user={user} specialist={specialist} offline={offline}>
        {/* Занятость — одно состояние на метку, плашку и секцию профиля. У
            эксперта её нет, и провайдер прозрачен. */}
        <AvailabilityProvider initial={(isMaster && specialist?.availability) || null}>
          <CabinetChrome
            title={title}
            subtitle={isMaster ? "Мастер" : "Эксперт"}
            avatar={{ src: avatar, shape: "circle", placeholderIcon: "person" }}
            nav={navFor(isMaster, Boolean(user.procurement))}
            sidebarTop={isMaster ? <AvailabilityChip className="mb-3" /> : undefined}
            drawerTop={isMaster ? <AvailabilityChip /> : undefined}
            bottomNav={editor ? undefined : isMaster ? MASTER_BOTTOM_NAV : BOTTOM_NAV}
            bareMobile={editor}
            current={current}
            emailStatus={emailStatus}
            emailProblem={user.email_problem}
            privacyConsentVersion={
              user.privacy_consent_required ? (user.privacy_policy_version ?? null) : null
            }
            userId={user.id || null}
            audience={isMaster ? "master" : "expert"}
          >
            {/* В редакторе плашки нет — там экран отдан набору текста; в
                профиле тот же вопрос задаёт секция «Занятость». */}
            {editor || current === "/expert/profile" ? null : <AvailabilityBanner />}
            {children}
          </CabinetChrome>
        </AvailabilityProvider>
      </CabinetProviders>
    </>
  );
}
