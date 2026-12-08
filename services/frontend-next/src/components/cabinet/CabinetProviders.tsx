"use client";

import { ConfirmProvider } from "@/components/ui/ConfirmDialog";
import { ToastProvider } from "@/components/ui/Toast";
import type { Company, Specialist, User } from "@/lib/session";

import { CabinetUserProvider } from "./CabinetUserProvider";

/**
 * Три провайдера, без которых кабинетная страница не работает: кто вошёл,
 * тосты и подтверждения.
 *
 * Собраны в один компонент, чтобы страница не подключала их поимённо: забытый
 * `ToastProvider` — это `useToast` бросает при первом же сохранении, а забытый
 * `ConfirmProvider` — кнопка удаления, падающая ровно там, где отменить уже
 * поздно. Оболочки кабинетов включают его сами, поэтому странице думать об
 * этом не приходится вовсе.
 */
export function CabinetProviders({
  user,
  company = null,
  specialist = null,
  offline = false,
  children,
}: {
  user: User;
  company?: Company | null;
  specialist?: Specialist | null;
  offline?: boolean;
  children: React.ReactNode;
}) {
  return (
    <CabinetUserProvider
      user={user}
      company={company}
      specialist={specialist}
      offline={offline}
    >
      <ToastProvider>
        <ConfirmProvider>{children}</ConfirmProvider>
      </ToastProvider>
    </CabinetUserProvider>
  );
}
