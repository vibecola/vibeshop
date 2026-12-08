
from pydantic import BaseModel, Field


# --- Visual Search Models (Existing) ---
class Box(BaseModel):
    x1: int
    y1: int
    x2: int
    y2: int

class DetectedObject(BaseModel):
    class_name: str = Field(..., alias="class")
    confidence: float
    box: Box

class DetectResponse(BaseModel):
    objects: list[DetectedObject]
    saved_image: str

class SearchCrop(BaseModel):
    x1: int
    y1: int
    x2: int
    y2: int

class SearchRequest(BaseModel):
    file_name: str
    crop: SearchCrop | None = None

class SearchResultItem(BaseModel):
    id: int
    score: float

class SearchResponse(BaseModel):
    results: list[SearchResultItem]


# --- Typesense Scoped Key ---

class ScopedSearchKeyResponse(BaseModel):
    key: str
    expires_at: int
    node_url: str


# --- Search Log ---

class SearchLogRequest(BaseModel):
    q: str = Field(..., min_length=1, max_length=500)
    key: str = Field(..., description="Scoped Search Key, полученный от /search/key")
