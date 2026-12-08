from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from app.clients.gptunnel import GptunnelError
from app.services import support_ai as ai
from app.services.support_ai import (
    SUPPORT_AI_MAX_MESSAGES,
    build_context,
    extract_tagged,
)


def _msg(id_, role, body, *, media=None, deleted_at=None):
    return {
        "id": id_,
        "author_role": role,
        "body": body,
        "media": media or [],
        "deleted_at": deleted_at,
    }


# --- сборка переписки ---


def test_context_marks_roles_by_words():
    context = build_context([_msg(1, "user", "не грузится файл"), _msg(2, "admin", "проверим")])
    assert context == "Пользователь: не грузится файл\nПоддержка: проверим"


def test_context_keeps_order():
    context = build_context([_msg(1, "user", "раз"), _msg(2, "admin", "два"), _msg(3, "user", "три")])
    assert context.splitlines() == ["Пользователь: раз", "Поддержка: два", "Пользователь: три"]


def test_context_names_system_role():
    assert build_context([_msg(1, "system", "обращение закрыто")]) == "Система: обращение закрыто"


def test_context_skips_deleted():
    """Удалённого сообщения в разговоре нет, значит нет и в пересказе."""
    context = build_context([_msg(1, "user", "видно"), _msg(2, "admin", "стёрто", deleted_at="2026-01-01")])
    assert context == "Пользователь: видно"


def test_context_marks_photo():
    context = build_context([_msg(1, "user", "вот скриншот", media=[{"url": "http://x/1.png"}])])
    assert context == "Пользователь: вот скриншот [фото]"


def test_context_photo_without_text_is_not_empty_line():
    """Переписка из одних скриншотов не должна стать пачкой пустых строк."""
    assert build_context([_msg(1, "user", "", media=[{"url": "http://x/1.png"}])]) == "Пользователь: [фото]"


def test_context_skips_message_without_text_and_media():
    assert build_context([_msg(1, "user", "   ")]) == ""


def test_context_keeps_only_last_messages():
    messages = [_msg(i, "user", f"строка {i}") for i in range(1, SUPPORT_AI_MAX_MESSAGES + 11)]
    lines = build_context(messages).splitlines()
    assert len(lines) == SUPPORT_AI_MAX_MESSAGES
    assert lines[-1] == f"Пользователь: строка {SUPPORT_AI_MAX_MESSAGES + 10}"


def test_context_trims_long_message():
    context = build_context([_msg(1, "user", "я" * 5000)])
    assert len(context) < 2200


def test_context_trims_total_length_from_the_start():
    """Режем начало: конец переписки это и есть «на чём стоит разговор»."""
    messages = [_msg(i, "user", "я" * 1500) for i in range(1, SUPPORT_AI_MAX_MESSAGES + 1)]
    context = build_context(messages)
    assert len(context) <= 12000
    assert context.endswith("я")


def test_context_empty_for_empty_ticket():
    assert build_context([]) == ""


# --- разбор тега ---


def test_extract_takes_tag_content():
    assert extract_tagged("<text>ответ</text>") == "ответ"


def test_extract_drops_preamble():
    """Ради этого тег и заведён: «Конечно, вот текст:» в поле не попадает."""
    answer = 'Конечно! Вот переписанный текст:\n<text>Добрый день.</text>\nГотово.'
    assert extract_tagged(answer) == "Добрый день."


def test_extract_keeps_line_breaks_inside_tag():
    assert extract_tagged("<text>Проблема: раз\nСейчас: два</text>") == "Проблема: раз\nСейчас: два"


def test_extract_takes_first_block():
    assert extract_tagged("<text>один</text><text>два</text>") == "один"


def test_extract_without_tag_is_error():
    with pytest.raises(GptunnelError):
        extract_tagged("Добрый день, чем помочь?")


def test_extract_empty_tag_is_error():
    with pytest.raises(GptunnelError):
        extract_tagged("<text>   </text>")


# --- сервис ---

ADMIN = {"id": 9, "user_type": "admin"}
COMPANY = {"id": 3, "user_type": "company"}


_NOT_GIVEN = object()  # None сам по себе — валидное «тикета нет», в отличие от «не передали»


