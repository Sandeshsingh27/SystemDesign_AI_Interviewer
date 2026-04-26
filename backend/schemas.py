from typing import List, Optional, Literal
from pydantic import BaseModel, Field


Phase = Literal["intro", "requirements", "high_level", "deep_dive", "evaluation", "done"]


class CreateSessionRequest(BaseModel):
    topic: str = Field(..., examples=["Design a URL Shortener"])


class CreateSessionResponse(BaseModel):
    session_id: str
    topic: str
    phase: Phase
    opening_message: str


class ChatRequest(BaseModel):
    message: str


class ChatResponse(BaseModel):
    session_id: str
    phase: Phase
    reply: str
    design_context: dict


class MessageOut(BaseModel):
    role: str
    content: str

    class Config:
        from_attributes = True


class SessionOut(BaseModel):
    id: str
    topic: str
    phase: Phase
    design_context: dict
    messages: List[MessageOut]

    class Config:
        from_attributes = True


class EvaluationModel(BaseModel):
    score: int = Field(..., ge=0, le=100)
    strengths: List[str]
    gaps: List[str]
    scalability: int = Field(..., ge=0, le=10)
    availability: int = Field(..., ge=0, le=10)
    bottlenecks: int = Field(..., ge=0, le=10)
    api_design: int = Field(..., ge=0, le=10)
    feedback: str
    suggested_level: Optional[str] = Field(default=None, description="e.g. L4 / L5 / L6")


class EvaluationResponse(BaseModel):
    session_id: str
    evaluation: EvaluationModel
