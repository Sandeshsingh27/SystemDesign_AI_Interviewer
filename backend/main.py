import uuid
from typing import List, Dict

from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session as DBSession

from backend.config import get_settings
from backend.database import init_db, get_db
from backend.models import Session as SessionModel, Message, Evaluation as EvaluationORM
from backend.schemas import (
    CreateSessionRequest,
    CreateSessionResponse,
    ChatRequest,
    ChatResponse,
    SessionOut,
    MessageOut,
    EvaluationResponse,
)
from backend.interview_engine import InterviewEngine
from backend.llm.ollama_client import OllamaError

settings = get_settings()
app = FastAPI(title="AI System Design Interviewer", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

engine = InterviewEngine()


@app.on_event("startup")
def _startup() -> None:
    init_db()


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "model": settings.OLLAMA_MODEL}


@app.post("/sessions", response_model=CreateSessionResponse)
async def create_session(
    payload: CreateSessionRequest, db: DBSession = Depends(get_db)
) -> CreateSessionResponse:
    session_id = uuid.uuid4().hex[:16]
    try:
        opening = await engine.opening(payload.topic)
    except OllamaError as e:
        raise HTTPException(status_code=502, detail=str(e))

    s = SessionModel(
        id=session_id, topic=payload.topic, phase="intro", design_context={}
    )
    db.add(s)
    db.add(Message(session_id=session_id, role="assistant", content=opening))
    db.commit()

    return CreateSessionResponse(
        session_id=session_id,
        topic=payload.topic,
        phase="intro",
        opening_message=opening,
    )


@app.get("/sessions/{session_id}", response_model=SessionOut)
def get_session(session_id: str, db: DBSession = Depends(get_db)) -> SessionOut:
    s = db.get(SessionModel, session_id)
    if not s:
        raise HTTPException(status_code=404, detail="Session not found")
    return SessionOut(
        id=s.id,
        topic=s.topic,
        phase=s.phase,  # type: ignore[arg-type]
        design_context=s.design_context or {},
        messages=[MessageOut(role=m.role, content=m.content) for m in s.messages],
    )


@app.post("/sessions/{session_id}/chat", response_model=ChatResponse)
async def chat(
    session_id: str, payload: ChatRequest, db: DBSession = Depends(get_db)
) -> ChatResponse:
    s = db.get(SessionModel, session_id)
    if not s:
        raise HTTPException(status_code=404, detail="Session not found")
    if s.phase == "done":
        raise HTTPException(status_code=400, detail="Interview already completed")

    db.add(Message(session_id=session_id, role="user", content=payload.message))
    db.commit()
    db.refresh(s)

    history: List[Dict[str, str]] = [{"role": m.role, "content": m.content} for m in s.messages]

    try:
        reply = await engine.next_turn(s.topic, s.phase, s.design_context or {}, history)
    except OllamaError as e:
        raise HTTPException(status_code=502, detail=str(e))

    db.add(Message(session_id=session_id, role="assistant", content=reply))
    db.commit()
    db.refresh(s)

    # Update phase + design context in background-style sync call
    new_history = [{"role": m.role, "content": m.content} for m in s.messages]
    try:
        new_phase, new_ctx = await engine.update_phase_and_context(
            s.topic, s.phase, s.design_context or {}, new_history
        )
        s.phase = new_phase
        s.design_context = new_ctx
        db.commit()
    except OllamaError:
        pass

    return ChatResponse(
        session_id=session_id,
        phase=s.phase,  # type: ignore[arg-type]
        reply=reply,
        design_context=s.design_context or {},
    )


@app.post("/sessions/{session_id}/evaluate", response_model=EvaluationResponse)
async def evaluate(session_id: str, db: DBSession = Depends(get_db)) -> EvaluationResponse:
    s = db.get(SessionModel, session_id)
    if not s:
        raise HTTPException(status_code=404, detail="Session not found")

    history = [{"role": m.role, "content": m.content} for m in s.messages]
    try:
        evaluation = await engine.evaluate(s.topic, s.design_context or {}, history)
    except OllamaError as e:
        raise HTTPException(status_code=502, detail=str(e))

    # Persist (replace prior eval if any)
    if s.evaluation:
        db.delete(s.evaluation)
        db.commit()
    db.add(
        EvaluationORM(
            session_id=session_id,
            score=evaluation.score,
            data=evaluation.model_dump(),
        )
    )
    s.phase = "done"
    db.commit()

    return EvaluationResponse(session_id=session_id, evaluation=evaluation)


@app.get("/sessions", response_model=List[SessionOut])
def list_sessions(db: DBSession = Depends(get_db)) -> List[SessionOut]:
    rows = db.query(SessionModel).order_by(SessionModel.created_at.desc()).all()
    return [
        SessionOut(
            id=s.id,
            topic=s.topic,
            phase=s.phase,  # type: ignore[arg-type]
            design_context=s.design_context or {},
            messages=[MessageOut(role=m.role, content=m.content) for m in s.messages],
        )
        for s in rows
    ]