def _service(*, ticket=_NOT_GIVEN, messages=None):
    repo = MagicMock()
    repo.get_ticket = AsyncMock(return_value={"id": 1} if ticket is _NOT_GIVEN else ticket)
    repo.list_messages = AsyncMock(return_value=messages or [])
    return ai.SupportAiService(repo), repo


@pytest.mark.asyncio
async def test_summary_returns_tag_content(monkeypatch):
    service, _ = _service(messages=[_msg(1, "user", "не приходит письмо")])
    monkeypatch.setattr(
        ai, "chat_completion", AsyncMock(return_value="<text>Проблема: письмо</text>")
    )

    assert await service.summarize(ticket_id=1, current_user=ADMIN) == "Проблема: письмо"


@pytest.mark.asyncio
async def test_summary_sends_context_and_prompt(monkeypatch):
    service, _ = _service(messages=[_msg(1, "user", "не приходит письмо")])
    ask = AsyncMock(return_value="<text>ок</text>")
    monkeypatch.setattr(ai, "chat_completion", ask)

    await service.summarize(ticket_id=1, current_user=ADMIN)

    sent = ask.await_args.args[0]
    assert sent[0]["role"] == "system"
    assert "<text>" in sent[0]["content"]
    assert sent[1]["role"] == "user"
    assert "Пользователь: не приходит письмо" in sent[1]["content"]


@pytest.mark.asyncio
async def test_summary_frames_conversation_as_data(monkeypatch):
    """Переписка едет в рамке: иначе модель отвечает на неё вместо пересказа."""
    service, _ = _service(messages=[_msg(1, "user", "а ты кто?")])
    ask = AsyncMock(return_value="<text>ок</text>")
    monkeypatch.setattr(ai, "chat_completion", ask)

    await service.summarize(ticket_id=1, current_user=ADMIN)

    content = ask.await_args.args[0][1]["content"]
    assert "<переписка>" in content and "</переписка>" in content


@pytest.mark.asyncio
async def test_summary_rejects_non_admin(monkeypatch):
    service, _ = _service(messages=[_msg(1, "user", "текст")])
    monkeypatch.setattr(ai, "chat_completion", AsyncMock(return_value="<text>ок</text>"))

    with pytest.raises(HTTPException) as e:
        await service.summarize(ticket_id=1, current_user=COMPANY)
    assert e.value.status_code == 403


@pytest.mark.asyncio
async def test_summary_missing_ticket_is_404():
    service, _ = _service(ticket=None)
    with pytest.raises(HTTPException) as e:
        await service.summarize(ticket_id=777, current_user=ADMIN)
    assert e.value.status_code == 404


@pytest.mark.asyncio
async def test_summary_empty_ticket_is_400():
    service, _ = _service(messages=[])
    with pytest.raises(HTTPException) as e:
        await service.summarize(ticket_id=1, current_user=ADMIN)
    assert e.value.status_code == 400


@pytest.mark.asyncio
async def test_summary_provider_failure_is_503(monkeypatch):
    """Провайдер отвалился — это отказ внешней службы, а не поломка нашей."""
    service, _ = _service(messages=[_msg(1, "user", "текст")])
    monkeypatch.setattr(ai, "chat_completion", AsyncMock(side_effect=GptunnelError("down")))

    with pytest.raises(HTTPException) as e:
        await service.summarize(ticket_id=1, current_user=ADMIN)
    assert e.value.status_code == 503


@pytest.mark.asyncio
async def test_summary_answer_without_tag_is_503(monkeypatch):
    service, _ = _service(messages=[_msg(1, "user", "текст")])
    monkeypatch.setattr(ai, "chat_completion", AsyncMock(return_value="просто текст"))

    with pytest.raises(HTTPException) as e:
        await service.summarize(ticket_id=1, current_user=ADMIN)
    assert e.value.status_code == 503


@pytest.mark.asyncio
async def test_summary_does_not_write_to_ticket(monkeypatch):
    """Выжимка ничего не пишет в переписку: она только для администратора."""
    service, repo = _service(messages=[_msg(1, "user", "текст")])
    monkeypatch.setattr(ai, "chat_completion", AsyncMock(return_value="<text>ок</text>"))

    await service.summarize(ticket_id=1, current_user=ADMIN)

    assert not repo.add_message.called


