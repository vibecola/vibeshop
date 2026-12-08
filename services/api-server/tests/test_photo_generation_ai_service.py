import asyncio
from datetime import UTC, datetime
from io import BytesIO
from unittest.mock import AsyncMock, patch

import pytest
from starlette.datastructures import Headers
from starlette.datastructures import UploadFile as StarletteUploadFile

import app.services.photo_generation as svc
from app.repositories.photo_generation import PhotoGenerationRepository
from app.services.photo_generation import PhotoGenerationService


def _service() -> tuple[PhotoGenerationService, AsyncMock]:
    repo = AsyncMock(spec=PhotoGenerationRepository)
    return PhotoGenerationService(repo), repo


@pytest.mark.asyncio
async def test_run_generation_no_job_is_noop():
    service, repo = _service()
    repo.mark_job_processing = AsyncMock(return_value=None)
    await service.run_generation(42, 99)
    repo.complete_job_with_photo.assert_not_awaited()


@pytest.mark.asyncio
async def test_run_generation_ai_branch():
    service, repo = _service()
    repo.mark_job_processing = AsyncMock(return_value={
        "id": 99, "account_id": 42, "transaction_id": 7, "cost_amount": 20,
        "provider": "gptunnel",
        "resolved_prompt": "prompt", "meta": "{}",
    })
    with patch.object(service, "_run_ai_generation", new=AsyncMock()) as ai:
        await service.run_generation(42, 99)
    ai.assert_awaited_once()


@pytest.mark.asyncio
async def test_ai_generation_success_persists_task_id_and_stores_image():
    service, repo = _service()
    source_url = "https://storage.yandexcloud.net/blagoustroymediadev/photo-generation/sources/s.jpg"
    product_url = "https://storage.yandexcloud.net/blagoustroymediadev/products/a.jpg"
    repo.get_job_product_image_urls = AsyncMock(return_value=[product_url])
    repo.set_job_provider_request_id = AsyncMock()
    repo.complete_job_with_photo = AsyncMock(return_value={})
    job = {"resolved_prompt": "prompt",
           "meta": f'{{"source_image_url": "{source_url}"}}'}

    upload_ret = {
        "public_url": "https://storage.yandexcloud.net/blagoustroymediadev/photo-generation/results/r.jpg",
        "variants": {"thumbnail": "https://storage.yandexcloud.net/blagoustroymediadev/photo-generation/results/r_t.webp"},
    }
    with patch.object(svc, "create_media_task", new=AsyncMock(return_value="task-1")) as create, \
         patch.object(svc, "wait_for_media", new=AsyncMock(return_value="https://gpt/result.webp")), \
         patch.object(svc, "download_media", new=AsyncMock(return_value=(b"img", "image/jpeg"))), \
         patch.object(svc, "upload_image", new=AsyncMock(return_value=upload_ret)):
        await service._run_ai_generation(42, 99, job)

    create_kwargs = create.await_args.kwargs
    assert create_kwargs["model"] == "nano-banana-2-1"
    # URL из БД абсолютные и уходят провайдеру без преобразований.
    assert create_kwargs["images"] == [source_url, product_url]
    repo.record_job_provider_input.assert_awaited_once_with(
        account_id=42,
        job_id=99,
        provider_input={
            "model": create_kwargs["model"],
            "images": [
                {"role": "source", "url": source_url},
                {"role": "reference", "url": product_url},
            ],
        },
    )
    # task_id сохранён ДО поллинга — иначе reaper не дозаберёт результат.
    repo.set_job_provider_request_id.assert_awaited_once()
    assert repo.set_job_provider_request_id.await_args.kwargs["provider_request_id"] == "task-1"
    done = repo.complete_job_with_photo.await_args.kwargs
    assert done["image_url"] == upload_ret["public_url"]
    assert done["thumbnail_url"] == upload_ret["variants"]["thumbnail"]
    assert done["source_url"] == source_url
    repo.fail_job_and_release.assert_not_awaited()


