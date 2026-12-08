/**
 * Выгрузка каталога в шаблон импорта: сеть.
 *
 * Файл отдаёт api-server (`GET /api/import/companies/export`, у админки — с
 * компанией в адресе). Скачиваем через `authedFetch`, а не ссылкой: у ссылки
 * нет ни обновления сессии, ни ошибки словами сервера — на 413 браузер
 * сохранил бы JSON под именем .xlsx.
 */

import { authedFetch } from "@/lib/auth-client";
import {
  exportQuery,
  fileNameFromDisposition,
  type ExportOverview,
  type ExportSelection,
} from "@/lib/catalog-export-logic";
import type { ImportScope } from "@/lib/catalog-import-scope";
import { apiDetail, ImportApiError } from "@/lib/import-api";

export async function fetchExportOverview(scope: ImportScope): Promise<ExportOverview> {
  const response = await authedFetch(scope.exportCategoriesEndpoint);
  if (!response) throw new ImportApiError("Не удалось связаться с сервером.");
  if (!response.ok) {
    throw new ImportApiError(
      await apiDetail(response, "Не удалось получить категории каталога."),
      response.status,
    );
  }
  return (await response.json()) as ExportOverview;
}

export type ExportDownload = { products: number; skipped: number };

export async function downloadCatalogExport(
  scope: ImportScope,
  selection: ExportSelection,
): Promise<ExportDownload> {
  const response = await authedFetch(`${scope.exportEndpoint}${exportQuery(selection)}`);
  if (!response) throw new ImportApiError("Не удалось связаться с сервером.");
  if (!response.ok) {
    throw new ImportApiError(
      await apiDetail(response, "Не удалось собрать файл. Попробуйте позже."),
      response.status,
    );
  }
  const blob = await response.blob();
  const name = fileNameFromDisposition(
    response.headers.get("content-disposition"),
    `catalog-${scope.companyId}.xlsx`,
  );
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  // Сразу отозвать нельзя: Safari начинает скачивание после click асинхронно.
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
  return {
    products: Number(response.headers.get("x-export-products") ?? 0),
    skipped: Number(response.headers.get("x-export-skipped") ?? 0),
  };
}