@pytest.mark.asyncio
async def test_rewrite_returns_tag_content(monkeypatch):
    service, _ = _service()
    monkeypatch.setattr(
        ai, "chat_completion", AsyncMock(return_value="<text>Добрый день. Проверяем.</text>")
    )

    result = await service.rewrite(text="щас гляну", current_user=ADMIN)
    assert result == "Добрый день. Проверяем."


@pytest.mark.asyncio
async def test_rewrite_sends_only_the_text(monkeypatch):
    """Переписыванию стиля контекст обращения не нужен: платим за длину."""
    service, repo = _service()
    ask = AsyncMock(return_value="<text>ок</text>")
    monkeypatch.setattr(ai, "chat_completion", ask)

    await service.rewrite(text="  щас гляну  ", current_user=ADMIN)

    content = ask.await_args.args[0][1]["content"]
    assert "щас гляну" in content
    assert not repo.list_messages.called


@pytest.mark.asyncio
async def test_rewrite_frames_draft_as_data(monkeypatch):
    """Черновик-вопрос не должен читаться как вопрос к модели.

    Живой провайдер на голое «а скрин можешь скинуть?» отвечал «я не умею
    присылать картинки»: без рамки текст выглядит обращением к собеседнику.
    """
    service, _ = _service()
    ask = AsyncMock(return_value="<text>ок</text>")
    monkeypatch.setattr(ai, "chat_completion", ask)

    await service.rewrite(text="а скрин можешь скинуть?", current_user=ADMIN)

    content = ask.await_args.args[0][1]["content"]
    assert "<черновик>" in content and "</черновик>" in content
    assert "а скрин можешь скинуть?" in content


@pytest.mark.asyncio
async def test_rewrite_prompt_forbids_lecturing(monkeypatch):
    """На мат в черновике модель отвечала «ваше поведение неприемлемо».

    Убрать грубость и есть смысл кнопки, а отповедь автору вместо редактуры
    делает её бесполезной ровно там, где она нужнее всего.

    Сторожим наличие правила, а не его формулировку. Первая версия теста
    цитировала три фразы из промпта — и упала на редактуре промпта, хотя
    правило тогда пропало по-настоящему: отличить одно от другого по цитатам
    нельзя. Теперь правило — именованный кусок, переписывать его текст можно
    свободно, а вот выпасть при переписывании промпта оно молча не может.
    """
    service, _ = _service()
    ask = AsyncMock(return_value="<text>ок</text>")
    monkeypatch.setattr(ai, "chat_completion", ask)

    await service.rewrite(text="да задолбали вы уже", current_user=ADMIN)

    prompt = ask.await_args.args[0][0]["content"]
    assert ai._RUDENESS_RULE.strip(), "правило выхолощено до пустой строки"
    assert ai._RUDENESS_RULE in prompt


@pytest.mark.asyncio
async def test_rewrite_rejects_non_admin():
    service, _ = _service()
    with pytest.raises(HTTPException) as e:
        await service.rewrite(text="текст", current_user=COMPANY)
    assert e.value.status_code == 403


@pytest.mark.asyncio
async def test_rewrite_empty_text_is_400():
    service, _ = _service()
    with pytest.raises(HTTPException) as e:
        await service.rewrite(text="   ", current_user=ADMIN)
    assert e.value.status_code == 400


@pytest.mark.asyncio
async def test_rewrite_too_long_text_is_400():
    """Обрезать чужой текст молча нельзя: человек не поймёт, куда делся хвост."""
    service, _ = _service()
    with pytest.raises(HTTPException) as e:
        await service.rewrite(text="я" * (ai.SUPPORT_AI_MAX_REWRITE_CHARS + 1), current_user=ADMIN)
    assert e.value.status_code == 400


@pytest.mark.asyncio
async def test_rewrite_provider_failure_is_503(monkeypatch):
    service, _ = _service()
    monkeypatch.setattr(ai, "chat_completion", AsyncMock(side_effect=GptunnelError("down")))
    with pytest.raises(HTTPException) as e:
        await service.rewrite(text="текст", current_user=ADMIN)
    assert e.value.status_code == 503
