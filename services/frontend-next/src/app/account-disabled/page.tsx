import type { Metadata } from "next";
import { AccountDisabledClient } from "./AccountDisabledClient";

export const metadata: Metadata = {
  title: "Аккаунт отключён",
  // Страница за сессией и с личным сроком удаления — в индексе ей делать
  // нечего. На половине FastAPI это делал middleware mark_noindex; здесь его
  // нет, поэтому noindex объявляет сама страница, а X-Robots-Tag добавляет
  // next.config.ts — так же, как у /login.
  robots: { index: false, follow: false },
};

// Всё содержимое зависит от текущего пользователя и считается в браузере;
// пререндер отдал бы всем один и тот же срок.
export const dynamic = "force-dynamic";

export default function AccountDisabledPage() {
  return <AccountDisabledClient />;
}
