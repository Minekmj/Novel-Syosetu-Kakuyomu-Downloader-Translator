import json
import re
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup

from site_web.down.site.kakuyomu import KakuyomuSite
from .base import BaseNewsSite, register_news_site
from .utils import (
    _DEFAULT_HEADERS,
    clean_html_text,
    make_preview,
    parse_datetime_to_ts,
    site_get,
)


def _create_session() -> requests.Session:
    s = requests.Session()
    s.headers.update(_DEFAULT_HEADERS)
    return s


def _find_next_url(soup: BeautifulSoup, user_name: str, current_url: str) -> str | None:
    pager_a = (
        soup.select_one("p.widget-pagerOlder a")
        or soup.select_one('a[rel="next"]')
    )
    if pager_a and pager_a.get("href"):
        cand = urljoin(current_url, pager_a["href"].strip())
        if cand != current_url:
            return cand

    for a_tag in soup.select(f'a[href*="/users/{user_name}/news?"]'):
        href = a_tag.get("href", "").strip()
        if any(k in href for k in ("before=", "page=", "cursor=")):
            cand = urljoin(current_url, href)
            if cand != current_url:
                return cand

    next_data = soup.find("script", id="__NEXT_DATA__")
    if next_data and next_data.string:
        try:
            raw_json = next_data.string
            m = re.search(r'"hasNextPage":true,"endCursor":"([^"]+)"', raw_json)
            if m:
                cursor = m.group(1)
                cand = f"https://kakuyomu.jp/users/{user_name}/news?before={cursor}"
                if cand != current_url:
                    return cand
        except Exception:
            pass
    return None


