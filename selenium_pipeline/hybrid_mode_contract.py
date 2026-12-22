"""Executable Hybrid Default Course Generation Mode contract.

Owner-authorized default course generation mode (22 December 2026):
combines the Blueprint v1/v2 ``series`` orchestrator (``\\MGElement``
synchronized highlight anchors, clean student PDFs, and automated
``lecture_release_gate`` verification) with the full pedagogical,
bounded-box figure-layout, LaTeX-safety, and standalone spoken-lecture
rules of ``gen_slides_prompt_v23.txt`` and ``gen_script_prompt_v10.txt``.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
from typing import Any

DEFAULT_COURSE_GENERATION_MODE = "hybrid"
EXPECTED_POLICY_ID = "MICROGEN_HYBRID_COURSE_GENERATION_DEFAULT_V1"
REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_HYBRID_POLICY_PATH = (
    REPO_ROOT / "development_specs" / "hybrid_course_generation_mode_policy_v1.json"
)

_FORBIDDEN_SOURCE_VOICE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("textbook_reference", re.compile(r"\b(?:the\s+textbook\s+(?:says|states|shows|explains|points\s+out|gives|notes)|according\s+to\s+the\s+textbook|in\s+the\s+textbook)\b", re.IGNORECASE)),
    ("book_meta_reference", re.compile(r"\b(?:the\s+book\s+(?:states|says|explains|shows)|as\s+described\s+in\s+the\s+book|according\s+to\s+the\s+book)\b", re.IGNORECASE)),
    ("source_pdf_reference", re.compile(r"\b(?:the\s+source\s+pdf|source\.pdf|the\s+attached\s+(?:document|pdf)|the\s+printed\s+figure)\b", re.IGNORECASE)),
    ("author_meta_reference", re.compile(r"\b(?:the\s+author\s+states|serway\s+(?:says|states|shows|explains))\b", re.IGNORECASE)),
    ("page_number_reference", re.compile(r"\bon\s+page\s+\d+\b", re.IGNORECASE)),
)


class HybridContractError(ValueError):
    """Fail-closed error when the hybrid generation policy or prompts are invalid."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise HybridContractError(message)