@pytest.mark.asyncio
async def test_ai_generation_failure_releases_balance():
    service, repo = _service()
    repo.get_job_product_image_urls = AsyncMock(return_value=[])
    repo.set_job_provider_request_id = AsyncMock()
    repo.fail_job_and_release = AsyncMock()
    repo.complete_job_with_photo = AsyncMock()
    job = {"resolved_prompt": "prompt",
           "meta": '{"source_image_url": "/static/mediabucket/photo-generation/sources/s.jpg"}'}

    with patch.object(svc, "create_media_task", new=AsyncMock(return_value="task-1")), \
         patch.object(svc, "wait_for_media", new=AsyncMock(side_effect=svc.GptunnelError("down"))):
        await service._run_ai_generation(42, 99, job)

    repo.complete_job_with_photo.assert_not_awaited()
    repo.fail_job_and_release.assert_awaited_once()


@pytest.mark.asyncio
async def test_ai_generation_poll_timeout_switches_to_slow_polling():
    service, repo = _service()
    repo.get_job_product_image_urls = AsyncMock(return_value=[])
    repo.set_job_provider_request_id = AsyncMock()
    job = {
        "resolved_prompt": "prompt",
        "meta": '{"source_image_url": "/static/mediabucket/photo-generation/sources/s.jpg"}',
    }
    timeout = svc.GptunnelPollTimeout("still processing", task_id="task-1")

    with patch.object(svc, "create_media_task", new=AsyncMock(return_value="task-1")), \
         patch.object(svc, "wait_for_media", new=AsyncMock(side_effect=timeout)), \
         patch.object(service, "_poll_slow_after_timeout", new=AsyncMock()) as slow_poll:
        await service._run_ai_generation(42, 99, job)

    slow_poll.assert_awaited_once_with(
        account_id=42,
        job_id=99,
        task_id="task-1",
        source_rel="/static/mediabucket/photo-generation/sources/s.jpg",
    )
    repo.fail_job_and_release.assert_not_awaited()


@pytest.mark.asyncio
async def test_slow_poll_checks_every_two_minutes_and_fails_terminal_job():
    service, repo = _service()
    repo.touch_job_provider_poll = AsyncMock()
    repo.fail_job_and_release = AsyncMock()

    with patch.object(svc.asyncio, "sleep", new=AsyncMock()) as sleep, \
         patch.object(
             svc,
             "get_media_result",
             new=AsyncMock(return_value={
                 "status": "failed",
                 "url": None,
                 "message": "Internal server error.",
             }),
         ):
        await service._poll_slow_after_timeout(
            account_id=42,
            job_id=99,
            task_id="task-1",
            source_rel=None,
        )

    sleep.assert_awaited_once_with(120.0)
    repo.touch_job_provider_poll.assert_awaited()
    repo.fail_job_and_release.assert_awaited_once()


@pytest.mark.asyncio
async def test_ai_generation_missing_source_fails_without_charge():
    service, repo = _service()
    repo.fail_job_and_release = AsyncMock()
    repo.complete_job_with_photo = AsyncMock()
    job = {"resolved_prompt": "prompt", "meta": "{}"}

    await service._run_ai_generation(42, 99, job)

    repo.complete_job_with_photo.assert_not_awaited()
    repo.fail_job_and_release.assert_awaited_once()


@pytest.mark.asyncio
async def test_ai_generation_tryon_sends_markup_and_ordered_products():
    service, repo = _service()
    repo.get_job_tryon_product_image_urls = AsyncMock(return_value=[
        "/static/p1.jpg", "/static/p2.jpg",
    ])
    repo.get_job_product_image_urls = AsyncMock(return_value=["/static/SHOULD_NOT_USE.jpg"])
    repo.set_job_provider_request_id = AsyncMock()
    repo.complete_job_with_photo = AsyncMock(return_value={})
    job = {
        "resolved_prompt": "prompt",
        "meta": (
            '{"generation_type": "tryon",'
            ' "source_image_url": "/static/mediabucket/photo-generation/sources/s.jpg",'
            ' "markup_image_url": "/static/mediabucket/photo-generation/tryon-markup/m.jpg"}'
        ),
    }
    upload_ret = {"public_url":
                  "https://erablaga.ru/static/mediabucket/photo-generation/results/r.jpg",
                  "variants": {}}
    with patch.object(svc, "create_media_task", new=AsyncMock(return_value="t1")) as create, \
         patch.object(svc, "wait_for_media", new=AsyncMock(return_value="https://gpt/r.webp")), \
         patch.object(svc, "download_media", new=AsyncMock(return_value=(b"x", "image/jpeg"))), \
         patch.object(svc, "upload_image", new=AsyncMock(return_value=upload_ret)):
        await service._run_ai_generation(42, 99, job)

    imgs = create.await_args.kwargs["images"]
    # порядок: чистый оригинал, затем размеченное фото, затем товары по порядку
    assert imgs[0].endswith("/sources/s.jpg")
    assert imgs[1].endswith("/tryon-markup/m.jpg")
    assert imgs[2].endswith("/p1.jpg") and imgs[3].endswith("/p2.jpg")
    assert "SHOULD_NOT_USE" not in " ".join(imgs)
    # source_url результата = ОРИГИНАЛ (clean), не markup
    done = repo.complete_job_with_photo.await_args.kwargs
    assert done["source_url"].endswith("/sources/s.jpg")
    repo.get_job_product_image_urls.assert_not_awaited()


