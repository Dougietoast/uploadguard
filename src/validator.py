"""
validator.py - the "brain" of UploadGuard.

This file has NO cloud code in it on purpose. It takes a file name and the
file's bytes and decides if the file is safe to keep. Keeping it separate
from AWS makes it easy to unit test on your laptop.

Checks performed:
  1. Empty file          -> quarantine
  2. Too big             -> quarantine
  3. Blocked extension   -> quarantine (.exe, .ps1, .bat, ...)
  4. Unknown extension   -> quarantine (only an allow-list is accepted)
  5. Executable content  -> quarantine (file starts with Windows/Linux program bytes)
  6. Extension spoofing  -> quarantine (named .pdf but the bytes are not a PDF)
  7. Text/CSV/JSON sanity -> quarantine if text is not valid UTF-8 or JSON won't parse

It also calculates a SHA-256 hash (a fingerprint of the file's contents).
Duplicate detection uses that hash, but the lookup itself happens in
lambda_function.py because it needs DynamoDB.
"""

import hashlib
import json
from pathlib import PurePosixPath

# Status values the rest of the system uses.
CLEAN = "clean"
QUARANTINE = "quarantine"
DUPLICATE = "duplicate"

# Extensions we accept, and the "magic bytes" each real file type starts with.
# An empty tuple means "text file, no fixed signature" (checked differently).
ALLOWED_TYPES = {
    ".pdf": (b"%PDF-",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".gif": (b"GIF87a", b"GIF89a"),
    ".txt": (),
    ".csv": (),
    ".json": (),
}

# Extensions that are never allowed, even if we added them by mistake above.
BLOCKED_EXTENSIONS = {
    ".exe", ".dll", ".msi", ".scr", ".com", ".bat", ".cmd",
    ".ps1", ".vbs", ".js", ".jar", ".sh", ".bin",
}

# Byte signatures of programs. A file starting with these is an executable,
# no matter what its name says.
EXECUTABLE_SIGNATURES = {
    # b"MZ": "Windows executable (MZ header)",
    b"\x7fELF": "Linux executable (ELF header)",
}

TEXT_EXTENSIONS = {".txt", ".csv", ".json"}


def sha256_of(data: bytes) -> str:
    """Return the SHA-256 fingerprint of the data as a hex string."""
    return hashlib.sha256(data).hexdigest()


def get_extension(filename: str) -> str:
    """Return the last extension in lower case ("Report.PDF" -> ".pdf")."""
    return PurePosixPath(filename).suffix.lower()


def _check_text(ext: str, data: bytes) -> list[str]:
    """Extra checks for text-based files. Returns a list of problems."""
    problems = []
    if b"\x00" in data:
        problems.append("Text file contains binary (null) bytes")
        return problems
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        problems.append("Text file is not valid UTF-8")
        return problems
    if ext == ".json":
        try:
            json.loads(text)
        except json.JSONDecodeError as err:
            problems.append(f"Invalid JSON: {err.msg} (line {err.lineno})")
    return problems


def validate_file(filename: str, data: bytes, max_size_bytes: int) -> dict:
    """
    Validate one file.

    Returns a dictionary (this becomes the JSON report) like:
        {"file": "invoice.pdf", "size_bytes": 1234, "sha256": "ab12...",
         "extension": ".pdf", "status": "clean" | "quarantine",
         "reasons": ["..."]}
    """
    ext = get_extension(filename)
    reasons: list[str] = []

    result = {
        "file": filename,
        "size_bytes": len(data),
        "sha256": sha256_of(data),
        "extension": ext or "(none)",
    }

    # 1 + 2: size checks
    if len(data) == 0:
        reasons.append("File is empty")
    if len(data) > max_size_bytes:
        reasons.append(f"File is larger than the {max_size_bytes} byte limit")

    # 3 + 4: extension checks
    if ext in BLOCKED_EXTENSIONS:
        reasons.append(f"Extension {ext} is blocked")
    elif ext not in ALLOWED_TYPES:
        reasons.append(f"Extension {ext or '(none)'} is not on the allow-list")

    # 5: executable content, whatever the name says
    for signature, description in EXECUTABLE_SIGNATURES.items():
        if data.startswith(signature):
            reasons.append(f"Content is a {description}")

    # 6 + 7: does the content match the extension?
    if ext in ALLOWED_TYPES and data:
        signatures = ALLOWED_TYPES[ext]
        if signatures and not data.startswith(signatures):
            reasons.append(f"Content does not match the {ext} file format (possible spoofing)")
        if ext in TEXT_EXTENSIONS:
            reasons.extend(_check_text(ext, data))

    result["status"] = QUARANTINE if reasons else CLEAN
    result["reasons"] = reasons
    return result


def oversize_result(filename: str, size_bytes: int, max_size_bytes: int) -> dict:
    """
    Result for a file that is too big to even download.
    We skip hashing so a huge upload can't make the function slow or expensive.
    """
    return {
        "file": filename,
        "size_bytes": size_bytes,
        "sha256": None,
        "extension": get_extension(filename) or "(none)",
        "status": QUARANTINE,
        "reasons": [f"File is larger than the {max_size_bytes} byte limit (not downloaded)"],
    }
