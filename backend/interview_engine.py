from typing import List, Dict, Tuple, AsyncIterator, Optional
from pydantic import BaseModel, Field

from backend.llm.ollama_client import OllamaClient
from backend.llm.factory import LLMClient, make_client
from backend.llm.prompts import (
    INTERVIEWER_SYSTEM_PROMPT,
    OPENING_PROMPT,
    PHASE_TRANSITION_PROMPT,
    EVALUATION_PROMPT,
    build_phase_instruction,
)
from backend.schemas import EvaluationModel

PHASES = ["intro", "requirements", "high_level", "deep_dive", "evaluation", "done"]


class PhaseDecision(BaseModel):
    next_phase: str = Field(...)
    design_context: dict = Field(default_factory=dict)


class InterviewEngine:
    """Stateless orchestrator. Pass an LLM client into each call.

    A default client (built from .env) is created so existing callers
    that don't pass ``client=`` keep working.
    """

    def __init__(self, client: Optional[LLMClient] = None):
        self._default_client = client or OllamaClient()

    def _c(self, client: Optional[LLMClient]) -> LLMClient:
        return client or self._default_client

    # ---------------- Opening ----------------
    async def opening(self, topic: str, *, client: Optional[LLMClient] = None) -> str:
        c = self._c(client)
        messages = [
            {"role": "system", "content": INTERVIEWER_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": build_phase_instruction(topic, "intro", {}) + "\n" + OPENING_PROMPT,
            },
        ]
        return (await c.chat(messages, temperature=0.5)).strip()

    # ---------------- Turn ----------------
    async def next_turn(
        self,
        topic: str,
        phase: str,
        design_context: dict,
        history: List[Dict[str, str]],
        *,
        client: Optional[LLMClient] = None,
    ) -> str:
        c = self._c(client)
        system_msg = (
            INTERVIEWER_SYSTEM_PROMPT
            + "\n\n---\n\n"
            + build_phase_instruction(topic, phase, design_context)
        )
        messages = [{"role": "system", "content": system_msg}]
        messages.extend(history)
        return (await c.chat(messages, temperature=0.5)).strip()

    async def next_turn_stream(
        self,
        topic: str,
        phase: str,
        design_context: dict,
        history: List[Dict[str, str]],
        *,
        client: Optional[LLMClient] = None,
    ) -> AsyncIterator[str]:
        c = self._c(client)
        system_msg = (
            INTERVIEWER_SYSTEM_PROMPT
            + "\n\n---\n\n"
            + build_phase_instruction(topic, phase, design_context)
        )
        messages = [{"role": "system", "content": system_msg}]
        messages.extend(history)
        async for chunk in c.chat_stream(messages, temperature=0.5):
            yield chunk

    # ---------------- Phase transition ----------------
    async def update_phase_and_context(
        self,
        topic: str,
        phase: str,
        design_context: dict,
        history: List[Dict[str, str]],
        *,
        client: Optional[LLMClient] = None,
    ) -> Tuple[str, dict]:
        c = self._c(client)
        transcript = _format_transcript(history)
        messages = [
            {"role": "system", "content": PHASE_TRANSITION_PROMPT},
            {
                "role": "user",
                "content": (
                    f"TOPIC: {topic}\n"
                    f"CURRENT_PHASE: {phase}\n"
                    f"CURRENT_DESIGN_CONTEXT: {design_context}\n"
                    f"TRANSCRIPT:\n{transcript}"
                ),
            },
        ]
        try:
            decision = await c.chat_structured(messages, PhaseDecision)
        except Exception:
            return phase, design_context

        next_phase = decision.next_phase if decision.next_phase in PHASES else phase
        # Don't allow skipping more than one phase forward.
        if PHASES.index(next_phase) > PHASES.index(phase) + 1:
            next_phase = PHASES[PHASES.index(phase) + 1]
        # Don't go backwards.
        if PHASES.index(next_phase) < PHASES.index(phase):
            next_phase = phase
        return next_phase, decision.design_context or design_context

    # ---------------- Evaluation ----------------
    async def evaluate(
        self,
        topic: str,
        design_context: dict,
        history: List[Dict[str, str]],
        *,
        client: Optional[LLMClient] = None,
    ) -> EvaluationModel:
        # Cap transcript size to keep the prompt small.
        MAX_TURNS = 18
        condensed = history
        if len(history) > MAX_TURNS:
            condensed = history[:2] + history[-(MAX_TURNS - 2):]
        transcript = _format_transcript(condensed)
        MAX_CHARS = 12000
        if len(transcript) > MAX_CHARS:
            transcript = transcript[-MAX_CHARS:]

        messages = [
            {"role": "system", "content": EVALUATION_PROMPT},
            {
                "role": "user",
                "content": (
                    f"TOPIC: {topic}\n"
                    f"DESIGN_CONTEXT: {design_context}\n"
                    f"TRANSCRIPT:\n{transcript}"
                ),
            },
        ]

        if client is None:
            # Backward-compat: derive evaluator from .env (legacy behavior).
            from backend.config import get_settings

            s = get_settings()
            if (s.EVAL_PROVIDER or "ollama").lower() == "github":
                eval_client: LLMClient = make_client("github")
            else:
                eval_model = s.OLLAMA_EVAL_MODEL or self._default_client.model
                eval_client = make_client("ollama", model=eval_model, timeout=s.OLLAMA_EVAL_TIMEOUT)
        else:
            eval_client = client

        return await eval_client.chat_structured(messages, EvaluationModel, temperature=0.1)


def _format_transcript(history: List[Dict[str, str]]) -> str:
    lines = []
    for m in history:
        role = m["role"].upper()
        lines.append(f"{role}: {m['content']}")
    return "\n".join(lines)