# --- reaper: восстановление зависших генераций ---


def _stuck_job(**over) -> dict:
    base = {
        "id": 99, "account_id": 42, "provider": "gptunnel",
        "provider_request_id": "task-1",
        "meta": '{"source_image_url": "/static/mediabucket/photo-generation/sources/s.jpg"}',
        "age_seconds": 700,
    }
    base.update(over)
    return base


@pytest.mark.asyncio
async def test_reap_recovers_done_job():
    service, repo = _service()
    repo.list_stuck_processing_jobs = AsyncMock(return_value=[_stuck_job()])
    repo.complete_job_with_photo = AsyncMock(return_value={})
    upload_ret = {"public_url": "https://erablaga.ru/static/mediabucket/photo-generation/results/r.jpg",
                  "variants": {}}
    done = {"code": 0, "status": "done", "url": "https://gpt/r.webp"}
    with patch.object(svc, "get_media_result", new=AsyncMock(return_value=done)), \
         patch.object(svc, "download_media", new=AsyncMock(return_value=(b"img", "image/jpeg"))), \
         patch.object(svc, "upload_image", new=AsyncMock(return_value=upload_ret)):
        result = await service.reap_stuck_jobs()

    assert result["recovered"] == [99]
    repo.complete_job_with_photo.assert_awaited_once()
    repo.fail_job_and_release.assert_not_awaited()


@pytest.mark.asyncio
async def test_reap_skips_pending_job():
    service, repo = _service()
    repo.list_stuck_processing_jobs = AsyncMock(return_value=[_stuck_job()])
    repo.fail_job_and_release = AsyncMock()
    repo.complete_job_with_photo = AsyncMock()
    pending = {"code": 0, "status": "processing", "url": None}
    with patch.object(svc, "get_media_result", new=AsyncMock(return_value=pending)):
        result = await service.reap_stuck_jobs()

    assert result["skipped"] == [99]
    repo.complete_job_with_photo.assert_not_awaited()
    repo.fail_job_and_release.assert_not_awaited()


@pytest.mark.asyncio
async def test_reap_fails_provider_error_job():
    service, repo = _service()
    repo.list_stuck_processing_jobs = AsyncMock(return_value=[_stuck_job()])
    repo.fail_job_and_release = AsyncMock()
    failed = {"code": 0, "status": "failed", "url": None}
    with patch.object(svc, "get_media_result", new=AsyncMock(return_value=failed)):
        result = await service.reap_stuck_jobs()

    assert result["failed"] == [99]
    repo.fail_job_and_release.assert_awaited_once()


@pytest.mark.asyncio
async def test_reap_fails_expired_job_without_calling_provider():
    service, repo = _service()
    # Старше 48ч → результат у GPTunnel уже стёрт, дозабирать не пытаемся.
    repo.list_stuck_processing_jobs = AsyncMock(return_value=[_stuck_job(age_seconds=49 * 3600)])
    repo.fail_job_and_release = AsyncMock()
    with patch.object(svc, "get_media_result", new=AsyncMock()) as gmr:
        result = await service.reap_stuck_jobs()

    assert result["failed"] == [99]
    gmr.assert_not_awaited()
    repo.fail_job_and_release.assert_awaited_once()