@register_news_site
class KakuyomuNewsSite(BaseNewsSite):
    site_id = "kakuyomu"
    display_name = "카쿠요무"

    @classmethod
    def match_url(cls, url: str) -> bool:
        return "kakuyomu.jp" in (url or "").lower()

    @classmethod
    def fetch_work_author(cls, url: str) -> tuple[str | None, str | None]:
        novel_code = KakuyomuSite.parse_clean_code(url)
        work_url = f"https://kakuyomu.jp/works/{novel_code}"
        with _create_session() as session:
            session.headers.update({"Referer": work_url})
            res = site_get("kakuyomu", lambda: session.get(work_url, timeout=15))
            if res is None or res.status_code != 200:
                return None, None
            soup = BeautifulSoup(res.text, "html.parser")

            next_data = soup.find("script", id="__NEXT_DATA__")
            if next_data and next_data.string:
                try:
                    data = json.loads(next_data.string)
                    apollo = data.get("props", {}).get("pageProps", {}).get("__APOLLO_STATE__", {})
                    work_obj = apollo.get(f"Work:{novel_code}") or {}
                    author_ref = (work_obj.get("author") or {}).get("__ref")
                    if author_ref and author_ref in apollo:
                        user_obj = apollo[author_ref]
                        uname = user_obj.get("name")
                        dname = user_obj.get("activityName") or uname
                        if uname:
                            return str(uname).strip(), str(dname).strip()

                    for key, val in apollo.items():
                        if isinstance(val, dict) and (
                            key.startswith("UserAccount:") or val.get("__typename") == "UserAccount"
                        ):
                            uname = val.get("name")
                            dname = val.get("activityName") or uname
                            if uname:
                                return str(uname).strip(), str(dname).strip()
                except Exception:
                    pass

            for a_tag in soup.select('a[href^="/users/"]'):
                href = a_tag.get("href", "")
                m = re.match(r"^/users/([^/?#]+)$", href.strip())
                if m:
                    uname = m.group(1).strip()
                    dname = a_tag.get_text(strip=True) or uname
                    return uname, dname

        return None, None

    @classmethod
    def fetch_news_list(cls, author_id: str, author_name: str, max_pages: int = 1) -> list[dict]:
        current_url = f"https://kakuyomu.jp/users/{author_id}/news"
        all_items: list[dict] = []
        seen_urls = set()
        visited_pages = set()

        with _create_session() as session:
            for _ in range(max(1, max_pages)):
                if not current_url or current_url in visited_pages:
                    break
                visited_pages.add(current_url)

                session.headers.update({"Referer": f"https://kakuyomu.jp/users/{author_id}"})
                res = site_get("kakuyomu", lambda: session.get(current_url, timeout=15))
                if res is None or res.status_code != 200:
                    break

                soup = BeautifulSoup(res.text, "html.parser")
                page_items: list[dict] = []

                entry_nodes = soup.select('li[class*="UserNewsEntryItem_userNewsEntryItem"]')
                if not entry_nodes:
                    entry_nodes = [
                        li for li in soup.find_all("li")
                        if li.select_one('a[href*="/news/"]')
                    ]

                for li in entry_nodes:
                    a_tag = None
                    for cand in li.select('a[href*="/news/"]'):
                        href = cand.get("href", "").strip()
                        if "#comment" in href:
                            continue
                        if re.search(r"/news/\d+", href):
                            a_tag = cand
                            break
                    if not a_tag:
                        continue

                    full_url = urljoin("https://kakuyomu.jp", a_tag.get("href", "").strip())
                    if full_url in seen_urls:
                        continue
                    seen_urls.add(full_url)

                    heading = a_tag.find(["h3", "h2", "h4"]) or li.find(["h3", "h2", "h4"])
                    title = (heading.get_text(" ", strip=True) if heading else a_tag.get_text(" ", strip=True)) or "(제목 없음)"

                    body_el = (
                        li.select_one('span[class*="TruncateMultipleLines"]')
                        or li.select_one('div[class*="UserNewsEntryItem_body"]')
                    )
                    full_body = body_el.get_text("\n", strip=False).strip() if body_el else ""
                    preview = make_preview(full_body)

                    date_raw = ""
                    time_tag = li.find("time")
                    if time_tag:
                        date_raw = time_tag.get("datetime") or time_tag.get_text(strip=True)

                    ts, disp_date = parse_datetime_to_ts(date_raw)
                    page_items.append({
                        "id": f"kakuyomu:{full_url}",
                        "author_name": author_name,
                        "title": title,
                        "preview": preview,
                        "full_body": full_body,
                        "date_str": disp_date or date_raw,
                        "timestamp": ts,
                        "url": full_url,
                    })

                if not page_items:
                    next_data = soup.find("script", id="__NEXT_DATA__")
                    if next_data and next_data.string:
                        try:
                            data = json.loads(next_data.string)
                            apollo = data.get("props", {}).get("pageProps", {}).get("__APOLLO_STATE__", {})
                            for key, val in apollo.items():
                                if not isinstance(val, dict):
                                    continue
                                if not (key.startswith("NewsEntry:") or val.get("__typename") == "NewsEntry"):
                                    continue
                                nid = str(val.get("id") or "").strip()
                                if not nid:
                                    continue
                                full_url = f"https://kakuyomu.jp/users/{author_id}/news/{nid}"
                                if full_url in seen_urls:
                                    continue
                                seen_urls.add(full_url)
                                title = str(val.get("title") or "").strip() or "(제목 없음)"
                                body = str(val.get("body") or "").strip()
                                pub_at = str(val.get("publishedAt") or val.get("editedAt") or "").strip()
                                ts, disp_date = parse_datetime_to_ts(pub_at)
                                page_items.append({
                                    "id": f"kakuyomu:{full_url}",
                                    "author_name": author_name,
                                    "title": title,
                                    "preview": make_preview(body),
                                    "full_body": body,
                                    "date_str": disp_date or pub_at,
                                    "timestamp": ts,
                                    "url": full_url,
                                })
                        except Exception:
                            pass

                all_items.extend(page_items)
                next_url = _find_next_url(soup, author_id, current_url)
                if not next_url:
                    break
                current_url = next_url

        return all_items

    @classmethod
    def fetch_news_detail(cls, url: str, item: dict) -> str:
        with _create_session() as session:
            res = site_get("kakuyomu", lambda: session.get(url, timeout=15))
            if res is not None and res.status_code == 200:
                soup = BeautifulSoup(res.text, "html.parser")
                body_el = (
                    soup.select_one('div[class*="NewsEntry_body"]')
                    or soup.select_one('div[class*="UserNewsEntryItem_body"]')
                    or soup.select_one('span[class*="TruncateMultipleLines"]')
                    or soup.select_one("#newsEntry .js-news-body")
                    or soup.select_one("#newsEntry main")
                    or soup.select_one("article")
                    or soup.select_one("main")
                )
                txt = clean_html_text(body_el)
                if txt:
                    return txt
                next_data = soup.find("script", id="__NEXT_DATA__")
                if next_data and next_data.string:
                    try:
                        data = json.loads(next_data.string)
                        apollo = data.get("props", {}).get("pageProps", {}).get("__APOLLO_STATE__", {})
                        for key, val in apollo.items():
                            if isinstance(val, dict) and (
                                key.startswith("NewsEntry:") or val.get("__typename") == "NewsEntry"
                            ) and val.get("body"):
                                return str(val["body"]).strip()
                    except Exception:
                        pass
        return item.get("preview", "") or "본문을 불러올 수 없습니다."
