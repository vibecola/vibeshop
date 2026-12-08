from enum import Enum

from pydantic import BaseModel, Field


class LegalDocument(str, Enum):
    """Идентификаторы юридических документов (используются в пути запроса)."""

    PRIVACY_POLICY = "privacy-policy"
    USER_AGREEMENT = "user-agreement"


class LegalFormat(str, Enum):
    """Формат отдаваемого текста."""

    MARKDOWN = "markdown"
    TEXT = "text"


class LegalDocResponse(BaseModel):
    """Ответ с текстом юридического документа."""

    document: LegalDocument = Field(..., description="Идентификатор документа")
    format: LegalFormat = Field(..., description="Формат текста")
    content: str = Field(..., description="Текст документа")
    effective_date: str = Field(
        ..., description="Дата вступления редакции в силу (YYYY-MM-DD)"
    )
