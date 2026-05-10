from __future__ import annotations

import re
from datetime import datetime
from html import unescape
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from ebb_signals.http_util import fetch_text
from ebb_signals.models import RawNotice

BASE = "https://www.gasnom.com/ip/SABINE/"


def _parse_sabine_dt(s: str) -> datetime | None:
    s = s.replace("<br />", " ").replace("<br/>", " ")
    s = unescape(re.sub(r"\s+", " ", s)).strip()
    for fmt in ("%b %d, %Y %I:%M:%S %p", "%Y-%m-%d %H:%M:%S.0"):
        try:
            return datetime.strptime(s, fmt)
        except Exception:
            continue
    return None


def parse_notice_index(html: str, notice_type: int) -> list[dict]:
    soup = BeautifulSoup(html, "lxml")
    rows: list[dict] = []
    for tr in soup.find_all("tr"):
        tds = tr.find_all("td", class_=re.compile(r"^data$"))
        if len(tds) < 6:
            continue
        types_cell = unescape(tds[0].get_text("\n", strip=True))
        posted = _parse_sabine_dt(tds[1].get_text(" ", strip=True))
        eff = _parse_sabine_dt(tds[2].get_text(" ", strip=True))
        end = _parse_sabine_dt(tds[3].get_text(" ", strip=True))
        nid = unescape(tds[4].get_text(" ", strip=True))
        sub_td = tds[5]
        a = sub_td.find("a")
        if not a or "notice_details" not in (a.get("href") or ""):
            continue
        href = urljoin(BASE, a["href"].replace(" ", ""))
        subject = unescape(a.get_text(" ", strip=True))
        rows.append(
            {
                "notice_id": nid,
                "subject": subject,
                "detail_url": href,
                "notice_types": [x.strip() for x in types_cell.split("\n") if x.strip()],
                "posted_at": posted,
                "effective_at": eff,
                "ends_at": end,
                "notice_type": notice_type,
            }
        )
    return rows


def parse_notice_detail(html: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    lines: list[str] = []
    for tr in soup.find_all("tr"):
        tds = tr.find_all("td", class_="data")
        if len(tds) >= 2 and "background-color:rgb(230,230,230)" in tds[0].get("style", ""):
            key = unescape(tds[0].get_text(" ", strip=True))
            val = unescape(tds[1].get_text("\n", strip=True))
            lines.append(f"{key}: {val}")
    body = "\n".join(lines)
    if len(body) < 40:
        body = unescape(soup.get_text("\n", strip=True))
    return body


def fetch_sabine_index(notice_type: int = 1) -> str:
    return fetch_text(f"{BASE}notices.cfm?type={notice_type}")


def fetch_sabine_detail(url: str) -> str:
    return fetch_text(url)


def index_to_raw_notices(html: str, notice_type: int) -> list[RawNotice]:
    out: list[RawNotice] = []
    for row in parse_notice_index(html, notice_type):
        out.append(
            RawNotice(
                notice_id=row["notice_id"],
                source_system="sabine_gasnom",
                source_url=row["detail_url"],
                subject=row["subject"],
                body_text="",
                notice_types=row["notice_types"],
                posted_at=row["posted_at"],
                effective_at=row["effective_at"],
                ends_at=row["ends_at"],
            )
        )
    return out


def hydrate_detail(notice: RawNotice, detail_html: str) -> RawNotice:
    body = parse_notice_detail(detail_html)
    return RawNotice(
        notice_id=notice.notice_id,
        source_system=notice.source_system,
        source_url=notice.source_url,
        subject=notice.subject,
        body_text=body,
        notice_types=notice.notice_types,
        posted_at=notice.posted_at,
        effective_at=notice.effective_at,
        ends_at=notice.ends_at,
    )
