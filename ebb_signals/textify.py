from __future__ import annotations

import re
import unicodedata

_WS = re.compile(r"\s+")


def normalize_for_match(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    text = text.replace("\xa0", " ")
    text = _WS.sub(" ", text).strip().lower()
    return text


def verify_quote_in_body(quote: str, body: str) -> bool:
    if not quote:
        return False
    nq = normalize_for_match(quote)
    nb = normalize_for_match(body)
    return len(nq) >= 8 and nq in nb