@pytest.mark.asyncio
async def test_reap_fails_job_without_task_id():
    service, repo = _service()
    repo.list_stuck_processing_jobs = AsyncMock(return_value=[_stuck_job(provider_request_id=None)])
    repo.fail_job_and_release = AsyncMock()
    with patch.object(svc, "get_media_result", new=AsyncMock()) as gmr:
        result = await service.reap_stuck_jobs()

    assert result["failed"] == [99]
    gmr.assert_not_awaited()
    repo.fail_job_and_release.assert_awaited_once()


@pytest.mark.asyncio
async def test_reap_skips_job_on_network_error():
    service, repo = _service()
    repo.list_stuck_processing_jobs = AsyncMock(return_value=[_stuck_job()])
    repo.fail_job_and_release = AsyncMock()
    repo.complete_job_with_photo = AsyncMock()
    # Сетевая ошибка при опросе — не трогаем job, повторим позже.
    with patch.object(svc, "get_media_result", new=AsyncMock(side_effect=svc.GptunnelError("down"))):
        result = await service.reap_stuck_jobs()

    assert result["skipped"] == [99]
    repo.fail_job_and_release.assert_not_awaited()
    repo.complete_job_with_photo.assert_not_awaited()


# --- первый проход после старта: job'ы, брошенные прошлым процессом ---

_BOOTED_AT = datetime(2026, 9, 16, 16, 7, tzinfo=UTC)


@pytest.mark.asyncio
async def test_orphan_pass_adopts_without_waiting_for_stuck_threshold():
    service, repo = _service()
    # Задача двухминутной давности: порог зависания (15 мин) она не прошла.
    repo.list_orphaned_processing_jobs = AsyncMock(return_value=[_stuck_job(age_seconds=120)])
    with patch.object(service, "_resume_orphan", new=AsyncMock()) as resume:
        result = await service.reap_stuck_jobs(orphaned_before=_BOOTED_AT)
        await asyncio.gather(*svc._ADOPTED_TASKS)

    assert result["adopted"] == [99]
    assert result["skipped"] == []
    repo.list_orphaned_processing_jobs.assert_awaited_once_with(
        started_before=_BOOTED_AT, limit=50
    )
    repo.list_stuck_processing_jobs.assert_not_awaited()
    resume.assert_awaited_once()
    assert resume.await_args.args[0]["id"] == 99


@pytest.mark.asyncio
async def test_orphan_pass_fails_job_without_task_id_at_once():
    service, repo = _service()
    repo.list_orphaned_processing_jobs = AsyncMock(
        return_value=[_stuck_job(provider_request_id=None)]
    )
    repo.fail_job_and_release = AsyncMock()
    with patch.object(service, "_resume_orphan", new=AsyncMock()) as resume:
        result = await service.reap_stuck_jobs(orphaned_before=_BOOTED_AT)

    assert result["failed"] == [99]
    assert result["adopted"] == []
    resume.assert_not_awaited()
    repo.fail_job_and_release.assert_awaited_once()


@pytest.mark.asyncio
async def test_regular_pass_does_not_adopt():
    service, repo = _service()
    repo.list_stuck_processing_jobs = AsyncMock(return_value=[_stuck_job()])
    pending = {"code": 0, "status": "processing", "url": None}
    with patch.object(svc, "get_media_result", new=AsyncMock(return_value=pending)), \
         patch.object(service, "_resume_orphan", new=AsyncMock()) as resume:
        result = await service.reap_stuck_jobs()

    assert result["skipped"] == [99]
    assert result["adopted"] == []
    repo.list_orphaned_processing_jobs.assert_not_awaited()
    resume.assert_not_awaited()


