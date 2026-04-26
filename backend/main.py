import uuid
from typing import List, Dict

from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session as DBSession

from backend.config import get_settings
from backend.database import init_db, get_db, SessionLocal
from backend.models import Session as SessionModel, Message, Evaluation as EvaluationORM
from backend.schemas import (
    CreateSessionRequest,
    CreateSessionResponse,
    ChatRequest,
    ChatResponse,
    EvaluateRequest,
    LLMSelection,
    SessionOut,
    MessageOut,
    EvaluationResponse,
)
from backend.interview_engine import InterviewEngine
from backend.llm.ollama_client import OllamaError
from backend.llm import factory as llm_factory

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


def _client_from(llm: LLMSelection | None):
    """Build an LLM client from a request-level selection. None -> server default."""
    if llm is None:
        return None
    return llm_factory.make_client(provider=llm.provider, model=llm.model)


async def _interview_event_gen(
    *,
    session_id: str,
    topic: str,
    phase: str,
    design_context: dict,
    history: List[Dict[str, str]],
    llm: LLMSelection | None = None,
):
    """Shared SSE event generator for chat / retry / edit_last endpoints.

    Emits:
      token       -> incremental LLM tokens
      warning     -> non-fatal mid-stream issue (partial content kept)
      stream_end  -> LLM finished streaming (client should drop the cursor)
      done        -> assistant message persisted + phase/context updated
      error       -> failure with no usable content
    """
    import json as _json

    full_reply_parts: List[str] = []
    truncated = False
    truncate_reason: str | None = None
    client = _client_from(llm)

    try:
        async for chunk in engine.next_turn_stream(
            topic, phase, design_context, history, client=client
        ):
            full_reply_parts.append(chunk)
            yield f"data: {_json.dumps({'type': 'token', 'content': chunk})}\n\n"
    except OllamaError as e:
        # If we already have some tokens, keep them and treat as a truncated success.
        if full_reply_parts:
            truncated = True
            truncate_reason = str(e)
            yield (
                "data: "
                + _json.dumps(
                    {
                        "type": "warning",
                        "detail": f"Stream cut short, keeping partial reply: {truncate_reason}",
                    }
                )
                + "\n\n"
            )
        else:
            # Nothing useful received — surface as a real error.
            yield f"data: {_json.dumps({'type': 'error', 'detail': str(e)})}\n\n"
            return

    # Tokens are done (or truncated). Tell the client to drop the cursor.
    yield f"data: {_json.dumps({'type': 'stream_end'})}\n\n"

    full_reply = "".join(full_reply_parts).strip()
    if truncated and full_reply:
        full_reply += "\n\n_(reply truncated — connection ended early)_"

    db2 = SessionLocal()
    try:
        db2.add(Message(session_id=session_id, role="assistant", content=full_reply))
        db2.commit()

        s2 = db2.get(SessionModel, session_id)
        new_history = [{"role": m.role, "content": m.content} for m in s2.messages]
        try:
            new_phase, new_ctx = await engine.update_phase_and_context(
                s2.topic, s2.phase, s2.design_context or {}, new_history, client=client
            )
            s2.phase = new_phase
            s2.design_context = new_ctx
            db2.commit()
            final_phase = new_phase
            final_ctx = new_ctx
        except OllamaError:
            final_phase = s2.phase
            final_ctx = s2.design_context or {}
    finally:
        db2.close()

    yield (
        "data: "
        + _json.dumps(
            {
                "type": "done",
                "phase": final_phase,
                "design_context": final_ctx,
                "truncated": truncated,
            }
        )
        + "\n\n"
    )


@app.on_event("startup")
def _startup() -> None:
    init_db()


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "model": settings.OLLAMA_MODEL}


@app.get("/providers")
def list_providers() -> dict:
    """Return available LLM providers + their models for the frontend selector."""
    return llm_factory.discover()


