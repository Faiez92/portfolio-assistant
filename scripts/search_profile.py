"""Search the profile index and print the top results.

Usage (from the repo root, after `python -m app.rag.ingest`):
    python scripts/search_profile.py
    python scripts/search_profile.py "autre requête" -k 5
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from chromadb.errors import NotFoundError  # noqa: E402

from app.rag.embeddings import MissingAPIKeyError  # noqa: E402
from app.rag.retriever import search  # noqa: E402

DEFAULT_QUERY = "encadrement d'équipe"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("query", nargs="?", default=DEFAULT_QUERY)
    parser.add_argument("-k", type=int, default=3, help="number of results (default: 3)")
    args = parser.parse_args()

    try:
        results = search(args.query, k=args.k)
    except NotFoundError:
        print("Index not found: run `python -m app.rag.ingest` first.", file=sys.stderr)
        return 1
    except MissingAPIKeyError as exc:
        print(exc, file=sys.stderr)
        return 1

    print(f"Query: {args.query!r}\n")
    for rank, r in enumerate(results, 1):
        body = r["text"].split("\n\n", 1)[-1].replace("\n", " ")
        preview = body[:160] + ("…" if len(body) > 160 else "")
        print(f"{rank}. [{r['score']:.3f}] {r['section']}\n   {preview}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