def _sha256_file(path: Path) -> str:
    _require(
        path.is_file() and not path.is_symlink() and path.stat().st_size > 0,
        f"Missing, symlinked, or empty contract file: {path}",
    )
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_hybrid_mode_policy(
    *,
    policy_path: Path | None = None,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Load and validate the hybrid default generation policy and pinned prompt sources."""
    root = (repo_root or REPO_ROOT).resolve()
    path = (policy_path or (root / "development_specs" / "hybrid_course_generation_mode_policy_v1.json")).resolve()
    _require(
        path.is_file() and not path.is_symlink() and path.stat().st_size <= 200_000,
        f"Missing, symlinked, or oversized hybrid policy file: {path}",
    )
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise HybridContractError(f"Invalid JSON in hybrid policy {path}: {exc}") from exc

    _require(isinstance(raw, dict), "Hybrid policy must be a JSON object")
    _require(raw.get("schema_version") == 1, "Hybrid policy schema_version must be 1")
    _require(
        raw.get("policy_id") == EXPECTED_POLICY_ID,
        f"Unexpected hybrid policy_id: {raw.get('policy_id')!r}",
    )
    _require(
        raw.get("default_generation_mode") == DEFAULT_COURSE_GENERATION_MODE,
        f"Hybrid policy default_generation_mode must be {DEFAULT_COURSE_GENERATION_MODE!r}",
    )
    prompts = raw.get("prompt_contracts")
    _require(isinstance(prompts, dict), "Hybrid policy missing prompt_contracts")
    slides_rel = prompts.get("slides_prompt")
    narration_rel = prompts.get("narration_prompt")
    _require(
        isinstance(slides_rel, str) and slides_rel.strip()
        and isinstance(narration_rel, str) and narration_rel.strip(),
        "Hybrid policy must declare non-empty slides_prompt and narration_prompt paths",
    )
    slides_path = (root / slides_rel).resolve()
    narration_path = (root / narration_rel).resolve()
    _require(slides_path.is_relative_to(root), "slides_prompt escapes repo root")
    _require(narration_path.is_relative_to(root), "narration_prompt escapes repo root")

    slides_sha = _sha256_file(slides_path)
    narration_sha = _sha256_file(narration_path)

    return {
        **raw,
        "resolved_prompts": {
            "slides_prompt_path": slides_rel,
            "slides_prompt_sha256": slides_sha,
            "narration_prompt_path": narration_rel,
            "narration_prompt_sha256": narration_sha,
        },
    }


def render_hybrid_prompt_contract_guidance(
    *,
    policy_path: Path | None = None,
    repo_root: Path | None = None,
) -> str:
    """Render the mandatory Hybrid Default Mode guidance block for authoring briefs."""
    policy = load_hybrid_mode_policy(policy_path=policy_path, repo_root=repo_root)
    resolved = policy["resolved_prompts"]
    return "\n".join([
        f"DEFAULT COURSE GENERATION MODE: {policy['default_generation_mode']} "
        f"(policy {policy['policy_id']}).",
        "All subsequent course content MUST follow the Hybrid Default Contract, "
        "combining Blueprint v1/v2 series synchronized \\MGElement highlighting "
        "with the full pedagogical, figure-layout, LaTeX-safety, and standalone "
        "lecture-voice standards of the built-in prompt contracts:",
        f"- Slide pedagogical & figure contract: {resolved['slides_prompt_path']} "
        f"(sha256={resolved['slides_prompt_sha256'][:16]}...)",
        f"- Narration & TTS-safe lecture contract: {resolved['narration_prompt_path']} "
        f"(sha256={resolved['narration_prompt_sha256'][:16]}...)",
        "Mandatory hybrid slide rules:",
        "- Teach at most 1-2 closely connected main concepts per content frame; "
        "split long derivations, worked substitutions, and physical checks across "
        "consecutive frames rather than compressing essential steps.",
        "- Include every source-captioned figure with explicit bounded-box "
        "\\includegraphics[width=...,height=...,keepaspectratio]{...} sizing "
        "(never \\IfFileExists); preserve all panel letters (a), (b), ... and use "
        "two-column layouts for portrait/tall figures or text+figure slides.",
        "- Work through every source example completely (given, sought, physical "
        "model/equations, intermediate algebra, numerical substitution with units, "
        "limiting/What-If check), plus all Pitfall Preventions, Quick Quizzes, "
        "concise Summary, and review questions.",
        "- Emit ASCII-only LaTeX with unique \\MGElement{stable.element.id}{...} "
        "anchors and zero citation/provenance markers or source-referential phrasing.",
        "Mandatory hybrid narration rules:",
        "- Use a fully self-contained standalone physics lecture voice; NEVER refer "
        "to 'the textbook', 'the source PDF', 'the attached document', 'Serway says', "
        "or page numbers.",
        "- Narrate complete cause-and-effect reasoning (assumptions, law, steps, "
        "units, signs, physical meaning, limits) rather than reading bullets.",
        "- Verbalize all equations in natural plain English with zero LaTeX/symbolic "
        "shorthand and zero blocking TTS pronunciation risks.",
    ])


def audit_standalone_lecture_voice(text: str) -> list[dict[str, str]]:
    """Return blocking standalone-lecture-voice violations in narration text."""
    if not isinstance(text, str):
        raise HybridContractError("Narration text must be a string")
    findings: list[dict[str, str]] = []
    for kind, pattern in _FORBIDDEN_SOURCE_VOICE_PATTERNS:
        for match in pattern.finditer(text):
            findings.append({
                "kind": kind,
                "matched": match.group(0),
            })
    return findings
