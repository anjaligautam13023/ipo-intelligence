"""The documentation set is part of the contract, so its links are checked like code.

A README that promises `docs/limitations.md` and does not ship it is the same class of
failure as a refusal the code does not actually enforce.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"

REQUIRED_ROOT_DOCS = (
    "README.md",
    "SETUP.md",
)

REQUIRED_DOCS = (
    "api.md",
    "architecture.md",
    "data_sources.md",
    "methodology.md",
    "limitations.md",
)

MARKDOWN_LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")


def markdown_files() -> list[Path]:
    """Every shipped markdown file: the root ones and the docs/ set."""
    return [*sorted(REPO_ROOT.glob("*.md")), *sorted(DOCS_DIR.glob("*.md"))]


@pytest.mark.parametrize("name", REQUIRED_DOCS)
def test_required_doc_exists(name: str) -> None:
    path = DOCS_DIR / name
    assert path.is_file(), f"docs/{name} is referenced by the project but missing"
    assert path.read_text(encoding="utf-8").strip(), f"docs/{name} is empty"


@pytest.mark.parametrize("name", REQUIRED_ROOT_DOCS)
def test_required_root_doc_exists(name: str) -> None:
    path = REPO_ROOT / name
    assert path.is_file(), f"{name} is referenced by the project but missing"
    assert path.read_text(encoding="utf-8").strip(), f"{name} is empty"


@pytest.mark.parametrize("source", markdown_files(), ids=lambda p: p.name)
def test_relative_links_resolve(source: Path) -> None:
    """Every relative link in a shipped markdown file points at something that exists."""
    text = source.read_text(encoding="utf-8")
    broken: list[str] = []
    for target in MARKDOWN_LINK.findall(text):
        if target.startswith(("http://", "https://", "mailto:", "#")):
            continue
        path_part = target.split("#", 1)[0]
        if not path_part:
            continue
        if not (source.parent / path_part).resolve().exists():
            broken.append(target)
    assert not broken, f"{source.name} links to missing paths: {broken}"


@pytest.mark.parametrize("source", markdown_files(), ids=lambda p: p.name)
def test_anchor_links_resolve(source: Path) -> None:
    """In-page anchors match a heading in the same file, so no table of contents rots."""
    text = source.read_text(encoding="utf-8")
    slugs = set()
    for line in text.splitlines():
        if not line.startswith("#"):
            continue
        heading = line.lstrip("#").strip()
        slug = re.sub(r"[^a-z0-9\s-]", "", heading.lower())
        slugs.add(re.sub(r"\s+", "-", slug).strip("-"))

    broken = [
        target
        for target in MARKDOWN_LINK.findall(text)
        if target.startswith("#") and target[1:] not in slugs
    ]
    assert not broken, f"{source.name} has anchors with no matching heading: {broken}"
