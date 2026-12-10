class BaseNewsSite:
    site_id = ""
    display_name = ""

    @classmethod
    def match_url(cls, url: str) -> bool:
        return False

    @classmethod
    def fetch_work_author(cls, url: str) -> tuple[str | None, str | None]:
        raise NotImplementedError

    @classmethod
    def fetch_news_list(cls, author_id: str, author_name: str, max_pages: int = 1) -> list[dict]:
        raise NotImplementedError

    @classmethod
    def fetch_news_detail(cls, url: str, item: dict) -> str:
        raise NotImplementedError


class NewsSiteRegistry:
    _registry: dict[str, type[BaseNewsSite]] = {}

    @classmethod
    def register(cls, site_class):
        site_id = site_class.site_id or site_class.__name__
        cls._registry[site_id] = site_class
        return site_class

    @classmethod
    def get(cls, site_id: str):
        return cls._registry.get(site_id)

    @classmethod
    def get_all(cls):
        return list(cls._registry.values())

    @classmethod
    def get_dict(cls):
        return dict(cls._registry)

    @classmethod
    def detect_site(cls, url: str) -> str | None:
        if not url:
            return None
        for site_id, site_cls in cls._registry.items():
            if site_cls.match_url(url):
                return site_id
        return None


def register_news_site(cls):
    return NewsSiteRegistry.register(cls)
