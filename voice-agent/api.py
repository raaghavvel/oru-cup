
import os
import tempfile
import shutil
import logging
from pathlib import Path

from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from voice_agent import process_voice


# ==========================================
# 1. LOGGING
# ==========================================

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


# ==========================================
# 2. FASTAPI APPLICATION
# ==========================================

app = FastAPI(
    title="Oru Cup Voice Agent",
    version="1.2.0"
)


# ==========================================
# 3. CORS CONFIGURATION
# ==========================================

default_origins = [
    "http://localhost:3000",
    "http://localhost:5173",
    "http://127.0.0.1:3000",
    "http://127.0.0.1:5173"
]

# Additional origins can be supplied through an environment variable.
# Example:
# CORS_ORIGINS=http://192.168.1.10:5173

extra_origins = os.getenv("CORS_ORIGINS", "")

allowed_origins = default_origins.copy()

if extra_origins:
    allowed_origins.extend(
        origin.strip()
        for origin in extra_origins.split(",")
        if origin.strip()
    )

# Remove duplicate origins.
allowed_origins = list(dict.fromkeys(allowed_origins))

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)


# ==========================================
# 4. HOME ROUTE
# ==========================================

@app.get("/")
def home():

    return {
        "message": "Oru Cup Voice Agent API is running!",
        "port": 8001
    }


# ==========================================
# 5. VOICE ANALYSIS ROUTE
# ==========================================

@app.post("/analyze-voice")
def analyze_voice(audio: UploadFile = File(...)):

    if not audio.filename:
        raise HTTPException(
            status_code=400,
            detail="No audio file provided"
        )

    temp_path = None

    try:

        suffix = Path(audio.filename).suffix or ".audio"

        with tempfile.NamedTemporaryFile(
            delete=False,
            suffix=suffix
        ) as temp_file:

            temp_path = temp_file.name

            shutil.copyfileobj(
                audio.file,
                temp_file
            )

        if os.path.getsize(temp_path) == 0:
            raise HTTPException(
                status_code=400,
                detail="Uploaded audio file is empty"
            )

        result = process_voice(temp_path)

        return result

    except HTTPException:
        raise

    except ValueError as error:

        logger.warning(
            "Invalid audio input: %s",
            error
        )

        raise HTTPException(
            status_code=422,
            detail=str(error)
        )

    except Exception:

        logger.exception("Voice processing failed")

        raise HTTPException(
            status_code=503,
            detail=(
                "Voice processing failed. "
                "Check Whisper, FFmpeg and Ollama."
            )
        )

    finally:

        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                logger.warning(
                    "Could not remove temporary audio file: %s",
                    temp_path
                )

        audio.file.close()
