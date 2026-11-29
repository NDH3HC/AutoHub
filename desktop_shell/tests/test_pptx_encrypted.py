"""Encrypted PowerPoint workflow: decrypt-first, ordered candidates, temp-copy lifecycle, and no secret leakage.

Encrypted fixtures are real OOXML files produced by msoffcrypto, not mocks.
"""

from __future__ import annotations

import io
import logging
import tempfile
from pathlib import Path

import msoffcrypto
import pytest
from pptx import Presentation

from app.core.pptx import pptx_handler as handler_module
from app.core.pptx.pptx_errors import (
    PresentationPasswordRejectedError,
    PresentationPasswordRequiredError,
    PptxHandlerError,
    PptxOperationCancelled,
    UnsupportedPresentationError,
)
from app.core.pptx.pptx_handler import PptxHandler
from app.core.pptx.pptx_options import PptxOpenOptions

NO_PASSWORD = (
    "This PowerPoint presentation is password protected. Add a password in Settings > Privacy and try again."
)
ALL_REJECTED = "Unable to open the protected PowerPoint presentation using the configured passwords."


def _plain_deck_bytes() -> bytes:
    presentation = Presentation()
    presentation.slides.add_slide(presentation.slide_layouts[0]).shapes.title.text = "Confidential Roadmap"
    buffer = io.BytesIO()
    presentation.save(buffer)
    return buffer.getvalue()


def _encrypt(data: bytes, password: str) -> bytes:
    out = io.BytesIO()
    msoffcrypto.OfficeFile(io.BytesIO(data)).encrypt(password, out)
    return out.getvalue()


@pytest.fixture
def encrypted(tmp_path: Path) -> Path:
    path = tmp_path / "protected.pptx"
    path.write_bytes(_encrypt(_plain_deck_bytes(), "right-pw"))
    return path


@pytest.fixture
def plain(tmp_path: Path) -> Path:
    path = tmp_path / "plain.pptx"
    path.write_bytes(_plain_deck_bytes())
    return path


def _temp_copies() -> set[str]:
    return {p.name for p in Path(tempfile.gettempdir()).glob("autohub_pptx_*")}


# --- detection and the normal path --------------------------------------------------

def test_unencrypted_presentation_bypasses_decryption(plain, monkeypatch) -> None:
    called: list[object] = []

    def spy(*args, **kwargs):  # noqa: ANN002, ANN003
        called.append(args)
        raise AssertionError("an unencrypted presentation must not be decrypted")

    monkeypatch.setattr(handler_module.encrypted_office, "decrypt_with_candidates", spy)
    with PptxHandler.open(plain, password_candidates=lambda: ("unused-pw",)) as handler:
        assert handler.protected is False
    assert called == []


# --- ordered candidates -------------------------------------------------------------

def test_correct_first_password_opens_decrypted_copy(encrypted) -> None:
    with PptxHandler.open(encrypted, password_candidates=lambda: ("right-pw",)) as handler:
        assert handler.protected is True
        assert handler.get_slide_title(1) == "Confidential Roadmap"


def test_wrong_first_then_correct_second_stops_at_second(encrypted, monkeypatch) -> None:
    attempts: list[str] = []
    real = msoffcrypto.OfficeFile

    def recording(stream):  # noqa: ANN001
        office_file = real(stream)
        real_load_key = office_file.load_key

        def load_key(password=None, **kwargs):  # noqa: ANN001, ANN003
            attempts.append(password)
            return real_load_key(password=password, **kwargs)

        office_file.load_key = load_key
        return office_file

    monkeypatch.setattr(handler_module.encrypted_office.msoffcrypto, "OfficeFile", recording)
    with PptxHandler.open(encrypted, password_candidates=lambda: ("wrong-pw", "right-pw", "never-tried")) as handler:
        assert handler.get_slide_title(1) == "Confidential Roadmap"
    assert attempts == ["wrong-pw", "right-pw"], "must stop at the first success and never try the third"


def test_all_candidates_rejected_raises_typed_error(encrypted) -> None:
    with pytest.raises(PresentationPasswordRejectedError) as info:
        PptxHandler.open(encrypted, password_candidates=lambda: ("bad-one", "bad-two"))
    assert str(info.value).startswith(ALL_REJECTED)


