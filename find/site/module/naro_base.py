from datetime import datetime, timedelta
import requests
from ..base import BaseSearchSite

http_session = requests.Session()


class SyosetuApiSearchBase(BaseSearchSite):
    API_URL = 'https://api.syosetu.com/novelapi/api/'
    BASE_NOVEL_URL = 'https://ncode.syosetu.com/'
    NOCGENRE = None

    HEADERS = {
        'User-Agent': (
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
            'AppleWebKit/537.36 (KHTML, like Gecko) '
            'Chrome/120.0.0.0 Safari/537.36'
        )
    }

    GENRES = {}

    SORT_ORDERS = {
        '포인트순': 'hyoka',
        '주간 포인트순': 'weeklypoint',
        '월간 포인트순': 'monthlypoint',
        '분기 포인트순': 'quarterpoint',
        '연간 포인트순': 'yearlypoint',
        '신작순': 'new',
        '최신 갱신순': 'weekly',
        '글자수순': 'length',
    }

    SERIAL_STATUSES = {
        '전체': '',
        '단편': 't',
        '연재': 're',
        '연재중': 'r',
        '완결': 'er',
    }

    LAST_PUBLISHED_PERIODS = {
        '전체': None,
        '1일 이내': 1,
        '1주일 이내': 7,
        '1개월 이내': 30,
        '3개월 이내': 90,
        '반년 이내': 180,
        '1년 이내': 365,
    }

    FIRST_PUBLISHED_PERIODS = LAST_PUBLISHED_PERIODS

    FLAG_INCLUSION_AND_EXLUSION = {
        '잔인한 묘사': 'zankoku',
        'BL': 'bl',
        'GL': 'gl',
        '이세계 환생': 'tensei',
        '이세계 전이': 'tenni',
        '장기 연재 중단': 'stop',
    }

    FIND_AREA = {
        '작품 제목': 'title',
        '줄거리': 'ex',
        '키워드': 'keyword',
        '저자 이름': 'wname',
    }

    @classmethod
    def fetch_search_results(cls, params):
        page = max(1, int(params.get('page', 1)))

        payload = {
            'out': 'json',
            'lim': 20,
            'st': (page - 1) * 20 + 1,
            'word': params.get('query', ''),
            'order': params.get('order', 'hyoka'),
        }

        if cls.NOCGENRE is not None:
            payload['nocgenre'] = cls.NOCGENRE

        exclude_words = params.get('exclude_words', [])
        if exclude_words:
            payload['notword'] = ' '.join(
                str(word).strip() for word in exclude_words if str(word).strip()
            )

        genre_val = params.get('genre_val')
        if genre_val and int(genre_val) != 0:
            payload['genre'] = int(genre_val)

        min_chars = int(params.get('min_chars') or 0)
        if min_chars > 0:
            payload['minlen'] = min_chars

        max_chars = int(params.get('max_chars') or 0)
        if max_chars > 0:
            payload['maxlen'] = max_chars

        min_pt = int(params.get('min_pt') or 0)
        if min_pt > 0:
            payload['min_globalpoint'] = min_pt

        max_pt = int(params.get('max_pt') or 0)
        if max_pt > 0:
            payload['max_globalpoint'] = max_pt

        min_episodes = int(params.get('min_episodes') or 0)
        max_episodes = int(params.get('max_episodes') or 0)

        serial_status = params.get('serial_status')
        if serial_status:
            payload['type'] = serial_status

        today = datetime.now()
        period_key = params.get('last_published')
        days = cls.LAST_PUBLISHED_PERIODS.get(
            period_key, period_key if isinstance(period_key, int) else None
        )
        if days:
            start_date = today - timedelta(days=days)
            payload['minlastup'] = start_date.strftime('%Y/%m/%d')
            payload['maxlastup'] = today.strftime('%Y/%m/%d')

        first_pub_key = params.get('first_published')
        first_days = cls.FIRST_PUBLISHED_PERIODS.get(
            first_pub_key, first_pub_key if isinstance(first_pub_key, int) else None
        )
        if first_days:
            first_start = today - timedelta(days=first_days)
            payload['minfirstup'] = first_start.strftime('%Y/%m/%d')
            payload['maxfirstup'] = today.strftime('%Y/%m/%d')
        elif isinstance(first_pub_key, str) and first_pub_key.strip():
            payload['minfirstup'] = first_pub_key.strip().replace('-', '/')

        inclusion_flags = params.get('inclusion_flags', [])
        if inclusion_flags:
            for i in inclusion_flags:
                payload['is' + i] = 1

        exlusion_flags = params.get('exlusion_flags', []) or params.get('exclusion_flags', [])
        if exlusion_flags:
            for i in exlusion_flags:
                payload['not' + i if i != 'stop' else 'stop'] = 1

        find_areas = params.get('find_areas', [])
        if find_areas:
            for i in find_areas:
                payload[i] = 1

        try:
            res = http_session.get(
                cls.API_URL,
                params=payload,
                headers=cls.HEADERS,
                timeout=10,
            )
            res.raise_for_status()
            data = res.json()

            if not data:
                return {'is_last_page': True, 'items': []}

            all_count = data[0].get('allcount', 0)
            items = []

            for item in data[1:]:
                ep_cnt = int(item.get('general_all_no', 0) or 0)
                if min_episodes > 0 and ep_cnt < min_episodes:
                    continue
                if max_episodes > 0 and ep_cnt > max_episodes:
                    continue

                pt_val = int(item.get('global_point', 0) or 0)
                if max_pt > 0 and pt_val > max_pt:
                    continue

                ncode = item.get('ncode', '').lower()
                keywords_str = item.get('keyword', '')
                keywords_list = [
                    keyword.strip()
                    for keyword in keywords_str.split()
                    if keyword.strip()
                ]

                end_value = item.get('end', 1)
                status = '연재중' if end_value == 1 else '완결'

                items.append({
                    'title': item.get('title', ''),
                    'url': f'{cls.BASE_NOVEL_URL}{ncode}/',
                    'stars': pt_val,
                    'status_episodes': f'총 {ep_cnt}화 ({status})',
                    'updated_at': item.get('general_lastup', '')[:10],
                    'ncode': ncode,
                    'story': item.get('story', '') + '_____1234_____' + ', '.join(keywords_list),
                    'keywords': keywords_list,
                })

            is_last_page = page * 20 >= all_count
            return {'is_last_page': is_last_page, 'items': items}

        except Exception as e:
            print(f'[{cls.display_name or cls.__name__} API 요청 에러] {e}')
            return {'is_last_page': True, 'items': []}

    @classmethod
    def fetch_detail_description(cls, work_url):
        return work_url