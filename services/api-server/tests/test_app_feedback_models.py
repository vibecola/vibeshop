import pytest
from pydantic import ValidationError

from app.models.app_feedback import MAX_BODY_LEN, FeedbackCreate, FeedbackStatus


def test_body_is_stripped():
    assert FeedbackCreate(body="  не грузится лента  ").body == "не грузится лента"


def test_blank_body_rejected():
    with pytest.raises(ValidationError):
        FeedbackCreate(body="   ")


def test_body_longer_than_limit_rejected():
    with pytest.raises(ValidationError):
        FeedbackCreate(body="я" * (MAX_BODY_LEN + 1))


def test_empty_email_becomes_none():
    """Незаполненное поле multipart приезжает как "", а не отсутствует.

    Без приведения к None `EmailStr` на пустой строке падает с ошибкой формата,
    то есть «почту не указали» выглядело бы как «почта кривая».
    """
    assert FeedbackCreate(body="проблема", email="").email is None
    assert FeedbackCreate(body="проблема", email="   ").email is None


def test_device_fields_are_not_part_of_the_body():
    """Техданные едут заголовками; в модели тела их полей нет.

    Pydantic по умолчанию лишние ключи игнорирует, поэтому проверяем отсутствие
    атрибута, а не отказ: важно, что значение не доедет до БД окольным путём.
    """
    data = FeedbackCreate(
        body="проблема", os_version="17.4", device_model="iPhone 14 Pro", device_id="d-1"
    )
    for field in ("os_version", "device_model", "device_id", "build_number"):
        assert not hasattr(data, field)
    assert set(FeedbackCreate.model_fields) == {"body", "email"}


def test_email_validated_when_given():
    with pytest.raises(ValidationError):
        FeedbackCreate(body="проблема", email="не-почта")
    assert FeedbackCreate(body="проблема", email="u@e.com").email == "u@e.com"


def test_only_two_statuses():
    assert {s.value for s in FeedbackStatus} == {"new", "resolved"}