@pytest.mark.asyncio
async def test_resume_orphan_marks_poll_then_waits_and_stores_image():
    service, repo = _service()
    calls: list[str] = []
    repo.touch_job_provider_poll = AsyncMock(side_effect=lambda **_: calls.append("touch"))
    repo.complete_job_with_photo = AsyncMock(return_value={})

    async def wait(task_id):
        calls.append(f"wait:{task_id}")
        return "https://gpt/r.webp"

    upload_ret = {"public_url": "https://erablaga.ru/static/mediabucket/photo-generation/results/r.jpg",
                  "variants": {}}
    with patch.object(svc, "wait_for_media", new=wait), \
         patch.object(svc, "download_media", new=AsyncMock(return_value=(b"img", "image/jpeg"))), \
         patch.object(svc, "upload_image", new=AsyncMock(return_value=upload_ret)):
        await service._resume_orphan(_stuck_job())

    # Отметка опроса раньше ожидания: иначе обычный проход полез бы параллельно.
    assert calls == ["touch", "wait:task-1"]
    done = repo.complete_job_with_photo.await_args.kwargs
    assert done["job_id"] == 99
    assert done["source_url"] == "/static/mediabucket/photo-generation/sources/s.jpg"
    repo.fail_job_and_release.assert_not_awaited()


@pytest.mark.asyncio
async def test_resume_orphan_switches_to_slow_poll_on_timeout():
    service, repo = _service()
    repo.touch_job_provider_poll = AsyncMock()
    timeout = svc.GptunnelPollTimeout("still processing", task_id="task-1")
    with patch.object(svc, "wait_for_media", new=AsyncMock(side_effect=timeout)), \
         patch.object(service, "_poll_slow_after_timeout", new=AsyncMock()) as slow_poll:
        await service._resume_orphan(_stuck_job())

    slow_poll.assert_awaited_once_with(
        account_id=42,
        job_id=99,
        task_id="task-1",
        source_rel="/static/mediabucket/photo-generation/sources/s.jpg",
    )
    repo.fail_job_and_release.assert_not_awaited()


@pytest.mark.asyncio
async def test_resume_orphan_releases_balance_on_provider_failure():
    service, repo = _service()
    repo.touch_job_provider_poll = AsyncMock()
    repo.fail_job_and_release = AsyncMock()
    with patch.object(svc, "wait_for_media", new=AsyncMock(side_effect=svc.GptunnelError("failed"))):
        await service._resume_orphan(_stuck_job())

    repo.fail_job_and_release.assert_awaited_once()
    repo.complete_job_with_photo.assert_not_awaited()


def _upload(content=b"jpeg-bytes") -> StarletteUploadFile:
    return StarletteUploadFile(
        file=BytesIO(content),
        filename="room.jpg",
        headers=Headers({"content-type": "image/jpeg"}),
    )


def _redesign_data():
    from app.models.photo_generation import PhotoGenerationRequestCreate
    return PhotoGenerationRequestCreate(
        generation_type="redesign", mode="interior", room_id=1, style_id=2,
        product_ids=[], placements=[], idempotency_key="idem-ai-1",
    )


@pytest.mark.asyncio
async def test_create_request_uploads_source_and_sets_gptunnel():
    service, repo = _service()
    repo.get_active_style = AsyncMock(return_value={"id": 2, "name": "Loft"})
    repo.get_room = AsyncMock(return_value={"id": 1, "name": "Спальня"})
    repo.get_generation_price = AsyncMock(return_value=20)
    repo.get_prompt_setting = AsyncMock(return_value="base")
    repo.get_prompt_template = AsyncMock(return_value="tpl")
    repo.create_generation_job_with_reservation = AsyncMock(
        return_value={"id": 99, "status": "pending"})

    upload_ret = {"public_url": "https://erablaga.ru/static/mediabucket/photo-generation/sources/s.jpg",
                  "variants": {}}
    with patch.object(svc, "upload_image", new=AsyncMock(return_value=upload_ret)), \
         patch.object(svc, "normalize_orientation", new=lambda b: b):
        await service.create_request(oauth_account_id=42, data=_redesign_data(), file=_upload())

    kwargs = repo.create_generation_job_with_reservation.await_args.kwargs
    assert kwargs["provider"] == "gptunnel"
    # URL хранится как вернул S3-клиент — абсолютным, без преобразований.
    assert kwargs["source_image_url"] == (
        "https://erablaga.ru/static/mediabucket/photo-generation/sources/s.jpg"
    )


