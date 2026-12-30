"""Turn an uploaded resume into plain text, in memory. The file is never written to disk."""

import io
import re
import zipfile

import docx
from docx.oxml.ns import qn
from pypdf import PdfReader

MAX_BYTES = 5 * 1024 * 1024
MAX_PAGES = 15
MAX_UNZIPPED_BYTES = 50 * 1024 * 1024
MIN_TEXT = 100
MAX_TEXT = 30_000


class ResumeError(Exception):
    """The file can't be used. The message is shown to the user."""


def read_resume(data: bytes) -> tuple[str, str]:
    """Return the file's kind ("PDF" or "Word") and its text. Judged by content, not by name."""
    if len(data) > MAX_BYTES:
        raise ResumeError("That file is over 5 MB. Please upload a smaller one.")
    if data[:1024].lstrip().startswith(b"%PDF-"):
        kind, read = "PDF", _read_pdf
    elif data.startswith(b"PK\x03\x04"):
        kind, read = "Word", _read_docx
    elif data.startswith(b"\xd0\xcf\x11\xe0"):
        raise ResumeError(
            "That's the older .doc format, or a password-protected file. "
            "Please save it as an unprotected .docx or PDF and try again."
        )
    else:
        raise ResumeError("Please upload a PDF or Word (.docx) file.")

    try:
        text = read(data)
    except ResumeError:
        raise
    except Exception as error:
        raise ResumeError("I couldn't open that file. It may be damaged.") from error

    text = re.sub(r"[ \t\xa0]+", " ", text.replace("\x00", ""))
    text = re.sub(r"\s*\n\s*", "\n", text).strip()
    if len(text) < MIN_TEXT:
        raise ResumeError(
            "I found almost no text in that file, so it may be a scan or a photo. "
            "Please upload a PDF with selectable text, or a Word file."
        )
    return kind, text[:MAX_TEXT]


def _read_pdf(data: bytes) -> str:
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted and not reader.decrypt(""):
        raise ResumeError("That PDF needs a password. Please upload one without a password.")
    if len(reader.pages) > MAX_PAGES:
        raise ResumeError(f"That PDF has over {MAX_PAGES} pages. Please upload just your resume.")
    return "\n".join(page.extract_text() for page in reader.pages)


def _read_docx(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if "word/document.xml" not in archive.namelist():
            raise ResumeError("Please upload a PDF or Word (.docx) file.")
        # A tiny file can unpack to gigabytes and take the server down.
        if sum(item.file_size for item in archive.infolist()) > MAX_UNZIPPED_BYTES:
            raise ResumeError("That Word file is too large to open. Please try a PDF.")

    # Walk the raw text, because many resume templates use tables and text boxes, which
    # python-docx's paragraph list leaves out.
    paragraph, text_tag = qn("w:p"), qn("w:t")
    breaks = {qn("w:br"): "\n", qn("w:tab"): " "}
    old_copy = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
    parts = []
    last = None
    for node in docx.Document(io.BytesIO(data)).element.body.iter(text_tag, *breaks):
        if next(node.iterancestors(old_copy), None) is not None:
            continue  # Word stores text boxes twice
        current = next(node.iterancestors(paragraph), None)
        if current is not last:
            parts.append("\n")
            last = current
        parts.append(breaks.get(node.tag) or node.text or "")
    return "".join(parts)
