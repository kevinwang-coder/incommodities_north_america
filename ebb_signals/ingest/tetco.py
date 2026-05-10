from __future__ import annotations

import re
from datetime import datetime
from html import unescape
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from ebb_signals.http_util import fetch_text
from ebb_signals.models import RawNotice

BASE = "https://infopost.enbridge.com/infopost/"


def _parse_dt(mmddyyyy: str, time_part: str | None) -> datetime | None:
    try:
        mp = mmddyyyy.strip().split("/")
        if len(mp) != 3:
            return None
        m, d, y = int(mp[0]), int(mp[1]), int(mp[2])
        if not time_part:
            return datetime(y, m, d)
        tp = time_part.strip().upper()
        # e.g. 03:05:00 PM
        dt = datetime.strptime(f"{y}-{m:02d}-{d:02d} {tp}", "%Y-%m-%d %I:%M:%S %p")
        return dt
    except Exception:
        return None


def _cells_subject_and_link(tr) -> tuple[list[str], str, str | None]:
    tds = tr.find_all("td")
    if len(tds) < 6:
        return [], "", None
    ntype = unescape(tds[0].get_text(" ", strip=True))
    posted = unescape(tds[1].get_text(" ", strip=True))
    eff = unescape(tds[2].get_text(" ", strip=True))
    end = unescape(tds[3].get_text(" ", strip=True))
    nid = unescape(tds[4].get_text(" ", strip=True))
    a = tds[5].find("a")
    subject = unescape(a.get_text(" ", strip=True)) if a else ""
    href = a.get("href") if a else None
    return [ntype, posted, eff, end, nid, subject], subject, href


def _parse_list_datetime(s: str) -> tuple[datetime | None, datetime | None]:
    # "04/27/2026 03:05:00 PM" possibly split
    s = s.replace("\n", " ")
    m = re.search(
        r"(\d{2}/\d{2}/\d{4})\s+(\d{1,2}:\d{2}:\d{2}\s+[AP]M)",
        s,
        re.I,
    )
    if not m:
        return None, None
    return _parse_dt(m.group(1), m.group(2)), None


def parse_notice_list(html: str, list_type: str, pipe: str = "TE") -> list[dict]:
    soup = BeautifulSoup(html, "lxml")
    rows: list[dict] = []
    for tr in soup.find_all("tr"):
        tds = tr.find_all("td")
        if len(tds) < 6:
            continue
        cells, subject, href = _cells_subject_and_link(tr)
        if not href or "NoticeListDetail" not in href:
            continue
        nid = cells[4]
        url = urljoin(BASE, href.replace(" ", ""))
        posted_raw = cells[1]
        eff_raw = cells[2]
        end_raw = cells[3]
        posted, _ = _parse_list_datetime(posted_raw)
        effective, _ = _parse_list_datetime(eff_raw)
        ends, _ = _parse_list_datetime(end_raw)
        rows.append(
            {
                "notice_id": nid,
                "subject": subject,
                "detail_url": url,
                "notice_type": cells[0],
                "posted_at": posted,
                "effective_at": effective,
                "ends_at": ends,
                "list_type": list_type,
                "pipe": pipe,
            }
        )
    return rows


def parse_notice_detail(html: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    bulletin = soup.find("div", id="bulletin")
    if bulletin:
        return unescape(bulletin.get_text("\n", strip=True))
    return unescape(soup.get_text("\n", strip=True))


def fetch_tetco_index(list_type: str, pipe: str = "TE") -> str:
    url = f"{BASE}noticesList.asp?pipe={pipe}&type={list_type}"
    return fetch_text(url)


def fetch_tetco_detail(detail_url: str) -> str:
    return fetch_text(detail_url)


def index_to_raw_notices(html: str, list_type: str) -> list[RawNotice]:
    out: list[RawNotice] = []
    for row in parse_notice_list(html, list_type):
        out.append(
            RawNotice(
                notice_id=row["notice_id"],
                source_system="tetco_enbridge",
                source_url=row["detail_url"],
                subject=row["subject"],
                body_text="",
                notice_types=[row["notice_type"]],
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
