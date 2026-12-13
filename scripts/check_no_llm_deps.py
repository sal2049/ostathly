#!/usr/bin/env python3
"""Hard line (PRD 4.1.3): no server-side LLM. Fails if an LLM SDK is a dependency or imported in src/."""

from __future__ import annotations

import re
import sys
from pathlib import Path

DENY = {
    "anthropic", "openai", "google-generativeai", "google-genai", "google-cloud-aiplatform", "vertexai",
    "cohere", "mistralai", "langchain", "langchain-core", "langchain-openai", "langchain-anthropic",
    "llama-index", "llama-index-core", "litellm", "ollama", "transformers", "sentence-transformers",
    "together", "groq", "replicate", "voyageai", "huggingface-hub", "instructor", "dspy", "dspy-ai",
}
IMPORT_DENY = re.compile(
    r"^\s*(?:from|import)\s+(anthropic|openai|google\.generativeai|google\.genai|vertexai|cohere|mistralai|"
    r"langchain\w*|llama_index|litellm|ollama|transformers|sentence_transformers|together|groq|replicate|voyageai)\b",
    re.M,
)


def _norm(name: str) -> str:
    return re.split(r"[\s<>=!~\[;]", name.strip(), maxsplit=1)[0].lower().replace("_", "-")


def check_pyproject(text: str) -> list[str]:
    try:
        import tomllib
    except ModuleNotFoundError:  # pragma: no cover
        import tomli as tomllib
    data = tomllib.loads(text)
    project = data.get("project", {})
    deps = list(project.get("dependencies", []))
    for extra in project.get("optional-dependencies", {}).values():
        deps.extend(extra)
    return sorted({_norm(d) for d in deps if _norm(d) in DENY or _norm(d).startswith(("langchain", "llama-index"))})


def check_sources(root: Path) -> list[str]:
    bad = []
    for path in root.rglob("*.py"):
        if IMPORT_DENY.search(path.read_text(encoding="utf-8", errors="ignore")):
            bad.append(str(path))
    return bad


def main() -> int:
    repo = Path(__file__).resolve().parent.parent
    deps = check_pyproject((repo / "pyproject.toml").read_text(encoding="utf-8"))
    imports = check_sources(repo / "src")
    if deps or imports:
        print("LLM SDKs are not allowed (PRD hard line 4.1.3: no server-side LLM).")
        for d in deps:
            print(f"  dependency: {d}")
        for f in imports:
            print(f"  import in: {f}")
        return 1
    print("OK: no LLM SDK dependencies or imports.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
