import json
import os
import threading
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime

from app_state import state
from system.load_save import load_data
from .site import NewsSiteRegistry
from .site.utils import get_site_semaphore
from system.config import DATA_FILE_AUTHOR_NEWS

_CACHE_PATH = DATA_FILE_AUTHOR_NEWS
CACHE_VERSION = 4

SITE_LABELS = {
    site_cls.site_id: site_cls.display_name
    for site_cls in NewsSiteRegistry.get_all()
}


def get_max_refresh_pages() -> int:
    val = state.get("minedown_setting_author_news_max_pages")
    if val is None or val == "":
        val = load_data().get("author_news_max_pages", 1)
    try:
        return max(1, int(val))
    except Exception:
        return 1


def load_news_cache() -> dict:
    try:
        if os.path.exists(_CACHE_PATH):
            with open(_CACHE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
    except Exception:
        pass
    return {}


def save_news_cache(cache_data: dict) -> None:
    try:
        os.makedirs(os.path.dirname(_CACHE_PATH), exist_ok=True)
        cache_data["cache_version"] = CACHE_VERSION
        with open(_CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(cache_data, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def detect_site(url: str) -> str | None:
    return NewsSiteRegistry.detect_site(url)


def fetch_work_author(url: str, site: str) -> tuple[str | None, str | None]:
    site_cls = NewsSiteRegistry.get(site)
    if site_cls is None:
        return None, None
    sem = get_site_semaphore(site)
    if sem is not None:
        with sem:
            return site_cls.fetch_work_author(url)
    return site_cls.fetch_work_author(url)


def fetch_author_news_list(
    site: str,
    author_id: str,
    author_name: str,
    works: list[str],
    max_pages: int = 1,
) -> list[dict]:
    site_cls = NewsSiteRegistry.get(site)
    if site_cls is None:
        return []
    sem = get_site_semaphore(site)
    if sem is not None:
        with sem:
            items = site_cls.fetch_news_list(author_id, author_name, max_pages=max_pages)
    else:
        items = site_cls.fetch_news_list(author_id, author_name, max_pages=max_pages)

    for item in items:
        item["site"] = site
        item["author_id"] = author_id
        if not item.get("author_name"):
            item["author_name"] = author_name
        item["works"] = list(works)
    return items


def fetch_news_detail(item: dict) -> str:
    if item.get("full_body"):
        return item["full_body"]

    url = item.get("url", "")
    site = item.get("site", "")
    if not url:
        return item.get("preview", "")

    site_cls = NewsSiteRegistry.get(site)
    if site_cls is not None:
        return site_cls.fetch_news_detail(url, item)

    return item.get("preview", "") or "본문을 불러올 수 없습니다."


def collect_all_author_news(
    force_author_refresh: bool = False,
    progress_cb=None,
    item_cb=None,
    cancel_event: threading.Event | None = None,
    target_work: str | None = None,
) -> list[dict]:
    def is_cancelled() -> bool:
        return cancel_event is not None and cancel_event.is_set()

    data = load_data()
    novel_list = data.get("list", {})
    cache = load_news_cache()
    work_authors = cache.get("work_authors", {})
    if not isinstance(work_authors, dict):
        work_authors = {}

    max_pages = get_max_refresh_pages()

    existing_items = cache.get("news_items") if isinstance(cache.get("news_items"), list) else []
    target_author_key = None

    supported_works = []
    for title, entry in novel_list.items():
        if not isinstance(entry, dict):
            continue
        url = entry.get("src", "").strip()
        site = detect_site(url)
        if site is not None:
            supported_works.append((title, url, site))

    if target_work:
        target_entry = novel_list.get(target_work)
        if isinstance(target_entry, dict):
            target_url = target_entry.get("src", "").strip()
            cached_target = work_authors.get(target_url)
            if isinstance(cached_target, dict) and cached_target.get("author_id"):
                target_author_key = (cached_target.get("site") or detect_site(target_url), str(cached_target["author_id"]))
                matched_works = []
                for title, url, site in supported_works:
                    cinfo = work_authors.get(url)
                    if isinstance(cinfo, dict) and (site, str(cinfo.get("author_id"))) == target_author_key:
                        matched_works.append((title, url, site))
                supported_works = matched_works or [(target_work, target_url, detect_site(target_url))]
            else:
                site = detect_site(target_url)
                supported_works = [(target_work, target_url, site)] if site else []
        else:
            supported_works = []

    author_groups: dict[tuple[str, str], dict] = {}
    uncached_works = []

    for title, url, site in supported_works:
        if is_cancelled():
            return []
        cached_info = None if force_author_refresh else work_authors.get(url)
        if isinstance(cached_info, dict) and cached_info.get("author_id"):
            author_id = cached_info["author_id"]
            author_name = cached_info.get("author_name") or author_id
            group_key = (site, str(author_id))
            if group_key not in author_groups:
                author_groups[group_key] = {
                    "site": site,
                    "author_id": str(author_id),
                    "author_name": author_name or str(author_id),
                    "works": [],
                }
            if title not in author_groups[group_key]["works"]:
                author_groups[group_key]["works"].append(title)
        else:
            uncached_works.append((title, url, site))

    all_news: list[dict] = []
    total_steps = len(author_groups) + len(uncached_works)
    done_steps = 0

    if progress_cb and not is_cancelled():
        progress_cb(0, max(1, total_steps), f"0/{total_steps} (0개)")

    author_pool = ThreadPoolExecutor(max_workers=6)
    news_pool = ThreadPoolExecutor(max_workers=6)
    pending: dict = {}

    try:
        for group_key, group in author_groups.items():
            if is_cancelled():
                break
            fut = news_pool.submit(
                fetch_author_news_list,
                group["site"],
                group["author_id"],
                group["author_name"],
                list(group["works"]),
                max_pages,
            )
            pending[fut] = ("news", group_key)

        for title, url, site in uncached_works:
            if is_cancelled():
                break
            fut = author_pool.submit(fetch_work_author, url, site)
            pending[fut] = ("author", title, url, site)

        while pending and not is_cancelled():
            done, _ = wait(pending.keys(), timeout=0.2, return_when=FIRST_COMPLETED)
            if not done:
                continue
            for fut in done:
                meta = pending.pop(fut)
                if is_cancelled():
                    break
                if meta[0] == "author":
                    done_steps += 1
                    _, title, url, site = meta
                    try:
                        author_id, author_name = fut.result()
                    except Exception:
                        author_id, author_name = None, None
                    if author_id:
                        work_authors[url] = {
                            "site": site,
                            "author_id": author_id,
                            "author_name": author_name or author_id,
                        }
                        group_key = (site, str(author_id))
                        if group_key not in author_groups:
                            group = {
                                "site": site,
                                "author_id": str(author_id),
                                "author_name": author_name or str(author_id),
                                "works": [title],
                            }
                            author_groups[group_key] = group
                            total_steps += 1
                            news_fut = news_pool.submit(
                                fetch_author_news_list,
                                group["site"],
                                group["author_id"],
                                group["author_name"],
                                list(group["works"]),
                                max_pages,
                            )
                            pending[news_fut] = ("news", group_key)
                        else:
                            if title not in author_groups[group_key]["works"]:
                                author_groups[group_key]["works"].append(title)
                    if progress_cb and not is_cancelled():
                        progress_cb(
                            done_steps,
                            max(1, total_steps),
                            f"{done_steps}/{total_steps} ({len(all_news)}개)",
                        )
                else:
                    done_steps += 1
                    _, group_key = meta
                    try:
                        items = fut.result()
                    except Exception:
                        items = []
                    if items and not is_cancelled():
                        group_works = list(author_groups[group_key]["works"])
                        for it in items:
                            it["works"] = list(group_works)
                        all_news.extend(items)
                        if item_cb:
                            item_cb(items)
                    if progress_cb and not is_cancelled():
                        progress_cb(
                            done_steps,
                            max(1, total_steps),
                            f"{done_steps}/{total_steps} ({len(all_news)}개)",
                        )
    finally:
        cancelled = is_cancelled()
        author_pool.shutdown(wait=not cancelled, cancel_futures=cancelled)
        news_pool.shutdown(wait=not cancelled, cancel_futures=cancelled)

    if is_cancelled():
        return []

    deduped: dict[str, dict] = {}
    for item in all_news:
        group_key = (item.get("site", ""), str(item.get("author_id", "")))
        if group_key in author_groups:
            item["works"] = list(author_groups[group_key]["works"])
        item_id = item.get("id") or f"{item.get('site')}:{item.get('url')}"
        if item_id not in deduped:
            deduped[item_id] = item

    if target_work:
        if target_author_key is None and author_groups:
            target_author_key = next(iter(author_groups.keys()))
        kept_items = []
        for old_item in existing_items:
            old_key = (old_item.get("site", ""), str(old_item.get("author_id", "")))
            if target_author_key is not None and old_key == target_author_key:
                continue
            if target_author_key is None and target_work in (old_item.get("works") or []):
                continue
            kept_items.append(old_item)
        merged_map = {}
        for it in kept_items:
            iid = it.get("id") or f"{it.get('site')}:{it.get('url')}"
            merged_map[iid] = it
        for iid, it in deduped.items():
            merged_map[iid] = it
        result = list(merged_map.values())
    else:
        result = list(deduped.values())
    result.sort(key=lambda x: x.get("timestamp", 0.0), reverse=True)

    save_news_cache({
        "cache_version": CACHE_VERSION,
        "last_updated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "work_authors": work_authors,
        "news_items": result,
    })

    return result
