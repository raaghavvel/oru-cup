
import os
import tempfile
import shutil

from pathlib import Path

from fastapi import FastAPI, UploadFile, File, HTTPException

from voice_agent import process_voice


app = FastAPI(
    title="Oru Cup Voice Agent",
    version="1.0.0"
)


@app.get("/")
def home():
    return {
        "message": "Oru Cup Voice Agent API is running!"
    }


@app.post("/analyze-voice")
def analyze_voice(audio: UploadFile = File(...)):

    if not audio.filename:
        raise HTTPException(
            status_code=400,
            detail="No audio file provided"
        )

    suffix = Path(audio.filename).suffix or ".audio"
    temp_path = None

    try:
        with tempfile.NamedTemporaryFile(
            delete=False,
            suffix=suffix
        ) as temp_file:

            temp_path = temp_file.name
            shutil.copyfileobj(audio.file, temp_file)

        result = process_voice(temp_path)

        return result

    except ValueError as error:
        raise HTTPException(
            status_code=422,
            detail=str(error)
        )

    finally:
        if temp_path and os.path.exists(temp_path):
            os.remove(temp_path)

        audio.file.close()

