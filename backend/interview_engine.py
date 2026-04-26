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
        from backend.config import get_settings

        s = get_settings()

        # Cap transcript size to keep the prompt small. For very long
        # interviews, keep the first 2 turns (problem framing) and the
        # last N turns (deep-dive + decisions) — the bits that matter
        # most for scoring.
        MAX_TURNS = 18
        condensed = history
        if len(history) > MAX_TURNS:
            condensed = history[:2] + history[-(MAX_TURNS - 2):]
        transcript = _format_transcript(condensed)
        # Hard char cap as a final safety net.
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

        # Pick evaluator backend.
        if (s.EVAL_PROVIDER or "ollama").lower() == "github":
            from backend.llm.github_models_client import GitHubModelsClient

            eval_client = GitHubModelsClient()
        else:
            # Use a dedicated (smaller/faster) Ollama model + a longer
            # timeout if configured. Falls back to the main client otherwise.
            eval_model = s.OLLAMA_EVAL_MODEL or self.client.model
            if (
                eval_model != self.client.model
                or s.OLLAMA_EVAL_TIMEOUT != s.OLLAMA_TIMEOUT
            ):
                eval_client = OllamaClient(model=eval_model)
                eval_client.timeout = s.OLLAMA_EVAL_TIMEOUT
            else:
                eval_client = self.client

        return await eval_client.chat_structured(messages, EvaluationModel, temperature=0.1)


def _format_transcript(history: List[Dict[str, str]]) -> str:
    lines = []
    for m in history:
        role = m["role"].upper()
        lines.append(f"{role}: {m['content']}")
    return "\n".join(lines)
