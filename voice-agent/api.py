
import os
import tempfile
import shutil
import logging
from pathlib import Path

from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from voice_agent import process_voice


# Logging configuration
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


# FastAPI application
app = FastAPI(
    title="Oru Cup Voice Agent",
    version="1.1.0"
)


# CORS configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://localhost:5173",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:5173"
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
def home():
    return {
        "message": "Oru Cup Voice Agent API is running!",
        "port": 8001
    }


@app.post("/analyze-voice")
def analyze_voice(audio: UploadFile = File(...)):

    # Check filename
    if not audio.filename:
        raise HTTPException(
            status_code=400,
            detail="No audio file provided"
        )

    temp_path = None

    try:
        # Create temporary audio file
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

        # Check whether uploaded file is empty
        if os.path.getsize(temp_path) == 0:
            raise HTTPException(
                status_code=400,
                detail="Uploaded audio file is empty"
            )

        # Process audio
        result = process_voice(temp_path)

        return result

    except HTTPException:
        raise

    except ValueError as error:
        logger.warning("Invalid audio input: %s", error)

        raise HTTPException(
            status_code=422,
            detail=str(error)
        )

    except Exception as error:
        logger.exception("Voice processing failed")

        raise HTTPException(
            status_code=503,
            detail="Voice processing failed. Check that Whisper, FFmpeg and Ollama are running and configured correctly."
        )

    finally:
        # Delete temporary file
        if temp_path and os.path.exists(temp_path):
            os.remove(temp_path)

        # Close uploaded file
        audio.file.close()
