import asyncio
from uuid import UUID

import httpx

from catalog_importer.workers.errors import BusinessError, RetriableError

_BATCH_RETRY_BACKOFFS = (0.5, 2.0)


def _job_fields(job_id: UUID | None, feed_source_id: UUID | None) -> dict:
    """Какой прогон шлёт запрос — для журнала действий api-server.

    Без номера задачи тело остаётся прежним: api-server старой версии этих
    полей не знает, а новый принимает запрос и без них.
    """
    fields: dict = {}
    if job_id is not None:
        fields["job_id"] = str(job_id)
    if feed_source_id is not None:
        fields["feed_source_id"] = str(feed_source_id)
    return fields


class CompanyAccessDenied(Exception):
    pass


class ApiServerUnavailable(Exception):
    pass


class ApiServerClient:
    def __init__(
        self,
        http: httpx.AsyncClient,
        timeout_s: float = 5.0,
        batch_timeout_s: float = 60.0,
        batch_retry_backoffs: tuple[float, ...] = _BATCH_RETRY_BACKOFFS,
    ):
        self._http = http
        self._timeout_s = timeout_s
        self._batch_timeout_s = batch_timeout_s
        self._batch_retry_backoffs = batch_retry_backoffs

    async def health(self) -> bool:
        """Отвечает ли api-server вообще. Нужен воротам перед очередью.

        5xx считаем ответом: сервер на месте, а временная ошибка ручки не
        повод держать очередь закрытой. Молчание сети — не считаем.
        """
        try:
            response = await self._http.get("/health", timeout=self._timeout_s)
        except (httpx.TimeoutException, httpx.TransportError):
            return False
        return response.status_code < 500

    async def check_company_access(self, company_id: int) -> None:
        url = f"/internal/import/companies/{company_id}/access"
        last_error: Exception | None = None

        for _ in range(2):
            try:
                response = await self._http.get(url, timeout=self._timeout_s)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = exc
                continue

            if response.status_code == 403:
                raise CompanyAccessDenied(
                    "api-server returned 403 Forbidden; check "
                    "X-Admin-Token/API_SERVER_ADMIN_TOKEN"
                )
            if response.status_code == 404:
                raise CompanyAccessDenied(
                    f"company {company_id} not found or access denied"
                )
            if response.status_code >= 500:
                last_error = ApiServerUnavailable(
                    f"api-server returned {response.status_code}"
                )
                continue

            response.raise_for_status()
            return

        raise ApiServerUnavailable(str(last_error or "api-server unavailable"))

    async def upsert_products_batch(
        self,
        company_id: int,
        products: list[dict],
        *,
        mode: str,
        job_id: UUID | None = None,
        feed_source_id: UUID | None = None,
    ) -> dict[str, dict]:
        body = {
            "company_id": company_id,
            "products": products,
            "mode": mode,
            **_job_fields(job_id, feed_source_id),
        }
        data = await self._post_with_retries(
            "/internal/import/products/upsert-batch", body
        )
        return dict(data.get("results", {}))

    async def existing_skus_with_deletable(
        self, company_id: int, skus: list[str]
    ) -> tuple[set[str], int]:
        """Возвращает (множество существующих SKU, число товаров в БД, которых
        нет среди переданных SKU = кандидаты на удаление). Один вызов того же
        endpoint, что и existing_product_skus. deletable_count = 0, если
        api-server ещё не выкатил поле (graceful)."""
        body = {"company_id": company_id, "skus": skus}
        data = await self._post_with_retries(
            "/internal/import/products/existing-skus", body
        )
        return set(data.get("existing_skus", [])), int(data.get("deletable_count", 0))

    async def existing_product_skus(self, company_id: int, skus: list[str]) -> set[str]:
        existing, _ = await self.existing_skus_with_deletable(company_id, skus)
        return existing

    async def finalize_products(
        self,
        company_id: int,
        all_skus: list[str],
        *,
        delete_missing: bool,
        job_id: UUID | None = None,
        feed_source_id: UUID | None = None,
    ) -> dict:
        body = {
            "company_id": company_id,
            "all_skus": all_skus,
            "delete_missing": delete_missing,
            # Поиск обновляет `reindex_products` в конце задачи, одним запросом
            # и только по изменённым товарам; ресинк компании здесь был бы
            # вторым проходом, к тому же до того, как докачались фото.
            "reindex": False,
            **_job_fields(job_id, feed_source_id),
        }
        return await self._post_with_retries(
            "/internal/import/products/finalize", body
        )

    async def reindex_products(
        self,
        company_id: int,
        product_ids: list[int],
        *,
        full: bool = False,
        rerank: bool = False,
        job_id: UUID | None = None,
        feed_source_id: UUID | None = None,
    ) -> dict:
        """Обновить поиск по товарам, которые поменяла задача. Ответ — `{mode, products}`.

        Точечно или всю компанию, решает api-server по размеру каталога; сама
        переиндексация у него идёт фоном. `rerank` — задача создала или удалила
        товары, и при точечном обновлении надо пересчитать позиции в ленте.
        """
        body = {
            "company_id": company_id,
            "product_ids": product_ids,
            "full": full,
            "rerank": rerank,
            **_job_fields(job_id, feed_source_id),
        }
        return await self._post_with_retries("/internal/import/products/reindex", body)

    async def export_products_page(
        self,
        company_id: int,
        *,
        category_ids: list[int] | None,
        include_uncategorized: bool,
        after_id: int,
        limit: int,
    ) -> dict:
        """Страница товаров компании для выгрузки в шаблон.

        Ответ — `{products, next_after_id, total, categories}`; `total` только
        на первой странице.
        """
        body = {
            "company_id": company_id,
            "category_ids": category_ids,
            "include_uncategorized": include_uncategorized,
            "after_id": after_id,
            "limit": limit,
        }
        return await self._post_with_retries("/internal/import/products/export", body)

    async def resync_products(self, company_id: int) -> dict:
        """Просит api-server переиндексировать все товары компании в Typesense.

        Нужно после того, как асинхронный image-worker догрузил фото и опубликовал
        товары: finalize-ресинк отработал раньше (по черновикам без фото), поэтому
        без этого повторного вызова товары останутся в поиске черновиками без картинки.
        """
        return await self._post_with_retries(
            "/internal/resync-products", {"company_id": company_id}
        )

    async def attach_import_image(
        self, company_id: int, product_id: int, image_url: str, publish: bool
    ) -> dict:
        return await self.attach_import_images(
            company_id=company_id,
            product_id=product_id,
            image_urls=[image_url],
            publish=publish,
        )

    async def attach_import_images(
        self,
        company_id: int,
        product_id: int,
        image_urls: list[str],
        publish: bool,
        thumbnail_urls: list[str | None] | None = None,
        job_id: UUID | None = None,
        new_product: bool = False,
        source_urls: list[str] | None = None,
    ) -> dict:
        """thumbnail_urls — превью, по одному на каждый URL (элемент может быть
        None). Их пишет api-server в product_images.thumbnail_url; без них в
        выдаче поедет полноразмерный файл.

        source_urls — адреса тех же фото у поставщика, по одному на каждый URL.
        api-server сверяет с ними ссылки следующего фида и отвечает
        `images_unchanged`, и задачи на фото тогда не заводятся.

        new_product — товар создан этим же прогоном: api-server не пишет в
        журнал его первые фото, итог по новым товарам один."""
        image: dict = {
            "product_id": product_id,
            "image_urls": image_urls,
            "publish": publish,
        }
        if thumbnail_urls is not None:
            image["thumbnail_urls"] = thumbnail_urls
        if source_urls is not None:
            image["source_urls"] = source_urls
        if new_product:
            image["new_product"] = True
        body = {
            "company_id": company_id,
            "images": [image],
            **_job_fields(job_id, None),
        }
        return await self._post_with_retries(
            "/internal/import/products/images-batch", body
        )

    async def publish_import_product_if_ready(
        self,
        company_id: int,
        product_id: int,
        publish_after_upload: bool,
        job_id: UUID | None = None,
        new_product: bool | None = None,
    ) -> dict:
        body = {
            "company_id": company_id,
            "publish_after_upload": publish_after_upload,
            **_job_fields(job_id, None),
        }
        if new_product is not None:
            body["new_product"] = new_product
        return await self._post_with_retries(
            f"/internal/import/products/{product_id}/publish-if-ready", body
        )

    async def report_import_job(self, report: dict) -> None:
        """Итог прогона для журнала действий api-server.

        Одна попытка, без повторов: повтор после потерянного ответа записал бы
        два итога одной задачи. Ошибку ловит вызывающий — отчёт не часть
        импорта, и задачу он не роняет.
        """
        response = await self._http.post(
            "/internal/import/jobs/report", json=report, timeout=self._timeout_s
        )
        if response.status_code >= 400:
            raise RetriableError(
                f"api-server {response.status_code} at /internal/import/jobs/report"
            )

    async def _post_with_retries(self, url: str, body: dict) -> dict:
        last_exc: Exception | None = None
        for attempt, backoff in enumerate((*self._batch_retry_backoffs, None)):
            try:
                response = await self._http.post(
                    url, json=body, timeout=self._batch_timeout_s
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_exc = exc
                if backoff is None:
                    break
                await asyncio.sleep(backoff)
                continue
            if response.status_code >= 500:
                last_exc = RetriableError(
                    f"api-server {response.status_code} at {url}"
                )
                if backoff is None:
                    break
                await asyncio.sleep(backoff)
                continue
            if 400 <= response.status_code < 500:
                raise BusinessError(
                    f"api-server {response.status_code} at {url}: "
                    f"{response.text[:200]}"
                )
            response.raise_for_status()
            return response.json() or {}
        raise RetriableError(str(last_exc or "api-server unavailable"))

    async def aclose(self) -> None:
        await self._http.aclose()
