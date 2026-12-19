
import whisper
import ollama
import json
import time

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


# ==========================================
# 1. DATA STRUCTURE
# ==========================================

class ExtractedDetails(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["request", "offer"]
    item: str = Field(min_length=1)
    quantity: str | None = None
    urgent: bool = False


# ==========================================
# 2. LOAD WHISPER
# ==========================================

print("\nLoading Whisper Large...")

model_load_start = time.perf_counter()

whisper_model = whisper.load_model("large")

model_load_time = time.perf_counter() - model_load_start

print("Whisper loaded successfully!")
print(f"Model loading time: {model_load_time:.2f} seconds")


# ==========================================
# 3. TRANSCRIBE AUDIO
# ==========================================

def transcribe_audio(audio_path):

    print("\nTranscribing audio...")

    start_time = time.perf_counter()

    result = whisper_model.transcribe(
        audio_path,
        task="transcribe",
        fp16=False
    )

    transcript = result["text"].strip()

    elapsed = time.perf_counter() - start_time

    print("\nRecognised speech:", transcript)
    print(f"Whisper processing time: {elapsed:.2f} seconds")

    return transcript


# ==========================================
# 4. EXTRACT DETAILS USING QWEN
# ==========================================

def extract_post_details(transcript):

    print("\nExtracting post details using Qwen...")

    start_time = time.perf_counter()

    print("Sending request to Ollama...")
    print("Thinking mode: Disabled")

    response = ollama.chat(
        model="qwen3.5:4b",

        messages=[
            {
                "role": "system",
                "content": """
You extract information for a community resource-sharing app.

Understand Tamil, English, and mixed Tamil-English speech.

Identify these fields:

- type: "request" or "offer", lowercase
- item: resource name in English
- quantity: string containing quantity and unit,
  or null if no quantity was mentioned
- urgent: true only when urgency is explicitly expressed

Rules:
1. Do not invent information.
2. Do not assume urgency.
3. Translate the resource name into English.
4. If the user wants something, classify it as request.
5. If the user has something available to share,
   classify it as offer.
6. Return only the requested JSON fields.
7. Do not include explanations.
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

    print("Ollama response received!")

    response_time = time.perf_counter() - start_time

    # Validate the returned JSON
    details = ExtractedDetails.model_validate_json(
        response["message"]["content"]
    )

    # Default quantity when not mentioned
    if not details.quantity:
        details.quantity = "1"

    print("\nExtracted details:", details.model_dump())

    print(
        f"Qwen processing time: {response_time:.2f} seconds"
    )

    return details


# ==========================================
# 5. CREATE READ-BACK MESSAGE
# ==========================================

def create_readback(details):

    urgency_text = (
        "urgent" if details.urgent else "not urgent"
    )

    return (
        f"{details.quantity} {details.item}, "
        f"{urgency_text}. Shall I post this?"
    )


# ==========================================
# 6. PROCESS COMPLETE VOICE INPUT
# ==========================================

def process_voice(audio_path):

    total_start = time.perf_counter()

    print("\n========== ORU CUP VOICE AGENT ==========")

    # Step 1: Speech transcription
    whisper_start = time.perf_counter()

    transcript = transcribe_audio(audio_path)

    whisper_time = time.perf_counter() - whisper_start

    if not transcript:
        raise ValueError("Could not recognise speech")

    # Step 2: Extract post details
    qwen_start = time.perf_counter()

    details = extract_post_details(transcript)

    qwen_time = time.perf_counter() - qwen_start

    # Step 3: Prepare the draft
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

    # ======================================
    # 7. DISPLAY FINAL OUTPUT
    # ======================================

    print("\n========== FINAL OUTPUT ==========")

    print(
        json.dumps(
            result,
            indent=4,
            ensure_ascii=False
        )
    )

    # ======================================
    # 8. PERFORMANCE REPORT
    # ======================================

    print("\n========== PERFORMANCE REPORT ==========")

    print(f"Whisper transcription : {whisper_time:.2f} seconds")
    print(f"Qwen extraction       : {qwen_time:.2f} seconds")
    print(f"Draft creation        : {draft_time:.2f} seconds")

    print("----------------------------------------")

    print(f"TOTAL PROCESSING TIME : {total_time:.2f} seconds")

    print("========================================")

    return result


# ==========================================
# 9. LOCAL TEST
# ==========================================

if __name__ == "__main__":

    process_voice("egg.m4a")

