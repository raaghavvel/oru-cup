# Oru Cup 🥚 — Backend (Role A)

**Borrow from your block, pay it forward.**

Python 3.12 + AWS SAM backend for Oru Cup, plus a zero-dependency local Python dev server so the team can run and test every endpoint immediately without waiting for AWS setup.

## Project Structure

```text
oru-cup/
├── template.yaml               # AWS SAM template (DynamoDB tables, API Gateway, Lambdas, EventBridge)
├── samconfig.toml              # Default SAM deployment config (ap-south-1)
├── docs/
│   └── API_CONTRACT.md         # Locked API shapes for Frontend (Role B) & Voice (Role C)
├── src/
│   ├── shared/
│   │   ├── models.py           # Validation, cup rules, priority sorting
│   │   ├── store.py            # Storage interface + DynamoDB (boto3) & In-Memory adapters
│   │   └── http_utils.py       # API Gateway Lambda response & CORS helpers
│   ├── handlers/
│   │   ├── api.py              # API Gateway Lambda router & individual handlers
│   │   └── expire_offers.py    # EventBridge scheduled job to expire old food offers
│   └── local_server.py         # Local HTTP dev server (runs on http://localhost:8000)
└── tests/
    └── test_backend.py         # Unit & concurrency tests (claim lock, cup math, priority)
```

## Run Locally Right Now (No AWS Needed)

Start the local dev server (pre-seeded with demo residents & sample posts, or empty with `--no-seed`):

```powershell
python src/local_server.py
```

Server starts at `http://localhost:8000`.

Run the test suite:

```powershell
python -m unittest discover -s tests -v
```

## Deploy to AWS (When AWS CLI & SAM CLI Are Ready)

1. Install AWS CLI v2 and AWS SAM CLI.
2. Configure credentials in `ap-south-1` (Mumbai):
   ```powershell
   aws configure
   ```
3. Build and deploy:
   ```powershell
   sam build
   sam deploy --guided
   ```
