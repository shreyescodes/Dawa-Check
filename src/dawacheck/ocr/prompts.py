"""Versioned OCR system prompt loader (`prompts/ocr_vN.txt`)."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

_VERSION_PATTERN = re.compile(r"^[a-z0-9_]+$")
DEFAULT_PROMPTS_DIR = Path(__file__).resolve().parents[3] / "prompts"
DEFAULT_USER_INSTRUCTION = (
    "Transcribe only the medicine lines from this image according to the system instructions. "
    "Omit all patient, doctor and clinic identifiers."
)


@dataclass(frozen=True, slots=True)
class PromptSpec:
    version: str
    sha256: str
    system_prompt: str
    user_instruction: str = DEFAULT_USER_INSTRUCTION


def _load_prompt_uncached(version: str, prompts_dir: Path) -> PromptSpec:
    if not _VERSION_PATTERN.fullmatch(version):
        raise ValueError(f"Invalid prompt version identifier: {version!r}")
    path = prompts_dir / f"{version}.txt"
    if not path.is_file():
        raise FileNotFoundError(f"Prompt file not found for version {version!r}")
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        raise ValueError(f"Prompt file for version {version!r} is empty")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return PromptSpec(version=version, sha256=digest, system_prompt=text)


@lru_cache(maxsize=16)
def _cached_load(version: str, resolved_dir: Path) -> PromptSpec:
    return _load_prompt_uncached(version, resolved_dir)


def load_prompt(version: str = "ocr_v1", *, prompts_dir: Path | None = None) -> PromptSpec:
    """Load and hash a versioned prompt file from `prompts/`."""
    directory = (prompts_dir or DEFAULT_PROMPTS_DIR).resolve()
    return _cached_load(version, directory)
