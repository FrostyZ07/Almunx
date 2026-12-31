import hashlib
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cached_property, lru_cache
from pathlib import Path

KB_FOLDER = Path(__file__).resolve().parents[2] / "kb"
# "# 3. Our programs" and "## 3.1 AI FDE Accelerator", but not "### 1. Practical projects".
NUMBERED = re.compile(r"^(?:# (\d+)\.|## (\d+\.\d+)) (.+)$", re.MULTILINE)
HEADING = re.compile(r"^(#{1,3}) (.+)$", re.MULTILINE)
CELL = re.compile(r"(?<!\\)\|")  # \| is text inside a cell

# A table in a section longer than this gets one chunk per row. About 600 tokens.
LONG_SECTION_BYTES = 2400


@dataclass(frozen=True)
class Chunk:
    section: str  # the numbered section it is cited as, such as "3.1"
    path: str  # its headings, so a fee can't be mistaken for another program's
    text: str

    @property
    def document(self) -> str:
        """The form Gemini Embedding 2 expects for text that will be searched."""
        return f"title: {self.path} | text: {self.text}"

    @cached_property
    def hash(self) -> str:
        return hashlib.sha256(self.document.encode()).hexdigest()


@dataclass(frozen=True)
class Conflict:
    """A fact on which Alumnx's own documents disagree."""

    section: str
    contains: str
    note: str


@dataclass(frozen=True)
class KnowledgeBase:
    text: str
    conflicts: tuple[Conflict, ...] = ()

    @cached_property
    def hash(self) -> str:
        """Changes with the text, the conflict notes or the way chunks are made."""
        return hashlib.sha256("".join(c.hash for c in self.chunks).encode()).hexdigest()[:12]

    @cached_property
    def sections(self) -> dict[str, str]:
        """Section number to title, for example {"3.1": "AI FDE Accelerator"}."""
        return {top or sub: title.strip() for top, sub, title in NUMBERED.findall(self.text)}

    @cached_property
    def chunks(self) -> list[Chunk]:
        """One chunk per heading, plus one per row of a long table."""
        return [
            Chunk(section, path, self._with_conflicts(section, text))
            for section, path, body in _split_by_heading(self.text)
            for path, text in _split_long_table(path, body)
        ]

    def _with_conflicts(self, section: str, text: str) -> str:
        notes = [
            f"\n\nNote: {c.note}"
            for c in self.conflicts
            if c.section == section and c.contains in text
        ]
        return text + "".join(notes)


def _split_by_heading(text: str) -> Iterator[tuple[str, str, str]]:
    """Yield (section number, heading path, body) for every heading that has a body."""
    headings = list(HEADING.finditer(text))
    first = headings[0].start() if headings else len(text)
    if opening := text[:first].strip():
        yield "1", "Overview", opening

    section = "1"
    parents: list[str] = []
    for i, heading in enumerate(headings):
        level = len(heading[1])
        parents = [*parents[: level - 1], heading[2].strip()]
        if number := NUMBERED.match(heading[0]):
            section = number[1] or number[2]
        end = headings[i + 1].start() if i + 1 < len(headings) else len(text)
        if body := text[heading.end() : end].strip():
            yield section, " > ".join(parents), body


def _split_long_table(path: str, body: str) -> Iterator[tuple[str, str]]:
    lines = body.split("\n")
    table = [line for line in lines if line.startswith("|")]
    if len(body.encode()) <= LONG_SECTION_BYTES or len(table) < 4:
        yield path, body
        return
    # An overview first: no search result can hold every row, and people ask for the whole list.
    first_columns = ["|".join(CELL.split(row)[:3]) + "|" for row in table]
    rest = "\n".join(line for line in lines if not line.startswith("|")).strip()
    yield path, "\n".join(first_columns) + (f"\n\n{rest}" if rest else "")
    header, rule, *rows = table
    for row in rows:
        name = CELL.split(row)[1].strip(" *")
        yield f"{path} > {name}", f"{header}\n{rule}\n{row}"


@lru_cache
def load_kb() -> KnowledgeBase:
    conflicts = json.loads((KB_FOLDER / "conflicts.json").read_text(encoding="utf-8"))
    return KnowledgeBase(
        (KB_FOLDER / "knowledge_base.md").read_text(encoding="utf-8"),
        tuple(Conflict(**conflict) for conflict in conflicts),
    )
