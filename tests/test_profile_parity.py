"""Byte-for-byte packaging parity between root profiles/ and packaged data/profiles/."""
from __future__ import annotations

from pathlib import Path


def test_profiles_byte_for_byte_parity():
    repo_root = Path(__file__).resolve().parents[1]
    root_dir = repo_root / "profiles"
    pkg_dir = repo_root / "src" / "agy_bridge" / "data" / "profiles"

    assert root_dir.is_dir(), f"missing root profiles dir: {root_dir}"
    assert pkg_dir.is_dir(), f"missing packaged profiles dir: {pkg_dir}"

    root_files = sorted(p.name for p in root_dir.glob("*.json"))
    pkg_files = sorted(p.name for p in pkg_dir.glob("*.json"))
    assert root_files == pkg_files, f"profile file list mismatch: {root_files} vs {pkg_files}"
    assert root_files, "expected at least one profile JSON file"

    for name in root_files:
        root_bytes = (root_dir / name).read_bytes()
        pkg_bytes = (pkg_dir / name).read_bytes()
        assert root_bytes == pkg_bytes, f"profile byte drift detected in {name}"
