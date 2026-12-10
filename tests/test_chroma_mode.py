"""Guard: Chroma must only ever run embedded (PersistentClient), never as an HTTP client/server.

The chromadb advisories ignored in CI (see SECURITY.md) affect Chroma's HTTP server and its
authorization layer. They do not apply while the app only uses the in-process
PersistentClient. These tests fail if that assumption stops holding.
"""

import ast
from pathlib import Path

import chromadb
import pytest

from app.rag.ingest import get_chroma_client

ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIRS = ("app", "scripts", "eval")
ALLOWED_CLIENT = "PersistentClient"
# Every client constructor chromadb exposes, minus the embedded persistent one.
FORBIDDEN_CLIENTS = {n for n in dir(chromadb) if n.endswith("Client")} - {ALLOWED_CLIENT}
FORBIDDEN_MODULES = (
    "chromadb.server",
    "chromadb.app",
    "chromadb.cli",
    "chromadb.api.fastapi",
    "chromadb.api.async_fastapi",
)
FORBIDDEN_SETTINGS = ("chroma_server_", "chroma_api_impl", "chroma_client_auth")


def chroma_violations(source: str) -> list[str]:
    tree = ast.parse(source)
    chroma_aliases = {"chromadb"}
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith(FORBIDDEN_MODULES):
                    found.append(f"import {alias.name}")
                if alias.name == "chromadb":
                    chroma_aliases.add(alias.asname or "chromadb")
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module.startswith(FORBIDDEN_MODULES):
                found.append(f"from {node.module} import ...")
            if node.module == "chromadb":
                found += [
                    f"from chromadb import {a.name}"
                    for a in node.names
                    if a.name in FORBIDDEN_CLIENTS
                ]
        elif isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_CLIENTS:
            if isinstance(node.value, ast.Name) and node.value.id in chroma_aliases:
                found.append(f"{node.value.id}.{node.attr}")
        elif isinstance(node, ast.keyword) and node.arg and node.arg.startswith(FORBIDDEN_SETTINGS):
            found.append(f"setting {node.arg}=")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if any(s in node.value for s in FORBIDDEN_SETTINGS):
                found.append(f"string mentioning {node.value!r}")
    return found


def python_files() -> list[Path]:
    return sorted(p for d in SOURCE_DIRS for p in (ROOT / d).rglob("*.py"))


def test_forbidden_client_list_is_populated() -> None:
    assert {"HttpClient", "AsyncHttpClient", "CloudClient"} <= FORBIDDEN_CLIENTS
    assert ALLOWED_CLIENT not in FORBIDDEN_CLIENTS


@pytest.mark.parametrize(
    "snippet",
    [
        "import chromadb\nchromadb.HttpClient(host='x')",
        "import chromadb as c\nc.AsyncHttpClient()",
        "from chromadb import HttpClient",
        "from chromadb import Client",
        "import chromadb.server.fastapi",
        "from chromadb.app import app",
        "from chromadb.config import Settings\nSettings(chroma_server_host='x')",
        "s = {'chroma_api_impl': 'chromadb.api.fastapi.FastAPI'}",
    ],
)
def test_scanner_detects_violations(snippet: str) -> None:
    assert chroma_violations(snippet)


def test_scanner_allows_persistent_client() -> None:
    assert chroma_violations("import chromadb\nchromadb.PersistentClient(path='x')") == []


def test_codebase_uses_only_embedded_persistent_client() -> None:
    files = python_files()
    assert any(p.name == "ingest.py" for p in files)  # the scan is not vacuous
    violations = {
        str(p.relative_to(ROOT)): v
        for p in files
        if (v := chroma_violations(p.read_text(encoding="utf-8")))
    }
    assert violations == {}


def test_container_never_starts_a_chroma_server() -> None:
    for name in ("Dockerfile", "docker/entrypoint.sh"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "chroma run" not in text and "chromadb.app" not in text, name


def test_runtime_client_is_embedded_and_persistent(tmp_path: Path) -> None:
    settings = get_chroma_client(tmp_path).get_settings()
    assert settings.is_persistent is True
    assert settings.chroma_server_host is None
    impl = settings.chroma_api_impl.lower()
    assert "fastapi" not in impl and "http" not in impl
