# Portfolio Assistant API

Minimal FastAPI backend for the portfolio assistant. Python 3.11+.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # then edit as needed
```

If `python3 -m venv` fails with "ensurepip is not available" (Debian/Ubuntu without
`python3-venv`), either `sudo apt install python3-venv` or use [uv](https://docs.astral.sh/uv/):

```bash
uv venv --seed .venv          # --seed puts pip inside the venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Configuration

Settings are read from environment variables, falling back to `.env` (see `app/config.py`).

| Variable       | Default                                                  | Notes                       |
|----------------|----------------------------------------------------------|-----------------------------|
| `APP_NAME`     | `Portfolio Assistant API`                                |                             |
| `ENVIRONMENT`  | `development`                                            |                             |
| `CORS_ORIGINS` | `["https://faiez92.github.io","http://localhost:8000"]`  | JSON list of allowed origins |

## Run

```bash
uvicorn app.main:app --reload
curl http://localhost:8000/health   # {"status":"ok"}
```

## Test

```bash
pytest
```
