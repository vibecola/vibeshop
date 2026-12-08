"""Выжимка причины отказа из error_message джобы генерации.

Клиент GPTunnel пишет ошибку f-строкой, поэтому в БД лежит repr питоновского
словаря с промптом на несколько экранов. Админке нужна одна строка — та, что
провайдер адресовал человеку.
"""
from app.services.admin_payments import _provider_error_reason

# Реальный ответ провайдера: промпт укорочен, структура и кавычки — как в БД.
REAL_BLOB = (
    "GPTunnel /media/result code=1: {'code': 1, 'id': '6a40fcb8752fd800015f6f0b', "
    "'created_at': 1782643896, 'model': 'nano-banana-2-gemini', "
    "'prompt': \"The first image is the user's real room photo — use it as the "
    "clean base for the result and edit THIS image. Box 1: ПС СТИЛЬЕ.\", "
    "'status': 'failed', 'url': None, 'message': 'Internal server error.'}"
)


def test_extracts_provider_message_and_drops_prompt():
    reason = _provider_error_reason(REAL_BLOB)

    assert reason == "GPTunnel /media/result code=1 — Internal server error."
    # Промпт в админку не протекает — ради этого всё и затевалось.
    assert "The first image" not in reason


def test_falls_back_to_status_when_message_absent():
    blob = "GPTunnel /media/result code=7: {'code': 7, 'status': 'moderation', 'url': None}"

    assert _provider_error_reason(blob) == "GPTunnel /media/result code=7 — статус moderation"


def test_parses_json_payload_too():
    blob = 'GPTunnel /media/create вернул 502: {"error": "bad gateway"}'

    assert _provider_error_reason(blob) == "GPTunnel /media/create вернул 502 — bad gateway"


def test_keeps_plain_messages_as_is():
    assert _provider_error_reason("Истёк срок ожидания результата GPTunnel") == (
        "Истёк срок ожидания результата GPTunnel"
    )


def test_survives_broken_payload():
    # Обрезанный словарь не должен ронять карточку — остаётся осмысленный префикс.
    blob = "GPTunnel /media/result code=1: {'code': 1, 'message': 'oops"

    assert _provider_error_reason(blob) == "GPTunnel /media/result code=1"


def test_empty_input_gives_none():
    assert _provider_error_reason(None) is None
    assert _provider_error_reason("") is None


def test_reason_is_capped():
    blob = "GPTunnel /media/result code=1: " + repr({"message": "ы" * 900})

    assert len(_provider_error_reason(blob)) <= 300
