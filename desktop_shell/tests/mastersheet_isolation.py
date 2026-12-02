"""Test-side isolation for MasterSheet writes.

Repository samples and templates are read-only for tests. Write-capable tests copy the workbook into tmp_path first.
The guard records any save-path write whose destination resolves inside data/samples or data/templates. Recording
(not raising) matters because save_service maps every exception to a typed result, so a raised guard error could be
hidden. The autouse check fails the test at teardown if a violation was recorded, a repository workbook changed, or a
new file or backup appeared in those folders. Test-only: production paths are not restricted.
"""

from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
REPO_SAMPLES = REPO_ROOT / "data" / "samples"
REPO_TEMPLATES = REPO_ROOT / "data" / "templates"
MASTERSHEET_SAMPLES = REPO_SAMPLES / "MasterSheet"
PROTECTED_ROOTS = (REPO_SAMPLES, REPO_TEMPLATES)
UNSAFE_MESSAGE = "Unsafe MasterSheet test destination: write-capable tests must use tmp_path."


def _key(path: Path | str) -> str:
    return os.path.normcase(str(Path(path).resolve()))


def is_protected_destination(path: Path | str) -> bool:
    key = _key(path)
    for root in PROTECTED_ROOTS:
        root_key = _key(root)
        if key == root_key or key.startswith(root_key + os.sep):
            return True
    return False


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def protected_workbook_hashes() -> dict[str, str]:
    files = [p for root in (MASTERSHEET_SAMPLES, REPO_TEMPLATES) for p in root.rglob("*") if p.is_file()]
    return {str(p): file_sha256(p) for p in sorted(files)}


def protected_files() -> frozenset[str]:
    found: set[str] = set()
    for root in PROTECTED_ROOTS:
        for dirpath, _dirnames, filenames in os.walk(root):
            found.update(os.path.join(dirpath, name) for name in filenames)
    return frozenset(found)


def _problems(before_hashes: dict[str, str], before_files: frozenset[str], violations: list[str]) -> list[str]:
    after_hashes = protected_workbook_hashes()
    changed = sorted(Path(p).name for p, digest in before_hashes.items() if after_hashes.get(p) != digest)
    added = sorted(Path(p).name for p in protected_files() - before_files)
    backups = [name for name in added if "_backup_" in name]
    problems = [f"write refused: {name}" for name in violations]
    if changed:
        problems.append(f"repository workbook changed: {', '.join(changed)}")
    if added:
        problems.append(f"new file in repository data folder: {', '.join(added)}")
    if backups:
        problems.append(f"test-generated backup in repository data folder: {', '.join(backups)}")
    return problems


def install_write_guard(monkeypatch: pytest.MonkeyPatch, violations: list[str]) -> None:
    """Record and block MasterSheet save-path writes whose destination is inside a repository data folder."""
    from app.core.mastersheet import save_service as service

    real_save, real_save_as = service.save, service.save_as
    real_build, real_replace, real_backup = (
        service.build_patched_package,
        service.replace_atomically,
        service.create_backup,
    )

    def check(path: Path | str) -> bool:
        if is_protected_destination(path):
            violations.append(Path(path).name)
            return False
        return True

    def guarded_save(session, *args, **kwargs):
        if not check(session.path):
            return service.SaveResult(ok=False, code=service.ERR_SAVE_FAILED, reason=UNSAFE_MESSAGE)
        return real_save(session, *args, **kwargs)

    def guarded_save_as(session, destination, *args, **kwargs):
        if not check(destination):
            return service.SaveResult(ok=False, code=service.ERR_SAVE_FAILED, reason=UNSAFE_MESSAGE)
        return real_save_as(session, destination, *args, **kwargs)

    def guarded_build(package, output, document):
        if not check(output):
            raise service.PackageWriteError("UNSAFE_DESTINATION", UNSAFE_MESSAGE)
        return real_build(package, output, document)

    def guarded_replace(temp, destination):
        if not check(destination):
            raise service.OfficeSaveError(UNSAFE_MESSAGE)
        return real_replace(temp, destination)

    def guarded_backup(source, *args, **kwargs):
        if not check(source):
            raise service.OfficeSaveError(UNSAFE_MESSAGE)
        return real_backup(source, *args, **kwargs)

    monkeypatch.setattr(service, "save", guarded_save)
    monkeypatch.setattr(service, "save_as", guarded_save_as)
    monkeypatch.setattr(service, "build_patched_package", guarded_build)
    monkeypatch.setattr(service, "replace_atomically", guarded_replace)
    monkeypatch.setattr(service, "create_backup", guarded_backup)


def _require(path: Path) -> Path:
    if not path.exists():
        pytest.skip(f"{path.name} is not present")
    return path


@pytest.fixture(autouse=True)
def mastersheet_isolation(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch):
    if not request.node.path.name.startswith("test_mastersheet"):
        yield
        return
    before_hashes = protected_workbook_hashes()
    before_files = protected_files()
    violations: list[str] = []
    install_write_guard(monkeypatch, violations)
    yield
    problems = _problems(before_hashes, before_files, violations)
    if problems:
        pytest.fail("MasterSheet isolation: " + "; ".join(problems), pytrace=False)


@pytest.fixture
def mastersheet_sample_path():
    """Read-only repository sample path by file name. Never write to it."""

    def _sample(name: str) -> Path:
        return _require(MASTERSHEET_SAMPLES / name)

    return _sample


@pytest.fixture
def writable_mastersheet_copy(tmp_path: Path):
    """Copy of a repository MasterSheet sample under tmp_path. Safe to save, back up, or round-trip."""

    def _copy(name: str) -> Path:
        target = tmp_path / name
        shutil.copyfile(_require(MASTERSHEET_SAMPLES / name), target)
        return target

    return _copy


@pytest.fixture
def writable_mastersheet_template_copy(tmp_path: Path):
    """Copy of a repository MasterSheet template under tmp_path. Safe to save, back up, or round-trip."""

    def _copy(name: str) -> Path:
        target = tmp_path / name
        shutil.copyfile(_require(REPO_TEMPLATES / name), target)
        return target

    return _copy
