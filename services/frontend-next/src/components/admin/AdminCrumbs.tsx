import Link from "next/link";

/**
 * Крошки админской страницы: цепочка ссылок и текущий экран последним звеном.
 *
 * Разметка одна на все разделы. Раньше её было три копии подряд — у компаний,
 * у профиля специалиста и у проектов, — и отличались они только словами:
 * первая же правка отступа или цвета разъехалась бы по разделам.
 *
 * Уход с несохранёнными правками по этим ссылкам спрашивает
 * `useUnsavedGuard` формы: он перехватывает клик до перехода, и ему всё
 * равно, обычная ссылка или `next/link`.
 */
export function AdminCrumbs({
  links,
  current,
}: {
  /** Звенья со ссылками, слева направо. */
  links: { href: string; label: string }[];
  /** Текущий экран: последнее звено, уже без ссылки. */
  current: string;
}) {
  return (
    <nav className="flex flex-wrap items-center gap-1.5 text-sm text-neutral-text-secondary">
      {links.map((link) => (
        <span key={link.href} className="flex min-w-0 items-center gap-1.5">
          <Link prefetch={false}
            href={link.href}
            className="min-w-0 truncate transition-colors hover:text-primary"
          >
            {link.label}
          </Link>
          <span className="material-symbols-outlined text-base">chevron_right</span>
        </span>
      ))}
      <span className="min-w-0 truncate font-medium text-neutral-text">{current}</span>
    </nav>
  );
}
