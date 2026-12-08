"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { PageColumn } from "@/components/cabinet/PageColumn";
import { loadRequestProject } from "@/lib/procurement";

import { BTN_LINE, EmptyCard, RowsSkeleton } from "./ui";

/** Ссылка на заявку из старого письма: узнаём её проект и уходим на него. */
export function RequestRedirect({ requestId }: { requestId: number }) {
  const router = useRouter();
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let stale = false;
    loadRequestProject(requestId).then(
      ({ project_id }) => {
        // `?offer=` из плашки или пуша едет дальше: экран проекта подсветит предложение.
        const offer = new URLSearchParams(window.location.search).get("offer");
        const suffix = offer && /^\d+$/.test(offer) ? `?offer=${offer}` : "";
        if (!stale) router.replace(`/expert/procurement/${project_id}${suffix}`);
      },
      () => {
        if (!stale) setFailed(true);
      },
    );
    return () => {
      stale = true;
    };
  }, [requestId, router]);

  return (
    <PageColumn width="narrow">
      {failed ? (
        <EmptyCard title="Проект не найден">
          <Link
            prefetch={false}
            href="/expert/procurement"
            className={BTN_LINE}
          >
            К списку проектов
          </Link>
        </EmptyCard>
      ) : (
        <RowsSkeleton />
      )}
    </PageColumn>
  );
}
