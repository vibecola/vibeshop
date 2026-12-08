"""Pydantic-миксины для response-моделей."""
from pydantic import BaseModel


class AbsoluteUrlsMixin(BaseModel):
    """Миксин для response-моделей.

    После миграции на S3 URL медиафайлов хранятся в БД абсолютными и
    отдаются как есть — миксин больше ничего не преобразует, оставлен
    как базовый класс, чтобы не менять сигнатуры моделей.

    Использование: class MyResponse(AbsoluteUrlsMixin, BaseModel): ...
    """
