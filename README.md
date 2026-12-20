# Oru Cup 🥚

**Borrow from your block, pay it forward.**

Oru Cup is a hyperlocal community resource-sharing app for apartment residents. Neighbours can quickly ask for small everyday essentials (like two eggs or milk) or share extra homemade/festive food before it goes to waste—even by speaking in Tamil.

## What It Does

- **Requests & Food Offers:** Post what you need or extra food you have (with cooked-at time, automatic expiry, and a donor-risk safety note).
- **One-Claim Lock:** The first neighbour to tap **Accept** locks the post atomically (`DynamoDB` conditional write); any second attempt is blocked with `409 already claimed`.
- **Cups & Priority System:**
  - New residents start with **3 cups**.
  - Normal requests cost **1 cup** (residents at 0 cups can still post without priority).
  - Urgent requests (baby food, elderly care, medicine) and food offers are always **free**.
  - Confirming handover (**Received**) awards **+1 cup** to the helper and logs it in `CupLog`.
  - Open posts are sorted by **Urgent first → Higher cups → Earliest posted**, displaying a clear `priorityReason` badge.
- **Voice Mode (Paati Mode):** Residents can record speech in Tamil, English, or Tanglish; the voice agent transcribes and extracts `type`, `item`, `quantity`, and `urgent`, reads the draft back, and posts **only after explicit confirmation**.

## Architecture

| Layer | Technology |
|---|---|
| Frontend | Single-page HTML/JS web app (mobile-first, Amplify-ready) |
| Backend API | Python 3.12 + AWS Lambda + HTTP API Gateway (`template.yaml`) |
| Database | Amazon DynamoDB (`Users`, `Posts`, `CupLog` tables with GSIs) |
| Offer Expiry | Amazon EventBridge scheduled Lambda (`rate(15 minutes)`) |
| Notifications | Amazon SNS alerts on new posts |
| Voice Agent | Whisper + Qwen (`feature/voice-agent`) with backend `/voice/parse` fallback |

## Run Locally

Start the backend (`http://127.0.0.1:8000`) and frontend (`http://127.0.0.1:5173`) in two terminals:

```powershell
# Terminal 1: Backend API (with seeded demo residents & sample posts)
python src/local_server.py

# Terminal 2: Frontend web app
python -m http.server 5173 -d frontend
```

Open **`http://127.0.0.1:5173`** in your browser and sign in with a phone number (e.g. `+919800000001` or any new number).

To also run the AI voice service (from the `feature/voice-agent` branch, port `8001`):

```powershell
cd voice-agent
python -m uvicorn api:app --host 127.0.0.1 --port 8001
```

## Run Tests

```powershell
python -m unittest discover -s tests -v
```

## Deploy Backend to AWS

```powershell
sam build
sam deploy --guided
```

See [docs/API_CONTRACT.md](docs/API_CONTRACT.md) for full request/response schemas.
