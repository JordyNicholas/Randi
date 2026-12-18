"""Unit tests for the runtime copyleft license gate."""

from __future__ import annotations

from scripts.check_runtime_licenses import is_copyleft, is_unknown_license


def test_mit_is_not_copyleft() -> None:
    assert is_copyleft("MIT") is False
    assert is_copyleft("Apache-2.0") is False
    assert is_copyleft("BSD-3-Clause") is False
    assert is_copyleft("PSF-2.0") is False


def test_gpl_family_is_copyleft() -> None:
    assert is_copyleft("GPL") is True
    assert is_copyleft("GPLv3") is True
    assert is_copyleft("LGPL-2.1") is True
    assert is_copyleft("AGPL-3.0") is True
    assert is_copyleft("GNU General Public License") is True
    assert is_copyleft("GNU Lesser General Public License") is True
    assert is_copyleft("GNU Affero General Public License") is True


def test_unknown_or_empty_license_is_rejected() -> None:
    assert is_unknown_license("UNKNOWN") is True
    assert is_unknown_license("unknown") is True
    assert is_unknown_license("  UNKNOWN  ") is True
    assert is_unknown_license("") is True
    assert is_unknown_license("   ") is True
    assert is_unknown_license("MIT") is False
    assert is_unknown_license("Apache-2.0") is False
