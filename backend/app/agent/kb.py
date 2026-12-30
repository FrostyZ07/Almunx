import hashlib
import re
from dataclasses import dataclass
from functools import cached_property, lru_cache
from pathlib import Path

KB_FILE = Path(__file__).resolve().parents[2] / "kb" / "knowledge_base.md"
# "# 3. Our programs" and "## 3.1 AI FDE Accelerator", but not "### 1. Practical projects".
HEADING = re.compile(r"^(?:# (\d+)\.|## (\d+\.\d+)) (.+)$", re.MULTILINE)


@dataclass(frozen=True)
class KnowledgeBase:
    text: str

    @cached_property
    def hash(self) -> str:
        return hashlib.sha256(self.text.encode()).hexdigest()[:12]

    @cached_property
    def sections(self) -> dict[str, str]:
        """Section number to title, for example {"3.1": "AI FDE Accelerator"}."""
        return {top or sub: title.strip() for top, sub, title in HEADING.findall(self.text)}


@lru_cache
def load_kb() -> KnowledgeBase:
    return KnowledgeBase(KB_FILE.read_text(encoding="utf-8"))
