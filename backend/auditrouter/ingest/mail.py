"""Parse mail stores into canonical messages. The rest of the pipeline never
knows whether bytes came from an .eml, .mbox, .zip, .pst, or (later) a live
mailbox — that is the EvidenceConnector contract.
"""
from __future__ import annotations

import email
import email.policy
import email.utils
import hashlib
import io
import mailbox
import tempfile
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path


@dataclass
class CanonicalAttachment:
    filename: str
    content_type: str
    data: bytes


@dataclass
class CanonicalMessage:
    subject: str
    sender: str
    recipients: str
    date: datetime | None
    body_text: str
    raw: bytes
    attachments: list[CanonicalAttachment] = field(default_factory=list)

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.raw).hexdigest()


def parse_eml(raw: bytes) -> CanonicalMessage:
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    body_text = ""
    attachments: list[CanonicalAttachment] = []

    body_part = msg.get_body(preferencelist=("plain", "html"))
    if body_part is not None:
        try:
            body_text = body_part.get_content()
        except Exception:
            body_text = ""

    for part in msg.iter_attachments():
        filename = part.get_filename() or "attachment.bin"
        try:
            payload = part.get_payload(decode=True) or b""
        except Exception:
            payload = b""
        attachments.append(
            CanonicalAttachment(
                filename=filename,
                content_type=part.get_content_type(),
                data=payload,
            )
        )

    date = None
    if msg.get("Date"):
        try:
            date = email.utils.parsedate_to_datetime(msg["Date"])
        except Exception:
            date = None

    return CanonicalMessage(
        subject=str(msg.get("Subject", "")),
        sender=str(msg.get("From", "")),
        recipients=str(msg.get("To", "")),
        date=date,
        body_text=body_text if isinstance(body_text, str) else "",
        raw=raw,
        attachments=attachments,
    )


def parse_mbox(raw: bytes) -> list[CanonicalMessage]:
    with tempfile.NamedTemporaryFile(suffix=".mbox", delete=False) as f:
        f.write(raw)
        path = f.name
    out: list[CanonicalMessage] = []
    box = mailbox.mbox(path)
    try:
        for msg in box:
            out.append(parse_eml(bytes(msg)))
    finally:
        box.close()
        Path(path).unlink(missing_ok=True)
    return out


def parse_zip(raw: bytes) -> list[CanonicalMessage]:
    """ZIP of .eml files (the common litigation-export shape)."""
    out: list[CanonicalMessage] = []
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = info.filename.lower()
            data = zf.read(info)
            if name.endswith(".eml"):
                out.append(parse_eml(data))
            elif name.endswith(".mbox"):
                out.extend(parse_mbox(data))
    return out


def parse_pst(raw: bytes) -> list[CanonicalMessage]:
    """PST via libpff (optional dependency: pip install 'auditrouter[pst]')."""
    try:
        import pypff  # type: ignore
    except ImportError as e:
        raise RuntimeError(
            "PST support requires libpff-python: pip install 'auditrouter[pst]'"
        ) from e

    with tempfile.NamedTemporaryFile(suffix=".pst", delete=False) as f:
        f.write(raw)
        path = f.name

    out: list[CanonicalMessage] = []

    def walk(folder):
        for i in range(folder.number_of_sub_messages):
            m = folder.get_sub_message(i)
            headers = (m.transport_headers or "").encode()
            body = (m.plain_text_body or b"") if isinstance(m.plain_text_body, bytes) else (
                m.plain_text_body or ""
            ).encode()
            raw_msg = headers + b"\r\n" + body
            cm = parse_eml(raw_msg)
            if not cm.body_text:
                cm.body_text = body.decode(errors="replace")
            for j in range(m.number_of_attachments):
                a = m.get_attachment(j)
                data = a.read_buffer(a.get_size()) if a.get_size() else b""
                cm.attachments.append(
                    CanonicalAttachment(
                        filename=getattr(a, "name", None) or f"attachment_{j}.bin",
                        content_type="application/octet-stream",
                        data=data,
                    )
                )
            out.append(cm)
        for i in range(folder.number_of_sub_folders):
            walk(folder.get_sub_folder(i))

    pst = pypff.file()
    try:
        pst.open(path)
        walk(pst.get_root_folder())
    finally:
        pst.close()
        Path(path).unlink(missing_ok=True)
    return out


def parse_any(filename: str, raw: bytes) -> list[CanonicalMessage]:
    name = filename.lower()
    if name.endswith(".eml"):
        return [parse_eml(raw)]
    if name.endswith(".mbox"):
        return parse_mbox(raw)
    if name.endswith(".zip"):
        return parse_zip(raw)
    if name.endswith(".pst"):
        return parse_pst(raw)
    raise ValueError(f"unsupported evidence file type: {filename}")
