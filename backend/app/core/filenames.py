"""Validation for client-supplied attachment filenames.

Attachment files live at ``storage/<entry_id>/<filename>``, so a filename must
be a single path component: anything else could escape the entry directory.
"""

from fastapi import HTTPException, status


def _is_bare(name: str) -> bool:
    return bool(name) and name not in (".", "..") and not any(c in name for c in "/\\\0")


def basename(name: str | None, default: str = "unnamed") -> str:
    """Lenient: reduce a client-supplied name to its last path component.

    For multipart uploads (some browsers send full paths) and archive imports.
    """
    name = (name or "").replace("\\", "/").rsplit("/", 1)[-1].replace("\0", "").strip()
    return name if _is_bare(name) else default


def checked_filename(name: str) -> str:
    """Strict: return ``name`` stripped, or raise 400 if it isn't a bare filename.

    For explicitly chosen names (renames, files API writes), where silently
    altering the name would be surprising.
    """
    name = name.strip()
    if not _is_bare(name):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid filename {name!r}: must not be empty or contain path separators",
        )
    return name
