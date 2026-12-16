"""Safe local-file resolution for browser uploads."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

DEFAULT_UPLOAD_TOO_LARGE = "File is too large for upload."


@dataclass(frozen=True)
class UploadDecision:
    allowed: bool
    path: Path | None = None
    size: int = 0
    reason: str = ""


def _resolve_root(root: str | Path) -> Path | None:
    try:
        return Path(root).expanduser().resolve(strict=False)
    except (OSError, RuntimeError):
        return None


def resolve_upload_path(
    file_path: str | Path,
    roots: Sequence[str | Path],
    max_bytes: int,
) -> UploadDecision:
    raw = str(file_path or "").strip().strip('"')
    if not raw:
        return UploadDecision(False, reason="No file path was provided.")

    allowed_roots = [root for root in (_resolve_root(item) for item in roots) if root]
    if not allowed_roots:
        return UploadDecision(
            False,
            reason=(
                "File uploads are disabled. Set CARVY_UPLOAD_ROOTS to one or "
                "more allowed folders on the backend."
            ),
        )

    try:
        path = Path(raw).expanduser().resolve(strict=True)
    except (OSError, RuntimeError):
        return UploadDecision(False, reason="File not found.")

    if not path.is_file():
        return UploadDecision(False, reason="The selected path is not a file.")

    if not any(_is_within(path, root) for root in allowed_roots):
        return UploadDecision(
            False,
            reason="The file is outside the allowed upload folders.",
        )

    try:
        size = path.stat().st_size
    except OSError:
        return UploadDecision(False, reason="Could not read the file.")

    if size > max_bytes:
        return UploadDecision(
            False,
            reason=f"{DEFAULT_UPLOAD_TOO_LARGE} Limit is {max_bytes} bytes.",
        )

    return UploadDecision(True, path=path, size=size)


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False
