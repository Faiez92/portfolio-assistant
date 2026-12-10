# Security

## Reporting a vulnerability

Please report vulnerabilities privately through GitHub's
[private vulnerability reporting](https://github.com/Faiez92/portfolio-assistant/security/advisories/new)
rather than in a public issue.

## Dependency audit

CI runs `pip-audit --strict` against the locked dependencies (`requirements-dev.txt`, which
includes the runtime lock) on every push and pull request. Any known vulnerability fails the
build, except the advisories explicitly accepted below. Each acceptance has a written reason,
a decision date and a review date; an acceptance that is past its review date must be
re-assessed, not silently renewed.

### Accepted advisories

**Package:** `chromadb` 1.5.9 (latest release at decision time; no fixed version published).
**Decision date:** 2026-12-10. **Review by:** 2027-01-10.

| ID (ignored in CI) | Aliases | Affected component |
|---|---|---|
| PYSEC-2026-311 | CVE-2026-45829, GHSA-f4j7-r4q5-qw2c | Chroma HTTP server: pre-authentication code injection via a malicious model repository with `trust_remote_code` on `POST /api/v2/tenants/{tenant}/databases/{db}/collections` |
| PYSEC-2026-3814 | CVE-2026-45833, GHSA-36p7-vc44-83pf | Chroma HTTP server: the same code injection on the collection-update endpoint, for authenticated users with `UPDATE_COLLECTION` |
| PYSEC-2026-3815 | CVE-2026-45831, GHSA-xph7-9rjv-w5fr | Chroma server authorization: `SimpleRBACAuthorizationProvider` does not scope permissions to tenant / database / collection |
| PYSEC-2026-3813 | CVE-2026-45830, GHSA-2wm9-hf6c-p5cr | Chroma server authorization: authenticated users can read or write collections of any tenant |

**Why they do not apply to this architecture**

- The app uses Chroma only as an **embedded library**: `chromadb.PersistentClient` in
  `app/rag/ingest.py`, running in-process (Rust bindings) on a local directory. No Chroma HTTP
  server is started, no Chroma port is exposed, and no `HttpClient` / `AsyncHttpClient` /
  `CloudClient` is used. The vulnerable endpoints and authorization providers are never loaded.
- The only network surface is the app's own FastAPI API (`/health`, `/ask`). It never passes
  user input to Chroma collection creation or update, never configures embedding functions or
  model repositories, and never enables `trust_remote_code`; the index is built offline from
  `data/profil.md` with precomputed Mistral embeddings.
- The deployment is single-tenant (one collection, one service), so the cross-tenant
  authorization flaws have nothing to cross.

**Guard:** `tests/test_chroma_mode.py` fails the build if the code ever uses a Chroma client
other than `PersistentClient`, imports Chroma's server modules, sets HTTP-mode settings
(`chroma_server_*`, `chroma_api_impl`, `chroma_client_auth*`), or if the container starts a
Chroma server. It also checks at runtime that the client is embedded and persistent.

**Re-assess before the review date if any of these happen:**

- chromadb publishes a fixed version: upgrade and remove the ignores from
  `.github/workflows/ci.yml`.
- The architecture changes to run Chroma as a server or to connect to one (the guard test
  will fail first).
- A new chromadb advisory appears (CI fails, since only the IDs above are ignored).
