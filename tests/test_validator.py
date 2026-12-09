"""
Unit tests for validator.py - no AWS involved, these run in milliseconds.
Each test is one scenario the system must handle correctly.
"""

import hashlib

import pytest

import validator

MAX = 1024  # tiny 1 KB limit so we can test "too big" cheaply

PDF = b"%PDF-1.7\n%fake but correctly-headed pdf\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 16
EXE = b"MZ\x90\x00\x03\x00\x00\x00 this pretends to be a document"


# ---------- files that SHOULD pass ----------

@pytest.mark.parametrize(
    "name, data",
    [
        ("report.pdf", PDF),
        ("photo.png", PNG),
        ("photo.JPG", JPG),  # upper-case extension still OK
        ("notes.txt", b"hello world\n"),
        ("people.csv", b"name,email\nAda,ada@example.com\n"),
        ("data.json", b'{"ok": true, "items": [1, 2, 3]}'),
    ],
    ids=["pdf", "png", "jpg-uppercase", "txt", "csv", "json"],
)
def test_valid_files_are_clean(name, data):
    result = validator.validate_file(name, data, MAX)
    assert result["status"] == validator.CLEAN
    assert result["reasons"] == []


def test_sha256_matches_hashlib():
    data = b"fingerprint me"
    result = validator.validate_file("a.txt", data, MAX)
    assert result["sha256"] == hashlib.sha256(data).hexdigest()


# ---------- files that SHOULD be quarantined ----------

def test_exe_renamed_to_pdf_is_caught():
    """The headline feature: a program disguised as an invoice."""
    result = validator.validate_file("invoice.pdf", EXE, MAX)
    assert result["status"] == validator.QUARANTINE
    assert any("Windows executable" in r for r in result["reasons"])
    assert any("spoofing" in r for r in result["reasons"])


def test_text_file_that_is_really_a_program():
    result = validator.validate_file("readme.txt", b"\x7fELF\x02\x01\x01\x00", MAX)
    assert result["status"] == validator.QUARANTINE
    assert any("Linux executable" in r for r in result["reasons"])


@pytest.mark.parametrize("name", ["setup.exe", "script.ps1", "invoice.pdf.exe", "run.BAT"])
def test_blocked_extensions(name):
    result = validator.validate_file(name, b"anything", MAX)
    assert result["status"] == validator.QUARANTINE
    assert any("blocked" in r for r in result["reasons"])


@pytest.mark.parametrize("name", ["archive.zip", "noextension"])
def test_unknown_extensions(name):
    result = validator.validate_file(name, b"anything", MAX)
    assert result["status"] == validator.QUARANTINE
    assert any("allow-list" in r for r in result["reasons"])


def test_empty_file():
    result = validator.validate_file("empty.txt", b"", MAX)
    assert result["status"] == validator.QUARANTINE
    assert "File is empty" in result["reasons"]


def test_file_over_size_limit():
    result = validator.validate_file("big.txt", b"a" * (MAX + 1), MAX)
    assert result["status"] == validator.QUARANTINE
    assert any("larger than" in r for r in result["reasons"])


def test_png_with_wrong_content():
    result = validator.validate_file("photo.png", b"definitely not an image", MAX)
    assert result["status"] == validator.QUARANTINE
    assert any("spoofing" in r for r in result["reasons"])


def test_broken_json():
    result = validator.validate_file("data.json", b'{"missing": "bracket"', MAX)
    assert result["status"] == validator.QUARANTINE
    assert any("Invalid JSON" in r for r in result["reasons"])


def test_text_with_binary_bytes():
    result = validator.validate_file("notes.txt", b"looks like text\x00\x00\x00", MAX)
    assert result["status"] == validator.QUARANTINE


def test_text_not_utf8():
    result = validator.validate_file("notes.csv", b"caf\xe9,ok", MAX)
    assert result["status"] == validator.QUARANTINE
    assert any("UTF-8" in r for r in result["reasons"])


def test_oversize_result_skips_hash():
    result = validator.oversize_result("huge.pdf", 50_000_000, MAX)
    assert result["status"] == validator.QUARANTINE
    assert result["sha256"] is None
