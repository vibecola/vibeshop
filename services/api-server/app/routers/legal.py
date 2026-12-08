from typing import Annotated

from fastapi import APIRouter, Depends

from app.models.legal import LegalDocResponse, LegalDocument, LegalFormat
from app.services.legal import LegalService

router = APIRouter(prefix="/legal", tags=["Legal"])

# --- Dependencies ---

def get_legal_service() -> LegalService:
    return LegalService()

LegalServiceDep = Annotated[LegalService, Depends(get_legal_service)]

# --- Routes ---

@router.get("/{document}", response_model=LegalDocResponse)
async def get_legal_document(
    document: LegalDocument,
    service: LegalServiceDep,
    format: LegalFormat = LegalFormat.MARKDOWN,
):
    """Текст юридического документа в выбранном формате (Публичный)."""
    return service.get_document(document, format)
