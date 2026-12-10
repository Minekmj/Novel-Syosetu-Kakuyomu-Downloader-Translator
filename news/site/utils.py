import random
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from bs4 import BeautifulSoup, Comment, NavigableString

_DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ja,ko-KR;q=0.9,ko;q=0.8,en-US;q=0.7,en;q=0.6",
}

_JST = timezone(timedelta(hours=9))

_RE_DATE = re.compile(
    r"(\d{4})\s*[年년/.-]\s*(\d{1,2})\s*[月월/.-]\s*(\d{1,2})\s*[日일]?"
    r"(?:\s*\([^)]*\))?"
    r"(?:\s*(\d{1,2}):(\d{2})(?::(\d{2}))?)?"
)

_SITE_SEMAPHORES = {
    "kakuyomu": threading.Semaphore(2),
    "narou": threading.Semaphore(2),
    "hameln": threading.Semaphore(2),
}
_SITE_RATE_LOCKS = {
    "kakuyomu": threading.Lock(),
    "narou": threading.Lock(),
    "hameln": threading.Lock(),
}
_SITE_LAST_REQ = {
    "kakuyomu": 0.0,
    "narou": 0.0,
    "hameln": 0.0,
}


def wait_site_rate_limit(site: str, min_interval: float = 0.45) -> None:
    lock = _SITE_RATE_LOCKS.get(site)
    if lock is None:
        return
    with lock:
        now = time.monotonic()
        elapsed = now - _SITE_LAST_REQ.get(site, 0.0)
        wait_sec = min_interval - elapsed
        if wait_sec > 0:
            time.sleep(wait_sec + random.uniform(0.05, 0.18))
        else:
            time.sleep(random.uniform(0.03, 0.10))
        _SITE_LAST_REQ[site] = time.monotonic()


def site_get(site: str, getter, max_retries: int = 2):
    for attempt in range(max_retries + 1):
        wait_site_rate_limit(site)
        try:
            res = getter()
            if res is not None and res.status_code in (429, 503) and attempt < max_retries:
                time.sleep(1.5 * (attempt + 1) + random.uniform(0.1, 0.4))
                continue
            return res
        except Exception:
            if attempt >= max_retries:
                raise
            time.sleep(1.2 * (attempt + 1))
    return None


def get_site_semaphore(site: str):
    return _SITE_SEMAPHORES.get(site)


def parse_datetime_to_ts(date_str: str) -> tuple[float, str]:
    if not date_str:
        return 0.0, ""
    raw = date_str.strip()

    try:
        iso_candidate = raw.replace("Z", "+00:00")
        dt = datetime.fromisoformat(iso_candidate)
        if dt.tzinfo is not None:
            dt = dt.astimezone(_JST).replace(tzinfo=None)
        return dt.timestamp(), dt.strftime("%Y-%m-%d %H:%M")
    except Exception:
        pass

    m = _RE_DATE.search(raw)
    if m:
        year = int(m.group(1))
        month = int(m.group(2))
        day = int(m.group(3))
        hour = int(m.group(4) or 0)
        minute = int(m.group(5) or 0)
        second = int(m.group(6) or 0)
        try:
            dt = datetime(year, month, day, hour, minute, second)
            disp = dt.strftime("%Y-%m-%d %H:%M") if m.group(4) is not None else dt.strftime("%Y-%m-%d")
            return dt.timestamp(), disp
        except Exception:
            pass

    return 0.0, raw


def clean_html_text(element) -> str:
    if element is None:
        return ""
    frag = BeautifulSoup(str(element), "html.parser")
    for comment in frag.find_all(string=lambda s: isinstance(s, Comment)):
        comment.extract()
    for junk in frag.select("script, style, .p-blogview__info"):
        junk.decompose()
    for hidden in frag.find_all(style=re.compile(r"display\s*:\s*none", re.I)):
        hidden.decompose()

    has_br = bool(frag.find(["br", "br/"]))
    if has_br:
        for node in list(frag.descendants):
            if isinstance(node, NavigableString) and not isinstance(node, Comment) and node.parent and node.parent.name not in ("pre", "code"):
                cleaned = str(node).replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
                node.replace_with(cleaned)

    for br in frag.find_all(["br", "br/"]):
        br.replace_with("\n")

    for block in frag.find_all(["p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6"]):
        block.append("\n")

    text = frag.get_text("", strip=False)
    lines = [line.strip() for line in text.splitlines()]
    cleaned_lines = []
    prev_empty = False
    for line in lines:
        if not line:
            if not prev_empty:
                cleaned_lines.append("")
            prev_empty = True
        else:
            cleaned_lines.append(line)
            prev_empty = False
    return "\n".join(cleaned_lines).strip()


def make_preview(text: str, max_chars: int = 140) -> str:
    if not text:
        return ""
    compact = re.sub(r"\s+", " ", text).strip()
    if len(compact) <= max_chars:
        return compact
    return compact[: max_chars - 1].rstrip() + "…"