def test_no_configured_password_fails_before_any_engine_starts(encrypted, monkeypatch) -> None:
    started: list[object] = []
    monkeypatch.setattr(handler_module, "PythonPptxEngine", lambda path: started.append(path) or _NeverOpen())
    with pytest.raises(PresentationPasswordRequiredError) as info:
        PptxHandler.open(encrypted, password_candidates=lambda: ())
    assert str(info.value).startswith(NO_PASSWORD)
    assert started == [], "PowerPoint and python-pptx must not be started for an encrypted file without a password"


def test_no_candidate_provider_at_all_is_treated_as_no_password(encrypted) -> None:
    with pytest.raises(PresentationPasswordRequiredError):
        PptxHandler.open(encrypted)


def test_explicit_password_is_tried_first(encrypted) -> None:
    options = PptxOpenOptions(password="right-pw")
    with PptxHandler.open(encrypted, options=options, password_candidates=lambda: ("wrong-pw",)) as handler:
        assert handler.get_slide_title(1) == "Confidential Roadmap"


def test_duplicate_candidates_are_tried_once(encrypted, monkeypatch) -> None:
    attempts: list[str] = []
    real = msoffcrypto.OfficeFile

    def recording(stream):  # noqa: ANN001
        office_file = real(stream)
        real_load_key = office_file.load_key

        def load_key(password=None, **kwargs):  # noqa: ANN001, ANN003
            attempts.append(password)
            return real_load_key(password=password, **kwargs)

        office_file.load_key = load_key
        return office_file

    monkeypatch.setattr(handler_module.encrypted_office.msoffcrypto, "OfficeFile", recording)
    with pytest.raises(PresentationPasswordRejectedError):
        PptxHandler.open(encrypted, password_candidates=lambda: ("same-pw", "same-pw", "same-pw"))
    assert attempts == ["same-pw"]


def test_explicit_and_configured_duplicate_is_tried_once(encrypted, monkeypatch) -> None:
    attempts: list[str] = []
    real = msoffcrypto.OfficeFile

    def recording(stream):  # noqa: ANN001
        office_file = real(stream)
        real_load_key = office_file.load_key

        def load_key(password=None, **kwargs):  # noqa: ANN001, ANN003
            attempts.append(password)
            return real_load_key(password=password, **kwargs)

        office_file.load_key = load_key
        return office_file

    monkeypatch.setattr(handler_module.encrypted_office.msoffcrypto, "OfficeFile", recording)
    options = PptxOpenOptions(password="shared-pw")
    with pytest.raises(PresentationPasswordRejectedError):
        PptxHandler.open(encrypted, options=options, password_candidates=lambda: ("shared-pw",))
    assert attempts == ["shared-pw"]


# --- temporary copy lifecycle -------------------------------------------------------

def test_temp_copy_keeps_original_extension(encrypted, monkeypatch) -> None:
    names: list[str] = []
    real_write = handler_module._write_temp

    def capture(decrypted, original):  # noqa: ANN001
        temp = real_write(decrypted, original)
        names.append(temp.name)
        return temp

    monkeypatch.setattr(handler_module, "_write_temp", capture)
    with PptxHandler.open(encrypted, password_candidates=lambda: ("right-pw",)):
        pass
    assert names and names[0].endswith(".pptx")
    assert names[0].startswith("autohub_pptx_")


def test_temp_copy_is_removed_after_close(encrypted) -> None:
    before = _temp_copies()
    with PptxHandler.open(encrypted, password_candidates=lambda: ("right-pw",)) as handler:
        assert handler.protected is True
    assert _temp_copies() - before == set(), "the decrypted copy must be deleted when the session closes"


def test_temp_copy_is_removed_when_password_is_rejected(encrypted) -> None:
    before = _temp_copies()
    with pytest.raises(PresentationPasswordRejectedError):
        PptxHandler.open(encrypted, password_candidates=lambda: ("bad-pw",))
    assert _temp_copies() - before == set()


