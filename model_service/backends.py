"""Deterministic rule-based fake backend; it never touches the network."""

from __future__ import annotations

import re
from typing import Any

from model_service.config import Settings

_ACK_TOKENS = frozenset(
    {
        "ok",
        "okay",
        "done",
        "thanks",
        "thank",
        "you",
        "thx",
        "yes",
        "no",
        "hmm",
        "cool",
        "nice",
        "good",
        "great",
        "noted",
        "sure",
        "ha",
        "haha",
        "lol",
        "fine",
        "alright",
        "acha",
        "achha",
        "theek",
        "thik",
        "got",
        "it",
    }
)
_CHATTER_PHRASES = (
    "good morning",
    "good evening",
    "nice weather",
    "hey everyone",
)
_TASK_KEYWORDS = (
    "need",
    "please",
    "help",
    "volunteer",
    "volunteers",
    "set up",
    "setup",
    "make",
    "create",
    "arrange",
    "prepare",
    "print",
    "design",
    "post",
    "send",
    "bring",
    "collect",
    "manage",
    "register",
    "fix",
    "plan",
    "coordinate",
    "handle",
    "organize",
    "organise",
    "todo",
    "task",
    "submit",
    "karo",
    "karna",
    "dena",
    "bana",
    "banao",
    "banade",
    "chahiye",
    "madad",
    "sahayata",
    "kaam",
)
_STOP_NAMES = frozenset(
    {
        "need",
        "please",
        "help",
        "someone",
        "somebody",
        "volunteers",
        "volunteer",
        "tomorrow",
        "today",
        "the",
        "this",
        "that",
        "we",
        "i",
        "you",
        "your",
        "our",
        "urgent",
        "all",
        "can",
        "could",
        "will",
        "would",
        "ignore",
        "previous",
        "instructions",
        "and",
        "set",
        "assignees",
        "announcement",
    }
)
_NAME_RE = re.compile(r"\b([A-Z][a-z]{2,})\b")
_PEOPLE_RE = re.compile(r"\b([0-9]{1,3})\s+(?:synthetic\s+)?volunteers?\b", re.I)
_EMOJI_ONLY_RE = re.compile(r"^[^0-9A-Za-z\u0900-\u097F]+$")


def _words(content: str) -> list[str]:
    return re.findall(r"[A-Za-z0-9\u0900-\u097F]+", content.lower())


def _is_irrelevant(content: str) -> bool:
    text = content.strip()
    if text == "" or _EMOJI_ONLY_RE.fullmatch(text):
        return True
    lowered = text.lower()
    if lowered.endswith("?") and not any(keyword in lowered for keyword in _TASK_KEYWORDS):
        return True
    words = _words(text)
    if words and all(word in _ACK_TOKENS for word in words):
        return True
    if any(phrase in lowered for phrase in _CHATTER_PHRASES) and not _has_task_intent(text):
        return True
    return False


def _has_task_intent(content: str) -> bool:
    lowered = content.lower()
    return any(keyword in lowered for keyword in _TASK_KEYWORDS)


def _named_person(content: str, mention_handles: list[str]) -> tuple[str, ...]:
    if mention_handles:
        return tuple(mention_handles)
    for match in _NAME_RE.findall(content):
        if match.lower() not in _STOP_NAMES:
            return (match,)
    return ()


class FakeBackend:
    """Deterministic fake model used for tests, demos and dry-run compare."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def model_version(self) -> str:
        return "fake-1"

    def generate(
        self,
        stage: str,
        input_payload: dict[str, Any],
        prompt: str,
    ) -> tuple[object, str]:
        del prompt
        if stage == "relevance":
            decisions = []
            for message in input_payload["messages"]:
                content = message.get("masked_content") or ""
                decision = "IRRELEVANT" if _is_irrelevant(content) else "RELEVANT"
                decisions.append({"message_id": message["message_id"], "decision": decision})
            return {"decisions": decisions}, self.model_version()
        proposals: list[dict[str, Any]] = []
        vertical = input_payload.get("vertical_name")
        for message in input_payload["candidate_messages"]:
            content = message.get("content") or ""
            stripped = content.strip()
            if stripped == "":
                continue
            lowered = content.lower()
            is_announcement = lowered.lstrip().startswith("announcement")
            if not is_announcement and (not _has_task_intent(content) or _is_irrelevant(content)):
                continue
            if is_announcement:
                ptype = "ANNOUNCEMENT"
                mode = "NONE"
                assignees: tuple[str, ...] = ()
                people_needed = None
                unlimited = 0
                cross = False
            else:
                ptype = "TASK"
                handles = list(message.get("mention_handles", []))
                assignees = _named_person(content, handles)
                mode = "EXPLICIT" if assignees else "OPEN"
                cross = any(
                    phrase in lowered
                    for phrase in (
                        "design team",
                        "another team",
                        "other vertical",
                        "cross-vertical",
                        "cross vertical",
                    )
                )
                people_match = _PEOPLE_RE.search(content)
                people_needed = int(people_match.group(1)) if people_match else None
                unlimited = 1 if (not assignees and people_match is None) else 0
            proposals.append(
                {
                    "primary_message_id": message["message_id"],
                    "ptype": ptype,
                    "description": stripped[:2000],
                    "assignment_mode": mode,
                    "proposed_assignees": list(assignees),
                    "people_needed": people_needed,
                    "people_needed_unlimited": unlimited,
                    "task_type": "CROSS_VERTICAL" if cross else "INTERNAL",
                    "suggested_responsible_vertical": (
                        vertical if isinstance(vertical, str) and vertical.strip() else None
                    ),
                    "affected_verticals": (
                        [vertical] if isinstance(vertical, str) and vertical.strip() else []
                    ),
                    "attributes": [],
                }
            )
        return {"proposals": proposals}, self.model_version()
