from .base import BaseNewsSite, NewsSiteRegistry, register_news_site
from .kakuyomu import KakuyomuNewsSite
from .narou import NarouNewsSite
from .hameln import HamelnNewsSite

__all__ = [
    "BaseNewsSite",
    "NewsSiteRegistry",
    "register_news_site",
    "KakuyomuNewsSite",
    "NarouNewsSite",
    "HamelnNewsSite",
]
