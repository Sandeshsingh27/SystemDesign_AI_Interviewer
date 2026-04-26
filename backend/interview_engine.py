from typing import List, Dict, Tuple, AsyncIterator
from pydantic import BaseModel, Field

from backend.llm.ollama_client import OllamaClient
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
    def __init__(self, client: OllamaClient | None = None):
        self.client = client or OllamaClient()

    # ---------------- Opening ----------------
    async def opening(self, topic: str) -> str:
        messages = [
            {"role": "system", "content": INTERVIEWER_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": build_phase_instruction(topic, "intro", {}) + "\n" + OPENING_PROMPT,
            },
        ]
        return (await self.client.chat(messages, temperature=0.5)).strip()

    # ---------------- Turn ----------------
    async def next_turn(
        self,
        topic: str,
        phase: str,
        design_context: dict,
        history: List[Dict[str, str]],
    ) -> str:
        messages = [{"role": "system", "content": INTERVIEWER_SYSTEM_PROMPT}]
        messages.append(
            {
                "role": "system",
                "content": build_phase_instruction(topic, phase, design_context),
            }
        )
        messages.extend(history)
        return (await self.client.chat(messages, temperature=0.5)).strip()

    async def next_turn_stream(
        self,
        topic: str,
        phase: str,
        design_context: dict,
        history: List[Dict[str, str]],
    ) -> AsyncIterator[str]:
        messages = [{"role": "system", "content": INTERVIEWER_SYSTEM_PROMPT}]
        messages.append(
            {
                "role": "system",
                "content": build_phase_instruction(topic, phase, design_context),
            }
        )
        messages.extend(history)
        async for chunk in self.client.chat_stream(messages, temperature=0.5):
            yield chunk

    # ---------------- Phase transition ----------------
    async def update_phase_and_context(
        self,
        topic: str,
        phase: str,
        design_context: dict,
        history: List[Dict[str, str]],
    ) -> Tuple[str, dict]:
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
            decision = await self.client.chat_structured(messages, PhaseDecision)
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
    ) -> EvaluationModel:
        transcript = _format_transcript(history)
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
        return await self.client.chat_structured(messages, EvaluationModel, temperature=0.1)


def _format_transcript(history: List[Dict[str, str]]) -> str:
    lines = []
    for m in history:
        role = m["role"].upper()
        lines.append(f"{role}: {m['content']}")
    return "\n".join(lines)