def test_temp_copy_is_removed_when_open_fails_after_decryption(encrypted, monkeypatch) -> None:
    before = _temp_copies()

    def broken_open(self) -> None:  # noqa: ANN001
        raise PptxHandlerError("engine failed", operation="open")

    monkeypatch.setattr("app.core.pptx.python_pptx_engine.PythonPptxEngine.open", broken_open)
    with pytest.raises(PptxHandlerError):
        PptxHandler.open(encrypted, password_candidates=lambda: ("right-pw",))
    assert _temp_copies() - before == set()


def test_original_encrypted_file_is_never_modified(encrypted) -> None:
    before = encrypted.read_bytes()
    with PptxHandler.open(encrypted, password_candidates=lambda: ("right-pw",)):
        pass
    assert encrypted.read_bytes() == before


def test_decrypted_content_is_never_written_beside_the_source(encrypted) -> None:
    before = {p.name for p in encrypted.parent.iterdir()}
    with PptxHandler.open(encrypted, password_candidates=lambda: ("right-pw",)):
        pass
    assert {p.name for p in encrypted.parent.iterdir()} == before


# --- cancellation -------------------------------------------------------------------

def test_cancellation_before_attempt_raises_and_leaves_no_temp(encrypted) -> None:
    before = _temp_copies()
    with pytest.raises(PptxOperationCancelled):
        PptxHandler.open(encrypted, password_candidates=lambda: ("right-pw",), is_cancelled=lambda: True)
    assert _temp_copies() - before == set()


def test_cancellation_between_attempts_stops_without_trying_next(encrypted, monkeypatch) -> None:
    attempts: list[str] = []
    real = msoffcrypto.OfficeFile

    def recording(stream):  # noqa: ANN001
        office_file = real(stream)
        real_load_key = office_file.load_key

        def load_key(password=None, **kwargs):  # noqa: ANN001, ANN003
            attempts.append(password)
            return real_load_key(password=password, **kwargs)

        office_file.load_key = load_key
        return office_file

    monkeypatch.setattr(handler_module.encrypted_office.msoffcrypto, "OfficeFile", recording)
    flag = {"stop": False}

    def cancel_after_first() -> bool:
        return flag["stop"]

    real_decrypt = handler_module.encrypted_office.decrypt_with_candidates

    def wrapper(path, candidates, **kwargs):  # noqa: ANN001, ANN003
        def on_rejected() -> None:
            flag["stop"] = True

        kwargs["on_rejected"] = on_rejected
        return real_decrypt(path, candidates, **kwargs)

    monkeypatch.setattr(handler_module.encrypted_office, "decrypt_with_candidates", wrapper)
    with pytest.raises(PptxOperationCancelled):
        PptxHandler.open(
            encrypted,
            password_candidates=lambda: ("wrong-pw", "right-pw"),
            is_cancelled=cancel_after_first,
        )
    assert attempts == ["wrong-pw"], "cancellation after a rejection must stop before the next candidate"


# --- errors, logs, and secrets ------------------------------------------------------

def test_corrupt_encrypted_container_raises_typed_error(tmp_path) -> None:
    broken = tmp_path / "damaged.pptx"
    broken.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64)
    with pytest.raises(UnsupportedPresentationError):
        PptxHandler.open(broken, password_candidates=lambda: ("any-pw",))


def test_passwords_never_appear_in_errors(encrypted) -> None:
    with pytest.raises(PresentationPasswordRejectedError) as info:
        PptxHandler.open(encrypted, password_candidates=lambda: ("unique-secret-marker-7721",))
    assert "unique-secret-marker-7721" not in str(info.value)
    assert "unique-secret-marker-7721" not in repr(info.value)


def test_passwords_and_content_never_appear_in_logs(encrypted, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    secret = "unique-secret-marker-7722"
    with pytest.raises(PresentationPasswordRejectedError):
        PptxHandler.open(encrypted, password_candidates=lambda: (secret,))
    with PptxHandler.open(encrypted, password_candidates=lambda: ("right-pw",)) as handler:
        handler.list_slides()
    assert secret not in caplog.text
    assert "Confidential Roadmap" not in caplog.text


class _NeverOpen:
    def open(self) -> None:
        raise AssertionError("engine must not open")

    def close(self) -> None:
        return None
