import { notFound } from "next/navigation";

import { PageColumn } from "@/components/cabinet/PageColumn";
import { apiGetAuthed } from "@/lib/api";
import type { CompanyScope } from "@/lib/company-profile";
import {
  servicesPage,
  servicesUrl,
  type CompanyService,
  type ServicesMeta,
} from "@/lib/company-services";

import { ServiceEditor, type CompanyGeo } from "./ServiceEditor";

type CompanyCard = { is_nationwide?: boolean; cities?: { id: number; name: string }[] };

/**
 * Страница услуги с данными с сервера — общая для кабинета и админки.
 *
 * Услугу грузит сервер, как товар на /edit-product: форма, которая появляется
 * пустой и заполняется через полсекунды, успевает принять первый ввод и
 * потерять его при подстановке данных. Справочник — тем же заходом.
 */
export async function ServiceEditorLoader({
  scope,
  serviceId,
  breadcrumbs,
}: {
  scope: CompanyScope;
  /** `null` — новая услуга. */
  serviceId: number | null;
  breadcrumbs?: React.ReactNode;
}) {
  // География компании — чтобы «во всех городах компании» в форме называло
  // эти города, а не отсылало в профиль.
  const companyUrl = scope === "me" ? "/api/companies/me" : `/api/companies/${scope}/admin`;
  const [serviceResult, metaResult, companyResult] = await Promise.all([
    serviceId === null
      ? Promise.resolve(null)
      : apiGetAuthed<CompanyService>(`${servicesUrl(scope)}/${serviceId}`),
    apiGetAuthed<ServicesMeta>("/api/company-services/meta"),
    apiGetAuthed<CompanyCard>(companyUrl),
  ]);
  const meta = metaResult.status === "authenticated" ? metaResult.data : null;
  const companyGeo: CompanyGeo | null =
    companyResult.status === "authenticated"
      ? {
          nationwide: companyResult.data.is_nationwide === true,
          cities: (companyResult.data.cities ?? []).map((city) => city.name),
        }
      : null;

  // 404 — услугу удалили или она другой компании. Повторять здесь нечего.
  if (serviceResult?.status === "not_found") notFound();

  if (serviceResult && serviceResult.status !== "authenticated") {
    return (
      <PageColumn width="wide" className="items-center justify-center text-center">
        <div className="flex flex-col gap-1">
          <p className="font-semibold text-[#111418]">Не удалось загрузить услугу</p>
          <p className="text-sm text-[#617589]">
            Сервис временно недоступен. Обновите страницу через минуту, данные услуги не
            пострадали.
          </p>
        </div>
        <a
          href={servicesPage(scope)}
          className="text-sm font-semibold text-primary transition-colors hover:text-primary-dark"
        >
          Вернуться к услугам
        </a>
      </PageColumn>
    );
  }

  return (
    <ServiceEditor
      scope={scope}
      initial={serviceResult ? serviceResult.data : null}
      meta={meta}
      companyGeo={companyGeo}
      breadcrumbs={breadcrumbs}
    />
  );
}
