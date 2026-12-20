
import whisper
import ollama
import json
import time
import os
import threading

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


# ==========================================
# 1. CONFIGURATION
# ==========================================

WHISPER_MODEL_NAME = os.getenv("WHISPER_MODEL", "large")

# Leave unset for automatic language detection.
# For Tamil-only testing, set WHISPER_LANGUAGE=ta.
WHISPER_LANGUAGE = os.getenv("WHISPER_LANGUAGE") or None

OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3.5:4b")


# ==========================================
# 2. DATA STRUCTURE
# ==========================================

class ExtractedDetails(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["request", "offer"]
    item: str = Field(min_length=1)
    quantity: str | None = None
    urgent: bool = False


# ==========================================
# 3. LOAD WHISPER
# ==========================================

print(f"\nLoading Whisper {WHISPER_MODEL_NAME}...")

model_load_start = time.perf_counter()

whisper_model = whisper.load_model(WHISPER_MODEL_NAME)

model_load_time = time.perf_counter() - model_load_start

# Prevent simultaneous access to the Whisper model.
whisper_lock = threading.Lock()

print("Whisper loaded successfully!")
print(f"Model: {WHISPER_MODEL_NAME}")
print(f"Model loading time: {model_load_time:.2f} seconds")


# ==========================================
# 4. TRANSCRIBE AUDIO
# ==========================================

def transcribe_audio(audio_path):

    print("\nTranscribing audio...")
    start_time = time.perf_counter()

    transcription_options = {
        "task": "transcribe",
        "fp16": False
    }

    if WHISPER_LANGUAGE:
        transcription_options["language"] = WHISPER_LANGUAGE

    with whisper_lock:
        result = whisper_model.transcribe(
            audio_path,
            **transcription_options
        )

    transcript = result["text"].strip()

    elapsed = time.perf_counter() - start_time

    print("\nRecognised speech:", transcript)
    print(f"Whisper processing time: {elapsed:.2f} seconds")

    return transcript


# ==========================================
# 5. EXTRACT DETAILS USING QWEN
# ==========================================

def extract_post_details(transcript):

    print("\nExtracting post details using Qwen...")
    start_time = time.perf_counter()

    response = ollama.chat(
        model=OLLAMA_MODEL,
        messages=[
            {
                "role": "system",
                "content": """
You extract information for a community resource-sharing app.

Understand Tamil, English, and mixed Tamil-English speech.

Return exactly these fields:

- type: "request" or "offer", lowercase
- item: resource name in English
- quantity: string containing the exact quantity and unit,
  or null if no quantity was mentioned
- urgent: true only when urgency is explicitly expressed

Rules:

1. Do not invent information.
2. Do not assume urgency.
3. Translate the resource name into English.
4. If the user wants something, classify it as request.
5. If the user has something available to share,
   classify it as offer.
6. Carefully identify numbers expressed as Tamil words,
   English words, or numerals.
7. For example, "ரெண்டு முட்டை" means quantity "2".
8. "இரண்டு லிட்டர் பால்" means quantity "2 litres".
9. Preserve the actual quantity. Never replace a clearly
   spoken quantity with 1.
10. If the quantity cannot be understood reliably,
    return null instead of guessing.
11. Return only the requested JSON fields.
12. Do not include explanations.
"""
            },
            {
                "role": "user",
                "content": transcript
            }
        ],
        format=ExtractedDetails.model_json_schema(),
        think=False,
        options={
            "temperature": 0,
            "num_predict": 128
        },
        keep_alive="30m"
    )

    response_time = time.perf_counter() - start_time

    details = ExtractedDetails.model_validate_json(
        response["message"]["content"]
    )

    print("Ollama response received!")
    print("\nExtracted details:", details.model_dump())
    print(f"Qwen processing time: {response_time:.2f} seconds")

    return details


# ==========================================
# 6. CREATE READ-BACK MESSAGE
# ==========================================

def create_readback(details):

    prefix = "Offer: " if details.type == "offer" else ""

    if details.quantity:
        item_text = f"{details.quantity} {details.item}"
    else:
        item_text = f"Quantity not specified for {details.item}"

    urgency_text = (
        "urgent" if details.urgent else "not urgent"
    )

    return (
        f"{prefix}{item_text}, "
        f"{urgency_text}. Shall I post this?"
    )


# ==========================================
# 7. PROCESS COMPLETE VOICE INPUT
# ==========================================

def process_voice(audio_path):

    total_start = time.perf_counter()

    print("\n========== ORU CUP VOICE AGENT ==========")

    # Step 1: Transcription
    whisper_start = time.perf_counter()

    transcript = transcribe_audio(audio_path)

    whisper_time = time.perf_counter() - whisper_start

    if not transcript:
        raise ValueError("Could not recognise speech")

    # Step 2: Extract details
    qwen_start = time.perf_counter()

    details = extract_post_details(transcript)

    qwen_time = time.perf_counter() - qwen_start

    # Step 3: Prepare draft
    draft_start = time.perf_counter()

    draft = {
        **details.model_dump(),
        "notes": transcript,
        "readBackText": create_readback(details)
    }

    result = {
        "transcript": transcript,
        "draft": draft
    }

    draft_time = time.perf_counter() - draft_start
    total_time = time.perf_counter() - total_start

    # Step 4: Display output
    print("\n========== FINAL OUTPUT ==========")

    print(
        json.dumps(
            result,
            indent=4,
            ensure_ascii=False
        )
    )

    # Step 5: Performance report
    print("\n========== PERFORMANCE REPORT ==========")

    print(f"Whisper transcription : {whisper_time:.2f} seconds")
    print(f"Qwen extraction       : {qwen_time:.2f} seconds")
    print(f"Draft creation        : {draft_time:.2f} seconds")

    print("----------------------------------------")
    print(f"TOTAL PROCESSING TIME : {total_time:.2f} seconds")
    print("========================================")

    return result


# ==========================================
# 8. LOCAL TEST
# ==========================================

if __name__ == "__main__":

    test_audio = os.getenv("TEST_AUDIO", "egg.m4a")

    process_voice(test_audio)