@app.post("/sessions", response_model=CreateSessionResponse)
async def create_session(
    payload: CreateSessionRequest, db: DBSession = Depends(get_db)
) -> CreateSessionResponse:
    session_id = uuid.uuid4().hex[:16]
    try:
        opening = await engine.opening(payload.topic, client=_client_from(payload.llm))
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
    client = _client_from(payload.llm)

    try:
        reply = await engine.next_turn(
            s.topic, s.phase, s.design_context or {}, history, client=client
        )
    except OllamaError as e:
        raise HTTPException(status_code=502, detail=str(e))

    db.add(Message(session_id=session_id, role="assistant", content=reply))
    db.commit()
    db.refresh(s)

    # Update phase + design context in background-style sync call
    new_history = [{"role": m.role, "content": m.content} for m in s.messages]
    try:
        new_phase, new_ctx = await engine.update_phase_and_context(
            s.topic, s.phase, s.design_context or {}, new_history, client=client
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


@app.post("/sessions/{session_id}/chat/stream")
async def chat_stream(
    session_id: str, payload: ChatRequest, db: DBSession = Depends(get_db)
):
    """Stream the interviewer's reply token-by-token via SSE.

    Event types:
      - data: {"type": "token", "content": "..."}        - one token chunk
      - data: {"type": "done", "phase": "...", "design_context": {...}} - end of stream
      - data: {"type": "error", "detail": "..."}         - on failure
    """
    s = db.get(SessionModel, session_id)
    if not s:
        raise HTTPException(status_code=404, detail="Session not found")
    if s.phase == "done":
        raise HTTPException(status_code=400, detail="Interview already completed")

    db.add(Message(session_id=session_id, role="user", content=payload.message))
    db.commit()
    db.refresh(s)

    history: List[Dict[str, str]] = [
        {"role": m.role, "content": m.content} for m in s.messages
    ]
    topic = s.topic
    phase = s.phase
    design_context = s.design_context or {}
    selection = payload.llm

    async def event_gen():
        async for ev in _interview_event_gen(
            session_id=session_id,
            topic=topic,
            phase=phase,
            design_context=design_context,
            history=history,
            llm=selection,
        ):
            yield ev

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/sessions/{session_id}/retry/stream")
async def retry_stream(
    session_id: str,
    payload: EvaluateRequest | None = None,
    db: DBSession = Depends(get_db),
):
    """Re-generate the assistant reply for the LAST user message (no new user msg added).

    Useful when the previous stream failed mid-way. If a partial assistant reply
    was saved, it is removed first so the regenerated reply replaces it.
    """
    s = db.get(SessionModel, session_id)
    if not s:
        raise HTTPException(status_code=404, detail="Session not found")
    if s.phase == "done":
        raise HTTPException(status_code=400, detail="Interview already completed")
    if not s.messages:
        raise HTTPException(status_code=400, detail="No messages to retry")

    # If the last message is an assistant reply, drop it so we regenerate.
    last = s.messages[-1]
    if last.role == "assistant":
        db.delete(last)
        db.commit()
        db.refresh(s)

    if not s.messages or s.messages[-1].role != "user":
        raise HTTPException(status_code=400, detail="No prior user message to retry")

    history: List[Dict[str, str]] = [
        {"role": m.role, "content": m.content} for m in s.messages
    ]
    topic = s.topic
    phase = s.phase
    design_context = s.design_context or {}
    selection = payload.llm if payload else None

    async def event_gen():
        async for ev in _interview_event_gen(
            session_id=session_id,
            topic=topic,
            phase=phase,
            design_context=design_context,
            history=history,
            llm=selection,
        ):
            yield ev

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/sessions/{session_id}/edit_last/stream")
async def edit_last_stream(
    session_id: str, payload: ChatRequest, db: DBSession = Depends(get_db)
):
    """Edit the last user message and re-stream the assistant reply.

    - Replaces the content of the most recent `user` message.
    - Drops any assistant message that came after it.
    - Re-streams a new reply with the edited turn.
    """
    s = db.get(SessionModel, session_id)
    if not s:
        raise HTTPException(status_code=404, detail="Session not found")
    if s.phase == "done":
        raise HTTPException(status_code=400, detail="Interview already completed")

    new_text = (payload.message or "").strip()
    if not new_text:
        raise HTTPException(status_code=400, detail="New message text is empty")

    # Find the last user message.
    last_user = None
    for m in reversed(s.messages):
        if m.role == "user":
            last_user = m
            break
    if last_user is None:
        raise HTTPException(status_code=400, detail="No user message to edit")

    # Drop every message after that user message (typically the assistant reply).
    for m in list(s.messages):
        if m.id > last_user.id:
            db.delete(m)

    # Update the user message content.
    last_user.content = new_text
    db.commit()
    db.refresh(s)

    history: List[Dict[str, str]] = [
        {"role": m.role, "content": m.content} for m in s.messages
    ]
    topic = s.topic
    phase = s.phase
    design_context = s.design_context or {}
    selection = payload.llm

    async def event_gen():
        async for ev in _interview_event_gen(
            session_id=session_id,
            topic=topic,
            phase=phase,
            design_context=design_context,
            history=history,
            llm=selection,
        ):
            yield ev

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/sessions/{session_id}/save_partial")
async def save_partial(
    session_id: str, payload: ChatRequest, db: DBSession = Depends(get_db)
) -> dict:
    """Persist a partial assistant reply that the user stopped mid-stream.

    Adds a `(stopped by user)` marker, then best-effort runs the phase
    classifier so the session state stays consistent.
    """
    s = db.get(SessionModel, session_id)
    if not s:
        raise HTTPException(status_code=404, detail="Session not found")

    content = (payload.message or "").strip()
    if not content:
        raise HTTPException(status_code=400, detail="No content to save")

    saved = content + "\n\n_(stopped by user)_"
    db.add(Message(session_id=session_id, role="assistant", content=saved))
    db.commit()

    history = [{"role": m.role, "content": m.content} for m in s.messages]
    try:
        new_phase, new_ctx = await engine.update_phase_and_context(
            s.topic, s.phase, s.design_context or {}, history, client=_client_from(payload.llm)
        )
        s.phase = new_phase
        s.design_context = new_ctx
        db.commit()
    except OllamaError:
        new_phase = s.phase
        new_ctx = s.design_context or {}

    return {"phase": new_phase, "design_context": new_ctx, "stopped": True}


@app.post("/sessions/{session_id}/evaluate", response_model=EvaluationResponse)
async def evaluate(
    session_id: str,
    payload: EvaluateRequest | None = None,
    db: DBSession = Depends(get_db),
) -> EvaluationResponse:
    s = db.get(SessionModel, session_id)
    if not s:
        raise HTTPException(status_code=404, detail="Session not found")

    history = [{"role": m.role, "content": m.content} for m in s.messages]
    selection = payload.llm if payload else None
    try:
        evaluation = await engine.evaluate(
            s.topic, s.design_context or {}, history, client=_client_from(selection)
        )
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
