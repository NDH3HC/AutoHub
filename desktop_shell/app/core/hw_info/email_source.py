"""Reads the body and Excel attachments of a user-selected .eml or .msg file. Nothing is written to disk.

Only the root message body and file attachments (MAPI 37010102 data streams) are used. Embedded messages are ignored.
"""

from __future__ import annotations

import email
from dataclasses import dataclass, field
from email import policy
from pathlib import Path

import olefile

from app.core.hw_info.errors import SourceWarning, WarningCode

_EXCEL_SUFFIXES = (".xlsx", ".xlsm")
_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_MSG_HTML_BODY_UNICODE = "__substg1.0_1013001F"
_MSG_TEXT_BODY_UNICODE = "__substg1.0_1000001F"
_MSG_ATTACH_PREFIX = "__attach_version1.0_"
_MSG_FILE_DATA = "__substg1.0_37010102"
_MSG_LONG_NAME = "__substg1.0_3707001F"
_MSG_SHORT_NAME = "__substg1.0_3704001F"


class EmailSourceError(Exception):
    """A user-facing reason the email could not be read."""


@dataclass(frozen=True, slots=True)
class ExcelAttachment:
    name: str
    data: bytes
    password_protected: bool = False


@dataclass(frozen=True, slots=True)
class EmailContent:
    html: str | None
    text: str | None
    excel_attachments: tuple[ExcelAttachment, ...] = ()
    other_attachment_count: int = 0
    warnings: tuple[SourceWarning, ...] = field(default_factory=tuple)


def is_encrypted_container(data: bytes) -> bool:
    """True for an OLE2 container, which is how password-protected OOXML is stored; no password is tried."""
    return data.startswith(_OLE2_MAGIC)


def _is_excel(name: str) -> bool:
    return name.lower().endswith(_EXCEL_SUFFIXES)


def read_eml(path: Path) -> EmailContent:
    try:
        message = email.message_from_bytes(path.read_bytes(), policy=policy.default)
    except Exception as error:  # noqa: BLE001 - any unparsable message is reported the same way
        raise EmailSourceError("The email file could not be opened.") from error
    html_parts: list[str] = []
    text_parts: list[str] = []
    attachments: list[ExcelAttachment] = []
    other = 0
    for part in message.walk():
        if part.is_multipart():
            continue
        name = part.get_filename()
        if name:
            if _is_excel(name):
                payload = part.get_payload(decode=True) or b""
                attachments.append(ExcelAttachment(name=name, data=payload, password_protected=is_encrypted_container(payload)))
            else:
                other += 1
            continue
        content_type = part.get_content_type()
        if content_type == "text/html":
            html_parts.append(part.get_content())
        elif content_type == "text/plain":
            text_parts.append(part.get_content())
    html = "\n".join(html_parts) if html_parts else None
    text = "\n".join(text_parts) if text_parts else None
    return EmailContent(
        html=html,
        text=text,
        excel_attachments=tuple(attachments),
        other_attachment_count=other,
        warnings=_body_warnings(html, text),
    )


def _body_warnings(html: str | None, text: str | None) -> tuple[SourceWarning, ...]:
    if html:
        return ()
    if text:
        return (SourceWarning(WarningCode.PLAIN_TEXT_FALLBACK, "No HTML table in the message body; plain text is used."),)
    return (SourceWarning(WarningCode.NO_HTML_TABLE, "The message body has no readable content."),)


def _msg_text(ole: olefile.OleFileIO, stream: str) -> str | None:
    if not ole.exists(stream):
        return None
    raw = ole.openstream(stream).read()
    return raw.decode("utf-16-le", errors="replace").rstrip("\x00") or None


def read_msg(path: Path) -> EmailContent:
    try:
        ole = olefile.OleFileIO(str(path))
    except Exception as error:  # noqa: BLE001 - olefile raises several non-OSError types for a bad container
        raise EmailSourceError("The Outlook message could not be opened.") from error
    try:
        html = _msg_text(ole, _MSG_HTML_BODY_UNICODE)
        text = _msg_text(ole, _MSG_TEXT_BODY_UNICODE)
        attachments: list[ExcelAttachment] = []
        other = 0
        attachment_roots = sorted(
            {entry[0] for entry in ole.listdir(streams=False, storages=True) if entry[0].startswith(_MSG_ATTACH_PREFIX)}
        )
        for root in attachment_roots:
            if not ole.exists(f"{root}/{_MSG_FILE_DATA}"):
                continue
            name = _msg_text(ole, f"{root}/{_MSG_LONG_NAME}") or _msg_text(ole, f"{root}/{_MSG_SHORT_NAME}") or ""
            data = ole.openstream(f"{root}/{_MSG_FILE_DATA}").read()
            if _is_excel(name):
                attachments.append(ExcelAttachment(name=name, data=data, password_protected=is_encrypted_container(data)))
            else:
                other += 1
    finally:
        ole.close()
    return EmailContent(
        html=html,
        text=text,
        excel_attachments=tuple(attachments),
        other_attachment_count=other,
        warnings=_body_warnings(html, text),
    )


def read_email(path: str | Path) -> EmailContent:
    source = Path(path)
    suffix = source.suffix.lower()
    if suffix == ".eml":
        return read_eml(source)
    if suffix == ".msg":
        return read_msg(source)
    raise EmailSourceError("Unsupported email file type.")
