"use client";

import { useState } from "react";

import { useToast } from "@/components/ui/Toast";
import { authedFetch } from "@/lib/auth-client";
import { fileNameFromDisposition } from "@/lib/catalog-export-logic";

export function ContentGapExportButton() {
  const toast = useToast();
  const [downloading, setDownloading] = useState(false);

  async function download() {
    setDownloading(true);
    try {
      const response = await authedFetch("/api/admin/content-gaps.xlsx");
      if (!response?.ok) throw new Error("Не удалось скачать Excel.");

      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = fileNameFromDisposition(
        response.headers.get("content-disposition"),
        "content-gaps.xlsx",
      );
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch {
      toast("Не удалось скачать Excel. Попробуйте ещё раз.", "error");
    } finally {
      setDownloading(false);
    }
  }

  return (
    <button
      type="button"
      disabled={downloading}
      onClick={() => void download()}
      className="inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-xl border border-gray-200 bg-white px-4 py-2.5 text-sm font-semibold text-neutral-text transition-colors hover:bg-gray-50 disabled:opacity-60"
    >
      <span aria-hidden="true" className="material-symbols-outlined text-[19px]">download</span>
      {downloading ? "Готовим Excel…" : "Скачать Excel"}
    </button>
  );
}