@pytest.mark.asyncio
async def test_create_request_text_without_file_goes_to_gptunnel():
    """text-to-image: фото нет, но генерация всё равно реальная."""
    from app.models.photo_generation import PhotoGenerationRequestCreate

    service, repo = _service()
    repo.get_generation_price = AsyncMock(return_value=20)
    repo.create_generation_job_with_reservation = AsyncMock(
        return_value={"id": 99, "status": "pending"})
    data = PhotoGenerationRequestCreate(
        generation_type="text", prompt="Уютная кухня в стиле лофт",
        product_ids=[], placements=[], idempotency_key="idem-text-1",
    )

    await service.create_request(oauth_account_id=42, data=data, file=None)

    kwargs = repo.create_generation_job_with_reservation.await_args.kwargs
    assert kwargs["provider"] == "gptunnel"
    assert kwargs["source_image_url"] is None
    assert kwargs["resolved_prompt"] == "Уютная кухня в стиле лофт"


@pytest.mark.asyncio
async def test_ai_generation_text_sends_prompt_without_images():
    service, repo = _service()
    repo.get_job_product_image_urls = AsyncMock(return_value=[])
    repo.set_job_provider_request_id = AsyncMock()
    repo.complete_job_with_photo = AsyncMock(return_value={})
    job = {
        "id": 99, "provider": "gptunnel", "resolved_prompt": "Кухня в лофте",
        "meta": '{"generation_type": "text"}',
    }
    upload_ret = {"public_url":
                  "https://erablaga.ru/static/mediabucket/photo-generation/results/r.jpg",
                  "variants": {}}
    with patch.object(svc, "create_media_task", new=AsyncMock(return_value="task-1")) as create, \
         patch.object(svc, "wait_for_media", new=AsyncMock(return_value="https://x/r.jpg")), \
         patch.object(svc, "download_media", new=AsyncMock(return_value=(b"img", "image/jpeg"))), \
         patch.object(svc, "upload_image", new=AsyncMock(return_value=upload_ret)):
        await service._run_ai_generation(42, 99, job)

    assert create.await_args.kwargs["images"] == []
    assert create.await_args.kwargs["prompt"] == "Кухня в лофте"
    repo.fail_job_and_release.assert_not_awaited()


@pytest.mark.asyncio
async def test_build_tryon_prompt_orders_boxes_and_resolves_names():
    service, repo = _service()
    repo.get_prompt_setting = AsyncMock(side_effect=lambda key: {
        "base_tryon": "BASE",
        "tryon_products_instruction": "Items: {items}",
    }.get(key))
    repo.get_product_prompt_facts = AsyncMock(return_value={
        10: {"name": "Диван", "category_id": 5, "category_name": "Диваны",
             "attributes": {1256: ["220"], 1253: ["95"], 1252: ["85"]}},
        20: {"name": "Обои Mojito", "category_id": 572, "category_name": "Рулонные обои",
             "attributes": {1105: ["1,06х10,05"]}},
    })

    prompt = await service.build_tryon_prompt(
        product_ids_in_order=[10, 20, 10], room_dimensions="ceiling height 2.7 m",
    )

    assert (
        "box 1: image 3 — [OBJECT] Диваны «Диван» (size: width 220 cm, depth 95 cm, height 85 cm)"
        in prompt
    )
    assert (
        "box 2: image 4 — [SURFACE MATERIAL] Рулонные обои «Обои Mojito» "
        "(size: roll 1.06 m wide, 10.05 m long)" in prompt
    )
    # Диван во второй рамке — та же картинка, а не новая.
    assert "box 3: image 3 — [OBJECT]" in prompt

    assert "BASE" in prompt
    assert "1" in prompt and "Диван" in prompt
    assert "3" in prompt  # третья рамка
    # порядок: рамка 1 → Диван, рамка 2 → Лампа, рамка 3 → Диван
    assert prompt.index("Диван") < prompt.index("Обои Mojito")


@pytest.mark.asyncio
async def test_build_tryon_prompt_missing_product_raises():
    service, repo = _service()
    repo.get_prompt_setting = AsyncMock(return_value="X")
    repo.get_product_prompt_facts = AsyncMock(return_value={  # 20 отсутствует
        10: {"name": "Диван", "category_id": None, "category_name": None, "attributes": {}},
    })
    from app.exceptions import NotFoundError
    with pytest.raises(NotFoundError):
        await service.build_tryon_prompt(product_ids_in_order=[10, 20])


