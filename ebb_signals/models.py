from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal


SourceSystem = Literal["tetco_enbridge", "sabine_gasnom", "other"]


@dataclass
class RawNotice:
    notice_id: str
    source_system: SourceSystem
    source_url: str
    subject: str
    body_text: str
    notice_types: list[str] = field(default_factory=list)
    posted_at: datetime | None = None
    effective_at: datetime | None = None
    ends_at: datetime | None = None
    raw_index_html: str | None = None

    def canonical_text(self) -> str:
        parts = [
            self.subject.strip(),
            " | ".join(self.notice_types),
            self.body_text.strip(),
        ]
        if self.posted_at:
            parts.append(self.posted_at.isoformat())
        if self.effective_at:
            parts.append(self.effective_at.isoformat())
        if self.ends_at:
            parts.append(self.ends_at.isoformat())
        return "\n".join(parts)


Envelope = dict[str, Any]
