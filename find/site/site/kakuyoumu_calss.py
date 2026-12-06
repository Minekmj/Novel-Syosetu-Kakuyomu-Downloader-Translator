import json
import re
import urllib.parse
from bs4 import BeautifulSoup
import requests

from ..base import BaseSearchSite, register_search

http_session = requests.Session()

_RE_EP_DIGIT = re.compile(r'(\d+)話')
_RE_KAKU_STATUS_EP = re.compile(r'^(連載中|完結済)[\s・]*(?:(\d+)\s*話)?$')
_RE_KAKU_EP_ONLY = re.compile(r'^(\d+)\s*話$')
_RE_KAKU_STARS = re.compile(r'^★\s*([\d,]+)$')


@register_search
class KakuyomuSearch(BaseSearchSite):
    site_id = 'kakuyomu'
    display_name = '카쿠요무'

    BASE_URL = 'https://kakuyomu.jp/search'

    HEADERS = {
        'User-Agent': (
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
            'AppleWebKit/537.36 (KHTML, like Gecko) '
            'Chrome/120.0.0.0 Safari/537.36'
        ),
        'Accept-Language': 'ja,ko-KR;q=0.9,ko;q=0.8,en-US;q=0.7,en;q=0.6',
    }

    GENRES = {
        '전체': '',
        '이세계 판타지': 'fantasy',
        '현대 판타지': 'action',
        'SF': 'sf',
        '연애': 'love_story',
        '러브코미디': 'romance',
        '현대 드라마': 'drama',
        '호러': 'horror',
        '미스터리': 'mystery',
        '에세이/논픽션': 'nonfiction',
        '역사/시대': 'history',
        '평론/창작론': 'criticism',
        '시/기타': 'others',
        '2차 창작': 'fan_fiction',
    }

    SORT_ORDERS = {
        '인기순': 'popular',
        '주간 랭킹순': 'weekly_ranking',
        '최신 작성순': 'published_at',
        '최신 갱신순': 'last_episode_published_at',
        '글자수 많은 순': 'total_character_count',
    }

    LAST_PUBLISHED_PERIODS = {
        '전체': '',
        '1일 이내': '1days',
        '7일 이내': '7days',
        '1개월 이내': '1months',
        '6개월 이내': '6months',
        '1년 이내': '1years',
    }

    FIRST_PUBLISHED_PERIODS = LAST_PUBLISHED_PERIODS

    SERIAL_STATUSES = {
        '전체': '',
        '연재 중': 'running',
        '완결': 'completed',
    }

    FLAG_INCLUSION_AND_EXLUSION = {
        '잔혹 묘사': 'cruel',
        '폭력 묘사': 'violent',
        '성 묘사': 'sexual',
        '서적 미디어화': 'has_publication',
    }

    @staticmethod
    def _range_param(min_val, max_val):
        min_v = int(min_val or 0)
        max_v = int(max_val or 0)
        if min_v <= 0 and max_v <= 0:
            return None
        left = str(min_v) if min_v > 0 else ''
        right = str(max_v) if max_v > 0 else ''
        return f'{left}-{right}'

    @staticmethod
    def build_search_url(
        query: str = '',
        genre_name: str = '',
        exclude_words: list = None,
        min_chars: int = None,
        max_chars: int = None,
        last_published: str = None,
        first_published: str = None,
        min_start: int = None,
        max_start: int = None,
        min_episodes: int = None,
        max_episodes: int = None,
        serial_status: str = None,
        order: str = 'popular',
        inclusion_flag: list = None,
        exclusion_flag: list = None,
        page: int = 1,
    ) -> str:
        params = []
        if order:
            params.append(('order', order))
        if query:
            params.append(('q', query))
        if exclude_words:
            params.append(('ex_q', ' '.join(exclude_words)))
        if genre_name:
            params.append(('genre_name', genre_name))

        chars_range = KakuyomuSearch._range_param(min_chars, max_chars)
        if chars_range:
            params.append(('total_character_count_range', chars_range))

        if last_published:
            params.append(('last_episode_published_date_range', last_published))
        if first_published:
            params.append(('published_date_range', first_published))

        pt_range = KakuyomuSearch._range_param(min_start, max_start)
        if pt_range:
            params.append(('total_review_point_range', pt_range))

        ep_range = KakuyomuSearch._range_param(min_episodes, max_episodes)
        if ep_range:
            params.append(('total_episode_count_range', ep_range))

        if serial_status:
            params.append(('serial_status', serial_status))
        if inclusion_flag:
            params.append(('inclusion_conditions', ','.join(inclusion_flag)))
        if exclusion_flag:
            for i in exclusion_flag:
                params.append(('exclusion_flag_name', i))

        if page > 1:
            params.append(('page', str(page)))

        query_string = urllib.parse.urlencode(params, quote_via=urllib.parse.quote)
        return f'{KakuyomuSearch.BASE_URL}?{query_string}'

    @classmethod
    def parse_search_results(cls, html_content: str) -> dict:
        soup = BeautifulSoup(html_content, 'html.parser')
        results = []

        empty_msg = soup.find('div', class_=lambda c: c and 'EmptyMessage_body' in c)
        if empty_msg:
            return {'is_last_page': True, 'items': []}

        card_boxes = soup.find_all(
            'div',
            class_=lambda c: c
            and 'NewBox_box__45ont' in c
            and 'NewBox_borderSize-bb-m' in c,
        )

        if not card_boxes:
            card_boxes = soup.find_all(
                'div',
                class_=lambda c: c
                and 'LayoutItem_layoutItem__cl360' in c
                and 'LayoutItem_flex-1__hhrWm' in c,
            )

        processed_work_ids = set()

        for card in card_boxes:
            title_tag = card.find('a', href=lambda h: h and h.startswith('/works/'))
            if not title_tag:
                continue

            href = title_tag.get('href', '')
            parts = [p for p in href.split('/') if p]
            if len(parts) < 2 or parts[0] != 'works':
                continue

            work_id = parts[1]
            if work_id in processed_work_ids:
                continue

            title_text = title_tag.get_text(strip=True)
            if not title_text:
                continue

            stars = '0'
            stars_found = False
            serial_part = ''
            ep_part = ''
            updated_at = ''

            meta_items = card.find_all(
                'li', class_=lambda c: c and 'Meta_metaItemWrapper' in c
            )
            for item in meta_items:
                if item.find('a', href=lambda h: h and ('/episodes/' in h or '/search' in h)):
                    continue
                item_text = item.get_text(strip=True)
                if not item_text:
                    continue
                star_m = _RE_KAKU_STARS.match(item_text)
                if not stars_found and star_m:
                    stars = star_m.group(1)
                    stars_found = True
                    continue
                if not updated_at and (item.find('time') or item_text.endswith('更新')):
                    time_tag = item.find('time')
                    if time_tag:
                        updated_at = time_tag.get_text(strip=True)
                    else:
                        updated_at = item_text.replace('更新', '').strip()
                    continue
                comb_m = _RE_KAKU_STATUS_EP.fullmatch(item_text)
                if comb_m:
                    if not serial_part:
                        serial_part = comb_m.group(1)
                    if not ep_part and comb_m.group(2):
                        ep_part = f'{comb_m.group(2)}話'
                    continue
                ep_m = _RE_KAKU_EP_ONLY.fullmatch(item_text)
                if ep_m and not ep_part:
                    ep_part = f'{ep_m.group(1)}話'

            status_episodes = ' '.join(p for p in (serial_part, ep_part) if p)
            if status_episodes:
                status_episodes = status_episodes.replace('連載中', '연재중').replace('完結済', '완결')
                status_episodes = _RE_EP_DIGIT.sub(r'\1화', status_episodes)

            if updated_at:
                updated_at = updated_at.replace('年', '년 ').replace('月', '월 ').replace('日', '일')

            processed_work_ids.add(work_id)
            results.append({
                'work_id': work_id,
                'title': title_text,
                'url': f'https://kakuyomu.jp/works/{work_id}',
                'stars': stars,
                'status_episodes': status_episodes,
                'updated_at': updated_at,
            })

        return {'is_last_page': len(results) == 0, 'items': results}

    @classmethod
    def fetch_search_results(cls, params):
        url = cls.build_search_url(
            query=params.get('query', ''),
            genre_name=params.get('genre_name', ''),
            exclude_words=params.get('exclude_words', []),
            min_chars=params.get('min_chars'),
            max_chars=params.get('max_chars'),
            last_published=params.get('last_published'),
            first_published=params.get('first_published'),
            min_start=params.get('min_start') if params.get('min_start') is not None else params.get('min_pt'),
            max_start=params.get('max_start') if params.get('max_start') is not None else params.get('max_pt'),
            min_episodes=params.get('min_episodes'),
            max_episodes=params.get('max_episodes'),
            serial_status=params.get('serial_status'),
            order=params.get('order', 'popular'),
            inclusion_flag=params.get('inclusion_flag') or params.get('inclusion_flags'),
            exclusion_flag=params.get('exclusion_flag') or params.get('exclusion_flags'),
            page=params.get('page', 1),
        )

        try:
            res = http_session.get(url, headers=cls.HEADERS, timeout=10)
            res.raise_for_status()
            return cls.parse_search_results(res.text)
        except Exception as e:
            print(f'[카쿠요무 검색 에러] {e}')
            return {'is_last_page': True, 'items': []}

    @classmethod
    def fetch_detail_description(cls, work_url: str) -> str:
        try:
            res = http_session.get(work_url, headers=cls.HEADERS, timeout=10)
            if res.status_code == 200:
                soup = BeautifulSoup(res.text, 'html.parser')
                next_data = soup.find('script', id='__NEXT_DATA__')
                if next_data and next_data.string:
                    data = json.loads(next_data.string)

                    def find_key(obj, target_key):
                        if isinstance(obj, dict):
                            if target_key in obj:
                                return obj[target_key]
                            for v in obj.values():
                                r = find_key(v, target_key)
                                if r:
                                    return r
                        elif isinstance(obj, list):
                            for item in obj:
                                r = find_key(item, target_key)
                                if r:
                                    return r
                        return None

                    intro_text = find_key(data, 'introduction')
                    tags = find_key(data, 'tagLabels') or []
                    lal = ', '.join(tags) if isinstance(tags, (list, tuple)) else str(tags)
                    if intro_text:
                        return str(intro_text).strip() + '\n\n_____1234_____\n' + lal

                return '상세 줄거리를 찾을 수 없습니다.'
            return f'페이지 로드 실패 (HTTP {res.status_code})'
        except Exception as e:
            return f'상세 정보 요청 오류: {e}'