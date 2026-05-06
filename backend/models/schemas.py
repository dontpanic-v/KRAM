from pydantic import BaseModel, Field
from typing import List, Literal, Optional

class Turn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., max_length=200000)

class ChatRequest(BaseModel):
    message: str = Field(
        ...,
        min_length=1,
        max_length=200000,
        description="The question about Cambodian law"
    )
    conversation_id: Optional[str] = None
    history: List[Turn] = Field(
        default_factory=list,
        max_length=8,
        description="Recent conversation turns, oldest first"
    )

class ChunkSource(BaseModel):
    law_name: str
    law_code: str
    section_title: str
    page_number: int

class ChatResponse(BaseModel):
    role: str
    content: str
    sources: List[ChunkSource] = []