def _tryon_data():
    from app.models.photo_generation import Box, PhotoGenerationRequestCreate, Placement
    return PhotoGenerationRequestCreate(
        generation_type="tryon",
        placements=[Placement(product_id=10, box=Box(x=0.1, y=0.1, w=0.2, h=0.2))],
        idempotency_key="idem-tryon-1",
    )


@pytest.mark.asyncio
async def test_create_request_tryon_rejects_product_without_image():
    service, repo = _service()
    repo.get_existing_product_ids = AsyncMock(return_value={10})
    repo.get_generation_price = AsyncMock(return_value=20)
    repo.get_product_image_counts = AsyncMock(return_value={})  # у товара 10 нет фото
    from app.exceptions import NotFoundError
    with patch.object(svc, "normalize_orientation", new=lambda b: b), \
         patch.object(svc, "upload_image", new=AsyncMock()):
        with pytest.raises(NotFoundError, match="нет изображения"):
            await service.create_request(
                oauth_account_id=42, data=_tryon_data(), file=_upload())


@pytest.mark.asyncio
async def test_create_request_rejected_when_generation_disabled():
    """Выключенный рубильник отказывает до валидации, резерва и загрузки файла."""
    from fastapi import HTTPException

    service, repo = _service()
    repo.get_generation_settings = AsyncMock(return_value={
        "generation_enabled": False, "updated_by": None, "updated_at": None,
    })
    repo.reserve_balance = AsyncMock()
    with patch.object(svc, "upload_image", new=AsyncMock()) as upload:
        with pytest.raises(HTTPException) as exc:
            await service.create_request(
                oauth_account_id=42, data=_tryon_data(), file=_upload()
            )

    assert exc.value.status_code == 503
    assert exc.value.detail == "Генерация временно недоступна"
    repo.reserve_balance.assert_not_awaited()
    upload.assert_not_awaited()


@pytest.mark.asyncio
async def test_generation_enabled_by_default_without_settings_row():
    """Ненакатанная миграция 135 не должна выключать генерацию."""
    service, repo = _service()
    repo.get_generation_settings = AsyncMock(return_value=None)
    assert await service.is_generation_enabled() is True


def test_tryon_image_numbers_follow_first_appearance():
    assert svc.tryon_product_image_numbers([7, 5, 7, 9, 5]) == {7: 3, 5: 4, 9: 5}


@pytest.mark.asyncio
async def test_definite_provider_rejection_is_not_retryable():
    service, repo = _service()
    repo.get_job_product_image_urls = AsyncMock(return_value=[])
    repo.set_job_provider_request_id = AsyncMock()
    repo.fail_job_and_release = AsyncMock()
    job = {"resolved_prompt": "prompt",
           "meta": '{"source_image_url": "/static/mediabucket/photo-generation/sources/s.jpg"}'}
    rejected = svc.GptunnelError("400: too many images", definite=True)

    with patch.object(svc, "create_media_task", new=AsyncMock(side_effect=rejected)):
        await service._run_ai_generation(42, 99, job)

    assert repo.fail_job_and_release.await_args.kwargs["retryable"] is False


@pytest.mark.asyncio
async def test_failed_generation_stays_retryable():
    service, repo = _service()
    repo.get_job_product_image_urls = AsyncMock(return_value=[])
    repo.set_job_provider_request_id = AsyncMock()
    repo.fail_job_and_release = AsyncMock()
    job = {"resolved_prompt": "prompt",
           "meta": '{"source_image_url": "/static/mediabucket/photo-generation/sources/s.jpg"}'}

    with patch.object(svc, "create_media_task", new=AsyncMock(return_value="task-1")),          patch.object(
             svc, "wait_for_media", new=AsyncMock(side_effect=svc.GptunnelError("failed")),
         ):
        await service._run_ai_generation(42, 99, job)

    assert repo.fail_job_and_release.await_args.kwargs["retryable"] is True


@pytest.mark.asyncio
async def test_missing_input_images_are_not_retryable():
    service, repo = _service()
    repo.fail_job_and_release = AsyncMock()
    await service._run_ai_generation(42, 99, {"resolved_prompt": "prompt", "meta": "{}"})
    assert repo.fail_job_and_release.await_args.kwargs["retryable"] is False
