import re
from urllib.parse import parse_qs, urljoin, urlparse
import requests
from bs4 import BeautifulSoup

from site_web.down.site.syosetu import SyosetuSite
from .base import BaseNewsSite, register_news_site
from .utils import (
    _DEFAULT_HEADERS,
    _RE_DATE,
    clean_html_text,
    make_preview,
    parse_datetime_to_ts,
    site_get,
)


def _create_session() -> requests.Session:
    s = requests.Session()
    s.headers.update(_DEFAULT_HEADERS)
    s.cookies.update({"over18": "yes"})
    return s


def _find_next_url(soup: BeautifulSoup, current_url: str) -> str | None:
    next_a = (
        soup.select_one("a.c-pager__item--next")
        or soup.select_one('a[rel="next"]')
    )
    if not next_a:
        for a_tag in soup.select('div.c-pager a[href*="p="], a.c-pager__item[href*="p="], a[href*="?p="]'):
            txt = a_tag.get_text(strip=True)
            title_attr = (a_tag.get("title") or "").strip()
            if (
                "次へ" in txt
                or "다음" in txt
                or ">" in txt
                or "次へ" in title_attr
                or "다음" in title_attr
            ):
                next_a = a_tag
                break

    if not next_a:
        cur_q = parse_qs(urlparse(current_url).query)
        try:
            cur_p = int(cur_q.get("p", ["1"])[0])
        except Exception:
            cur_p = 1
        target_p = str(cur_p + 1)
        for a_tag in soup.select('div.c-pager a[href*="p="], a.c-pager__item[href*="p="], a[href*="?p="]'):
            href = a_tag.get("href", "").strip()
            q = parse_qs(urlparse(href).query)
            if q.get("p", [None])[0] == target_p:
                next_a = a_tag
                break

    if next_a and next_a.get("href"):
        cand = urljoin(current_url, next_a["href"].strip())
        if cand != current_url:
            return cand
    return None


@register_news_site
class NarouNewsSite(BaseNewsSite):
    site_id = "narou"
    display_name = "나로우"

    @classmethod
    def match_url(cls, url: str) -> bool:
        return "syosetu.com" in (url or "").lower()

    @classmethod
    def fetch_work_author(cls, url: str) -> tuple[str | None, str | None]:
        ncode = SyosetuSite.parse_clean_code(url)
        is_r18 = "novel18.syosetu.com" in url.lower()
        api_url = (
            "https://api.syosetu.com/novel18api/api/"
            if is_r18
            else "https://api.syosetu.com/novelapi/api/"
        )

        with _create_session() as session:
            try:
                res = site_get(
                    "narou",
                    lambda: session.get(
                        api_url,
                        params={"out": "json", "ncode": ncode, "of": "u-w"},
                        timeout=12,
                    ),
                )
                if res is not None and res.status_code == 200:
                    data = res.json()
                    if isinstance(data, list) and len(data) >= 2:
                        item = data[1]
                        uid = item.get("userid")
                        writer = item.get("writer")
                        if uid:
                            return str(uid).strip(), str(writer or uid).strip()
            except Exception:
                pass

            base_host = "https://novel18.syosetu.com" if is_r18 else "https://ncode.syosetu.com"
            novel_url = f"{base_host}/{ncode}/"
            try:
                res = site_get("narou", lambda: session.get(novel_url, timeout=15))
                if res is not None and res.status_code == 200:
                    soup = BeautifulSoup(res.text, "html.parser")
                    for a_tag in soup.select('a[href*="mypage.syosetu.com/"], a[href*="xmenu.syosetu.com/"]'):
                        href = a_tag.get("href", "")
                        m = re.search(r"/(\d+)/?", href)
                        if m:
                            uid = m.group(1)
                            writer = a_tag.get_text(strip=True) or uid
                            return uid, writer
            except Exception:
                pass

        return None, None

    @classmethod
    def fetch_news_list(cls, author_id: str, author_name: str, max_pages: int = 1) -> list[dict]:
        current_url = f"https://mypage.syosetu.com/mypageblog/list/userid/{author_id}/"
        all_items: list[dict] = []
        seen_keys = set()
        visited_pages = set()

        with _create_session() as session:
            for _ in range(max(1, max_pages)):
                if not current_url or current_url in visited_pages:
                    break
                visited_pages.add(current_url)

                res = site_get("narou", lambda: session.get(current_url, timeout=15))
                if res is None or res.status_code != 200:
                    break

                soup = BeautifulSoup(res.text, "html.parser")
                list_blocks = soup.select(".c-panel__list-item, .c-list-item, .p-blog-list__item")
                for block in list_blocks:
                    title_link = (
                        block.select_one("a.p-blog-list__title")
                        or block.select_one("a.c-list-item__title")
                    )
                    if not title_link:
                        for cand in block.select('a[href*="/mypageblog/view/"]'):
                            if "#blog_comment" not in cand.get("href", ""):
                                title_link = cand
                                break
                    if not title_link:
                        continue

                    href = title_link.get("href", "").strip()
                    m_key = re.search(r"blogkey/(\d+)", href)
                    blogkey = m_key.group(1) if m_key else href
                    if blogkey in seen_keys:
                        continue
                    seen_keys.add(blogkey)

                    title = title_link.get_text(" ", strip=True) or "(제목 없음)"
                    full_url = urljoin("https://mypage.syosetu.com", href)

                    date_el = block.select_one(".p-blog-list__date") or block.find("time")
                    date_raw = ""
                    if date_el:
                        date_raw = date_el.get("datetime") or date_el.get_text(" ", strip=True)
                    else:
                        m_date = _RE_DATE.search(block.get_text(" ", strip=True))
                        if m_date:
                            date_raw = m_date.group(0)

                    detail_el = block.select_one(".p-blog-list__detail, .p-blog-list__lead")
                    preview_raw = detail_el.get_text(" ", strip=True) if detail_el else ""

                    ts, disp_date = parse_datetime_to_ts(date_raw)
                    all_items.append({
                        "id": f"narou:{author_id}:{blogkey}",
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

        return all_items

    @classmethod
    def fetch_news_detail(cls, url: str, item: dict) -> str:
        with _create_session() as session:
            res = site_get("narou", lambda: session.get(url, timeout=15))
            if res is not None and res.status_code == 200:
                soup = BeautifulSoup(res.text, "html.parser")
                body_el = (
                    soup.select_one(".p-blogview")
                    or soup.select_one(".p-blog-view__body")
                    or soup.select_one(".p-blog-detail__body")
                    or soup.select_one(".p-blog__body")
                    or soup.select_one(".c-panel__body")
                    or soup.select_one("#blog_body")
                    or soup.select_one(".blog_body")
                    or soup.select_one("article")
                )
                txt = clean_html_text(body_el)
                if txt:
                    return txt
        return item.get("preview", "") or "본문을 불러올 수 없습니다."
