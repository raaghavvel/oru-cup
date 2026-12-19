# Oru Cup --- Voice Agent (Role C)

This service converts a recorded voice message into a structured draft
for an Oru Cup request or offer. It supports Tamil, English, and mixed
Tamil-English speech.

**Role boundary:** The voice agent prepares a draft only. It does not
publish posts, manage users, award or deduct Cups, assign recipients, or
calculate priority. The frontend should display the read-back text and
wait for the user's confirmation before sending approved post fields to
the main Oru Cup backend.

## What it does

1.  Accepts an audio recording through the API.
2.  Uses Whisper to transcribe the speech locally.
3.  Uses Qwen through Ollama to extract `type`, `item`, `quantity`, and
    `urgent`.
4.  Returns the transcript and a draft, including a read-back message
    for confirmation.

## Project files

``` text
voice-agent/
├── api.py
├── voice_agent.py
├── requirements.txt
└── README.md
```

## Prerequisites

-   Python 3.11 (recommended for the current development setup)
-   FFmpeg
-   Ollama
-   Qwen model `qwen3.5:4b`

On macOS, install FFmpeg with:

``` bash
brew install ffmpeg
```

Install Ollama from [ollama.com](https://ollama.com/), then download
Qwen:

``` bash
ollama pull qwen3.5:4b
```

Make sure Ollama is running before starting the API.

## Setup

Run these commands from the `voice-agent` directory:

``` bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

## Run the API

``` bash
python -m uvicorn api:app --host 127.0.0.1 --port 8001
```

Open <http://127.0.0.1:8000/docs> for interactive API documentation.

The voice analysis endpoint is:

``` text
POST /analyze-voice
```

Use the Swagger page to check the exact multipart field name expected by
the current `api.py` implementation and upload an audio file.

## Example response shape

``` json
{
  "transcript": "Two eggs venum",
  "draft": {
    "type": "request",
    "item": "Eggs",
    "quantity": "2",
    "urgent": false,
    "notes": "Two eggs venum",
    "readBackText": "2 Eggs, not urgent. Shall I post this?"
  }
}
```

The actual transcript and extracted values depend on the audio.

## Frontend and backend integration

1.  The frontend uploads audio to `POST /analyze-voice`.
2.  The frontend displays the transcript and `draft.readBackText`.
3.  The user confirms or rejects the draft.
4.  Only after confirmation does the frontend send the approved post
    fields to the main Oru Cup backend.

The voice agent does not need to receive or manage the user's `userId`.
The main backend remains responsible for post creation and Cups,
priority, claiming, and completion logic.

**Schema note:** The voice-agent draft includes `readBackText` for
display. If the main backend's `POST /posts` endpoint does not accept
that field, the frontend should omit it when submitting the post.
Confirm the final request schema with the backend teammate.

## Local testing

To test the Python pipeline directly:

``` bash
python voice_agent.py
```

The local test at the bottom of `voice_agent.py` uses the filename
specified in its `process_voice(...)` call. Ensure that audio file
exists in the working directory. Do not commit personal or test audio
recordings.

## Notes

-   Model downloads and inference require disk space and suitable
    compute resources.
-   Whisper and Qwen must be available on the machine running this
    service.
-   `127.0.0.1` makes the API accessible only from the same machine.
    Another teammate or a separately hosted frontend cannot reach it
    using that address. For shared integration, deploy the service or
    configure a network-accessible host and restrict CORS to trusted
    frontend origins.
-   Do not commit `.venv/`, model files, audio recordings, or secrets.
