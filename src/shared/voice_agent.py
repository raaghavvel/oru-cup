from __future__ import annotations

import json
import os
import re
from typing import Any


URGENT_KEYWORDS = (
    "urgent",
    "emergency",
    "baby",
    "infant",
    "medicine",
    "tablet",
    "elderly",
    "paati",
    "avasarama",
    "avasaram",
)

OFFER_KEYWORDS = (
    "offer",
    "extra",
    "spare",
    "too much",
    "made",
    "cooked",
    "free",
    "portions",
    "share",
    "excess",
)


def _build_read_back(parsed: dict[str, Any]) -> str:
    qty = parsed["quantity"]
    item = parsed["item"]
    urgency_text = "urgent" if parsed["urgent"] else "not urgent"
    if parsed["type"] == "offer":
        return f"Offer: {qty} {item}. Shall I post this?"
    return f"{qty} {item}, {urgency_text}. Shall I post this?"


def parse_transcript_locally(transcript: str) -> dict[str, Any]:
    """Deterministic fallback parser for Tamil/Tanglish/English transcripts."""
    text = transcript.strip()
    lower = text.lower()

    urgent = any(kw in lower for kw in URGENT_KEYWORDS)
    post_type = "offer" if any(kw in lower for kw in OFFER_KEYWORDS) else "request"

    # Extract leading or inline quantity (e.g. "2 eggs", "two eggs", "6 portions")
    word_numbers = {
        "one": "1",
        "two": "2",
        "three": "3",
        "four": "4",
        "five": "5",
        "six": "6",
        "oru": "1",
        "rendu": "2",
        "moonu": "3",
    }
    quantity = "1"
    qty_match = re.search(r"\b(\d+(?:\s*(?:portions?|cups?|packets?|tins?|kg|g|l|litres?))?)\b", lower)
    if qty_match:
        quantity = qty_match.group(1).strip()
    else:
        for word, num in word_numbers.items():
            if re.search(rf"\b{word}\b", lower):
                quantity = num
                break

    # Clean filler words to isolate the item name
    cleaned = lower
    for filler in (
        "i need",
        "need",
        "venum",
        "want",
        "please",
        "urgent",
        "we made",
        "too much",
        "free",
        "for tonight",
        "for dinner",
    ):
        cleaned = re.sub(rf"\b{re.escape(filler)}\b", " ", cleaned)
    cleaned = re.sub(r"\b\d+\b", " ", cleaned)
    for word in word_numbers:
        cleaned = re.sub(rf"\b{word}\b", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.-")
    item = cleaned.title() if cleaned else text[:40]

    result = {
        "type": post_type,
        "item": item,
        "quantity": quantity,
        "urgent": urgent,
    }
    result["readBackText"] = _build_read_back(result)
    return result


def parse_voice_transcript(transcript: str) -> dict[str, Any]:
    """
    Parse speech transcript into a structured post draft.
    Uses Strands Agents + Amazon Bedrock when VOICE_PARSER_BACKEND=strands,
    otherwise uses the fast local parser.
    """
    if not transcript or not transcript.strip():
        raise ValueError("transcript is required.")

    backend = os.environ.get("VOICE_PARSER_BACKEND", "local").lower()
    if backend == "strands":
        try:
            from strands import Agent  # type: ignore

            agent = Agent(
                system_prompt=(
                    "Extract a neighbourhood post from Tamil/Tanglish/English speech. "
                    "Return ONLY valid JSON with keys: type ('request'|'offer'), "
                    "item (string), quantity (string), urgent (boolean)."
                )
            )
            raw = str(agent(transcript))
            parsed = json.loads(raw)
            parsed["readBackText"] = _build_read_back(parsed)
            return parsed
        except Exception:
            # Safe fallback so demo never breaks if Bedrock/Strands is unavailable
            return parse_transcript_locally(transcript)

    return parse_transcript_locally(transcript)
