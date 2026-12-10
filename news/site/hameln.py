import re
from urllib.parse import urljoin
from bs4 import BeautifulSoup

from site_web.down.site.hameln import HamelnSite
from .base import BaseNewsSite, register_news_site
from .utils import (
    _RE_DATE,
    clean_html_text,
    make_preview,
    parse_datetime_to_ts,
    site_get,
)


def _find_next_url(soup: BeautifulSoup, current_url: str) -> str | None:
    paging_div = soup.select_one("div.paging")
    if not paging_div:
        return None
    next_a = paging_div.select_one('a[rel="next"]')
    if not next_a:
        for a_tag in paging_div.select("a"):
            txt = a_tag.get_text(strip=True)
            if "NEXT" in txt or "次へ" in txt:
                next_a = a_tag
                break
    if next_a and next_a.get("href"):
        cand = urljoin(current_url, next_a["href"].strip())
        if cand != current_url:
            return cand
    return None


@register_news_site
class HamelnNewsSite(BaseNewsSite):
    site_id = "hameln"
    display_name = "하멜른"

    @classmethod
    def match_url(cls, url: str) -> bool:
        return "syosetu.org" in (url or "").lower()

    @classmethod
    def fetch_work_author(cls, url: str) -> tuple[str | None, str | None]:
        hameln = HamelnSite()
        nid, is_r18 = hameln.parse_novel_code(url)
        hameln.is_r18 = is_r18
        base_url = "https://h.syosetu.org" if is_r18 else "https://syosetu.org"
        novel_url = f"{base_url}/novel/{nid}/"

        session = hameln.create_session()
        try:
            res = site_get("hameln", lambda: hameln.http_get(novel_url, session=session, is_r18=is_r18, timeout=15))
            if res is None or res.status_code != 200:
                return None, None
            soup = BeautifulSoup(res.text, "html.parser")
            for a_tag in soup.select('a[href*="/user/"], a[href*="uid="]'):
                href = a_tag.get("href", "")
                m = re.search(r"(?:/user/|uid=)(\d+)", href)
                if m:
                    uid = m.group(1)
                    author_name = a_tag.get_text(strip=True) or uid
                    return uid, author_name
        except Exception:
            pass
        finally:
            session.close()

        return None, None

    @classmethod
    def fetch_news_list(cls, author_id: str, author_name: str, max_pages: int = 1) -> list[dict]:
        current_url = f"https://syosetu.org/?mode=kappo_view_list&uid={author_id}"
        all_items: list[dict] = []
        seen_urls = set()
        visited_pages = set()

        hameln = HamelnSite()
        session = hameln.create_session()
        try:
            for _ in range(max(1, max_pages)):
                if not current_url or current_url in visited_pages:
                    break
                visited_pages.add(current_url)

                res = site_get("hameln", lambda: hameln.http_get(current_url, session=session, is_r18=False, timeout=15))
                if res is None or res.status_code != 200:
                    break

                soup = BeautifulSoup(res.text, "html.parser")
                sections = soup.select("div.section3")
                for sec in sections:
                    h3 = sec.find("h3")
                    a_tag = (h3.select_one('a[href*="mode=kappo_view"]') if h3 else None) or sec.select_one('a[href*="mode=kappo_view"]')
                    if not a_tag:
                        continue
                    href = a_tag.get("href", "").strip()
                    if "kappo_view_list" in href:
                        continue
                    full_url = urljoin("https://syosetu.org/", href)
                    if full_url in seen_urls:
                        continue
                    seen_urls.add(full_url)

                    r18_span = h3.select_one("span.alert_color") if h3 else None
                    prefix = f"{r18_span.get_text(strip=True)} " if r18_span else ""
                    title = prefix + (a_tag.get_text(" ", strip=True) or "(제목 없음)")

                    p_tags = sec.find_all("p")
                    preview_raw = ""
                    date_raw = ""
                    for p in p_tags:
                        p_txt = p.get_text(" ", strip=True)
                        m_date = _RE_DATE.search(p_txt)
                        if m_date and ("日時" in p_txt or "일시" in p_txt or "コメント" in p_txt or "댓글" in p_txt or "すべて読む" in p_txt or "모두 읽기" in p_txt):
                            date_raw = m_date.group(0)
                        elif not preview_raw:
                            preview_raw = p_txt

                    ts, disp_date = parse_datetime_to_ts(date_raw)
                    all_items.append({
                        "id": f"hameln:{author_id}:{full_url}",
                        "author_name": author_name,
                        "title": title,
                        "preview": make_preview(preview_raw),
                        "full_body": "",
                        "date_str": disp_date or date_raw,
                        "timestamp": ts,
                        "url": full_url,
                    })

                next_url = _find_next_url(soup, current_url)
                if not next_url:
                    break
                current_url = next_url
        except Exception:
            pass
        finally:
            session.close()

        return all_items

    @classmethod
    def fetch_news_detail(cls, url: str, item: dict) -> str:
        hameln = HamelnSite()
        is_r18 = "h.syosetu.org" in url.lower()
        hameln.is_r18 = is_r18
        session = hameln.create_session()
        try:
            res = site_get("hameln", lambda: hameln.http_get(url, session=session, is_r18=is_r18, timeout=15))
            if res is not None and res.status_code == 200:
                soup = BeautifulSoup(res.text, "html.parser")
                body_el = (
                    soup.select_one("#honbun")
                    or soup.select_one("div.section3")
                    or soup.select_one(".ss")
                    or soup.select_one("div.section.normal")
                )
                txt = clean_html_text(body_el)
                if txt:
                    return txt
        finally:
            session.close()
        return item.get("preview", "") or "본문을 불러올 수 없습니다."
