"""Refresh the Knowledge Base snapshot from the public Google Doc.

Run by hand, then read the git diff before committing: a changed fact here changes answers.
"""

import re
import sys
import urllib.request
from pathlib import Path

SOURCE = (
    "https://docs.google.com/document/d/"
    "12lz4L7rbOod86ouZ_ir5pd_uwySbnuw6uUKwNaZcd84/export?format=md"
)
TARGET = Path(__file__).resolve().parents[1] / "backend" / "kb" / "knowledge_base.md"


def clean(markdown: str) -> str:
    """Remove images and export noise. Words, numbers and tables stay as they are."""
    text = markdown.replace("\r\n", "\n")
    text = re.sub(r"^\[image\d+\]: <data:.*$", "", text, flags=re.MULTILINE)
    text = re.sub(r"!\[[^\]]*\]\[image\d+\]", "", text)
    text = re.sub(r"\\([^\w\s|\\])", r"\1", text)  # keep \| because it is inside table cells
    text = re.sub(r"^(#+) \*\*(.*?)\*\*[ \t]*$", r"\1 \2", text, flags=re.MULTILINE)
    text = re.sub(r"^(#+ \d+(?:\.\d+)?\.?)\s+", r"\1 ", text, flags=re.MULTILINE)
    text = re.sub(r"[ \t]+$", "", text, flags=re.MULTILINE)
    return re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"


def main() -> None:
    with urllib.request.urlopen(SOURCE, timeout=30) as response:
        text = clean(response.read().decode("utf-8"))
    if "# 1. About Alumnx AI Labs" not in text or "₹" not in text:
        sys.exit("The download doesn't look like the Knowledge Base. Snapshot left unchanged.")
    TARGET.write_text(text, encoding="utf-8", newline="\n")
    print(f"Wrote {TARGET.name}: {len(text):,} characters")


if __name__ == "__main__":
    main()
