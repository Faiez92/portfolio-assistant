# Portfolio Assistant API

[![CI](https://github.com/Faiez92/portfolio-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/Faiez92/portfolio-assistant/actions/workflows/ci.yml)

FastAPI backend for the portfolio assistant: answers recruiters' questions about the profile
with retrieval over `data/profil.md` and Mistral models. Python 3.12.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --require-hashes -r requirements-dev.txt
cp .env.example .env   # then edit as needed
```

If `python3 -m venv` fails with "ensurepip is not available" (Debian/Ubuntu without
`python3-venv`), either `sudo apt install python3-venv` or use [uv](https://docs.astral.sh/uv/):

```bash
uv venv --seed .venv          # --seed puts pip inside the venv
source .venv/bin/activate
pip install --require-hashes -r requirements-dev.txt
```

### Dependencies

| File | Role |
|---|---|
| `requirements.in` | Runtime dependencies with version ranges. **Edit this.** |
| `requirements-dev.in` | Dev / CI tools (pytest, ruff, pip-audit, pip-tools). **Edit this.** |
| `requirements.txt` | Generated lock: exact versions + hashes. Installed by the Docker image. |
| `requirements-dev.txt` | Generated lock for development and CI (includes the runtime lock). |

After editing a `.in` file, regenerate the locks (CI fails if they are out of date):

```bash
pip-compile --generate-hashes --allow-unsafe --strip-extras requirements.in
pip-compile --generate-hashes --allow-unsafe --strip-extras requirements-dev.in
pip-sync requirements-dev.txt          # make the venv match the lock
```

Dependabot proposes weekly updates for the pip locks, the Docker base image digest and the
GitHub Actions.
CI fails on any known vulnerability (`pip-audit`) except the advisories accepted, with
reasons and a review date, in [SECURITY.md](SECURITY.md).

## Configuration

Settings are read from environment variables, falling back to `.env` (see `app/config.py`
and `.env.example`). List values are JSON.

| Variable                         | Default                                                 | Notes |
|----------------------------------|---------------------------------------------------------|-------|
| `ENVIRONMENT`                    | `development`                                           | `production` adds HSTS and disables `/docs` |
| `CORS_ORIGINS`                   | `["https://faiez92.github.io","http://localhost:8000"]` | Explicit origins only; `*` is rejected |
| `MISTRAL_API_KEY`                | –                                                       | Secret; never logged |
| `CHAT_MODEL`                     | `mistral-small-latest`                                  | |
| `LLM_TIMEOUT_S` / `LLM_MAX_RETRIES` | `15` / `1`                                           | Retries on timeout, 429, 5xx |
| `MODERATION_MODEL`               | `mistral-moderation-latest`                             | Fails open on error |
| `MODERATION_BLOCKED_CATEGORIES`  | sexual, hate, violence, dangerous/criminal, self-harm   | Other categories are ignored |
| `RATE_LIMIT_PER_MINUTE` / `_PER_DAY` | `10` / `100`                                        | Per client IP |
| `GLOBAL_DAILY_LLM_CAP`           | `500`                                                   | Chat calls per UTC day, all clients |
| `TRUSTED_PROXIES`                | `[]`                                                    | IPs/CIDRs allowed to set `X-Forwarded-For` |
| `IP_HASH_SALT`                   | random per process                                      | Secret; set it in production |

## Run

```bash
python -m app.rag.ingest            # build the vector index (--if-needed: skip when up to date)
uvicorn app.main:app --reload --no-proxy-headers
curl http://localhost:8000/health   # {"status":"ok"}
curl -X POST localhost:8000/ask -H 'Content-Type: application/json' -d '{"question":"Quelles langues parle-t-il ?"}'
```

## Run with Docker

```bash
docker build -t portfolio-assistant .
docker run --rm --env-file .env -p 8000:8000 portfolio-assistant
```

- **Secrets are runtime-only.** `MISTRAL_API_KEY` and `IP_HASH_SALT` are passed as environment
  variables (`--env-file` or `-e`); nothing secret is copied into or set in the image, and
  `.env` is excluded from the build context. Note that `--env-file` keeps quotes literally:
  write `KEY=value`, not `KEY="value"`.
- **Index at startup.** The vector index is not in git or in the image. On start, the
  container runs `python -m app.rag.ingest --if-needed`: it builds the index when it is
  missing, or when `data/profil.md` or `EMBEDDING_MODEL` changed, then starts uvicorn.
  Without a valid key it exits with status 1 instead of serving errors.
  To keep the index across restarts, mount a volume: `-v pa-chroma:/app/chroma`.
- **Production defaults.** The image sets `ENVIRONMENT=production` (no `/docs`, HSTS on).
  A `.env` with `ENVIRONMENT=development` overrides it; use `-e ENVIRONMENT=production`.
- Runs as non-root (UID 10001), single worker, `--no-proxy-headers`, with a `HEALTHCHECK`
  on `/health`. The base image is pinned by digest and dependencies are hash-verified.

### Deployment notes

- Run **a single worker**: rate-limit counters are in process memory (they also reset on restart).
  Several workers or instances would each get their own quota; move to Redis if you scale out.
- Pass `--no-proxy-headers`, so client IPs are resolved only by the app's `TRUSTED_PROXIES`
  logic (uvicorn would otherwise rewrite the client address from `X-Forwarded-For` itself).
  Behind a reverse proxy, set `TRUSTED_PROXIES` to its address.
- Logs are JSON lines on stdout with a `request_id` (also returned as `X-Request-ID`).
  They contain a salted hash of the client IP and the question length, never the IP,
  the question text or the API key. Uvicorn's own access log is disabled.

## Test

```bash
pytest          # offline: Mistral is mocked (live tests run only if MISTRAL_API_KEY is set)
```

## Evaluation

`eval/cases.yaml` holds ~15 recruiter questions (French and English) with the sections that
must be retrieved and cited, and keywords the answer must / must not contain.

```bash
python -m eval.run                                     # all cases, CHAT_MODEL from settings
python -m eval.run --chat-model mistral-medium-latest  # compare another model
python -m eval.run --case salary-fr --case rust-fr     # a subset
```

It runs the real pipeline (moderation, retrieval, chat: about 3 API calls per case, so it is
not part of `pytest` or CI) and writes a dated report to `eval/reports/` with retrieval
recall@5, source accuracy, answer pass rate and latency. Reports contain only the cases,
answers, scores and model names; secrets are scrubbed before writing. Commit them to track
quality over time.
