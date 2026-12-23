import ast
import asyncio
from collections import Counter
import re
from typing import Optional

from ai import AiRoute, AiTarget
from trans.prompt_sanitizer import get_safety_settings
from glossary.glossary import extract_glossary_sample as _extract_glossary_sample
from trans.prom import SYSTEM_PROMPT_EXTRACTION, FILTER_SYSTEM_PROMPT

get_japanese_ratio = None  # 참조용

_COMMON_GLOSSARY_STOPWORDS = {
    "私", "僕", "俺", "彼", "彼女", "君", "お前", "あなた", "貴方", "貴女",
    "貴様", "自分", "みんな", "誰", "何", "どれ", "これ", "それ", "あれ",
    "ここ", "そこ", "あそこ", "どこ", "いつ", "なぜ", "どう", "そう",
    "人", "男", "女", "子", "子供", "大人", "少年", "少女", "青年",
    "父", "母", "兄", "姉", "弟", "妹", "両親", "家族", "友達", "仲間",
    "部屋", "家", "学校", "場所", "空間", "風景", "景色", "手", "目", "口",
    "耳", "顔", "頭", "体", "心", "声", "音", "言葉", "名前", "意味", "理由",
    "方法", "時間", "今日", "明日", "昨日", "今", "昔", "未来", "過去", "現在",
    "最初", "最後", "気持ち", "記憶", "笑顔", "視線", "表情", "空気", "問題",
    "結果", "状況", "関係", "約束", "食事", "飯", "水", "酒", "服", "靴",
    "道", "空", "海", "山", "森", "さん", "ちゃん", "くん", "さま", "様",
    "殿", "たち", "達", "こと", "もの", "ため", "よう", "わけ", "はず",
    "とき", "ところ",
}

_RE_COUNTER_ONLY = re.compile(r"^\d+[人つ個回階分秒時間年月日本枚匹頭冊本円歳番目度]+$")
_RE_SOURCE_FORBIDDEN_CHARS = re.compile(r"[\r\n。、「」『』！？!?]")

_CATEGORY_PRIORITY = {
    "일반": 0,
    "명칭": 1,
    "제도": 2,
    "고유명사": 3,
    "이름": 4,
}


from trans.trans_ai.rate_limiter import AsyncRateLimiter as _SharedRateLimiter


class AsyncRateLimiter(_SharedRateLimiter):
    def __init__(self, rpm: float, burst: int = 1):
        super().__init__(max(1, int(rpm)) if rpm else 1, burst=max(1, int(burst)))


def _get_route(model: Optional[str] = None, ai_target: Optional[int] = None):
    if model:
        target = int(ai_target) if ai_target is not None else AiRoute.detect_target(model)
        resolved_model = model
    else:
        target = int(ai_target) if ai_target is not None else AiRoute.DEFAULT_TARGET
        resolved_model = AiRoute.get_default_model(target)

    try:
        from trans.trans_ai import config as trans_config
        route = trans_config.ai_route
    except Exception:
        route = AiRoute(ai_target=target)

    return route, target, resolved_model


def _split_glossary_text(text, chunk):
    if not text:
        return []

    try:
        chunk = int(chunk)
    except (TypeError, ValueError):
        chunk = 5000

    chunk = max(100, chunk)
    lines = text.splitlines(keepends=True)
    chunks = []
    current = []
    current_length = 0

    for line in lines:
        line_length = len(line)
        if current and current_length + line_length > chunk:
            chunks.append("".join(current))
            current = []
            current_length = 0

        current.append(line)
        current_length += line_length

        if current_length >= chunk:
            chunks.append("".join(current))
            current = []
            current_length = 0

    if current:
        chunks.append("".join(current))

    return chunks


def _is_kanji_char(code):
    return (
        0x3400 <= code <= 0x4DBF
        or 0x4E00 <= code <= 0x9FFF
        or 0xF900 <= code <= 0xFAFF
    )


def _is_japanese_text(text):
    if not text:
        return False
    for char in text:
        code = ord(char)
        if (
            0x3040 <= code <= 0x309F
            or 0x30A0 <= code <= 0x30FF
            or 0x31F0 <= code <= 0x31FF
            or 0xFF65 <= code <= 0xFF9F
            or _is_kanji_char(code)
        ):
            return True
    return False


def _is_korean_text(text):
    if not text:
        return False
    return any(0xAC00 <= ord(char) <= 0xD7A3 for char in text)


def _has_any_hangul(text):
    if not text:
        return False
    for char in text:
        code = ord(char)
        if (
            0x1100 <= code <= 0x11FF
            or 0x3130 <= code <= 0x318F
            or 0xAC00 <= code <= 0xD7A3
        ):
            return True
    return False


def _has_cjk_or_japanese(text):
    if not text:
        return False
    for char in text:
        code = ord(char)
        if (
            0x2E80 <= code <= 0x2FDF
            or 0x3005 <= code <= 0x3007
            or 0x303B <= code <= 0x30FF
            or 0x3100 <= code <= 0x312F
            or 0x31A0 <= code <= 0x31BF
            or 0x31F0 <= code <= 0x31FF
            or 0x3400 <= code <= 0x4DBF
            or 0x4E00 <= code <= 0x9FFF
            or 0xF900 <= code <= 0xFAFF
            or 0xFF65 <= code <= 0xFF9F
            or 0x20000 <= code <= 0x2CEAF
            or 0x2F800 <= code <= 0x2FA1F
        ):
            return True
    return False


def _is_valid_source_term(source, normalized_chunk=None):
    if not source:
        return False
    if source in _COMMON_GLOSSARY_STOPWORDS:
        return False
    if len(source) == 1 and not _is_kanji_char(ord(source[0])):
        return False
    if _RE_SOURCE_FORBIDDEN_CHARS.search(source):
        return False
    if _RE_COUNTER_ONLY.match(source):
        return False
    if _has_any_hangul(source):
        return False
    if not _is_japanese_text(source):
        return False
    if normalized_chunk is not None:
        normalized_source = re.sub(r"\s+", "", source)
        if not normalized_source or normalized_source not in normalized_chunk:
            return False
    return True


def _is_valid_target_term(source, target):
    if not target:
        return False
    if target == source:
        return False
    if not _is_korean_text(target):
        return False
    if _has_cjk_or_japanese(target):
        return False
    return True


VALID_CATEGORIES = {"이름", "고유명사", "일반", "제도", "명칭"}


def _parse_glossary_response(response_text, log_callback=None, chunk_text=None):
    result = {}
    if not response_text:
        return result

    normalized_chunk = re.sub(r"\s+", "", chunk_text) if chunk_text else None

    text = response_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:python|text)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)

    lines = text.splitlines()

    for line in lines:
        line = line.strip()
        if not line:
            continue

        try:
            value = ast.literal_eval(line)
            if not isinstance(value, tuple) or len(value) != 3:
                continue

            source, target, category = value
            if not isinstance(source, str) or not isinstance(target, str) or not isinstance(category, str):
                continue

            source = source.strip()
            target = target.strip()
            category = category.strip()

            if not source or not target:
                continue

            if category not in VALID_CATEGORIES:
                if "이름" in category or "인명" in category:
                    category = "이름"
                elif "고유" in category:
                    category = "고유명사"
                elif "제도" in category:
                    category = "제도"
                elif "명칭" in category or "호칭" in category:
                    category = "명칭"
                else:
                    category = "일반"

            if not _is_valid_source_term(source, normalized_chunk):
                continue
            if not _is_valid_target_term(source, target):
                continue

            result[source] = (target, category)

        except Exception:
            continue

    return result


def _is_blocked_by_safety(response=None, exception=None) -> bool:
    if exception is not None:
        err_msg = str(exception).lower()
        return "safety" in err_msg or "blocked" in err_msg

    raw = getattr(response, "raw_response", response)
    if raw is not None:
        try:
            if hasattr(raw, "candidates") and raw.candidates:
                finish_reason = getattr(raw.candidates[0], "finish_reason", None)
                if finish_reason and "SAFETY" in str(finish_reason).upper():
                    return True
        except Exception:
            pass

        try:
            _ = getattr(raw, "text", None)
        except Exception as e:
            if "safety" in str(e).lower() or "blocked" in str(e).lower():
                return True

    return False


async def _call_chunk_api_once(
    chunk_text,
    chunk_idx,
    total_chunks,
    rate_limiter: AsyncRateLimiter,
    log_callback=None,
    model=None,
    ai_target=None,
    session_id=None,
    check=None,
    chunk_callback=None,
):
    if check and check():
        return False, None, False
    await rate_limiter.wait()
    if check and check():
        return False, None, False
    route, target, model_name = _get_route(model, ai_target)

    try:
        from trans.trans_ai import config as _tcfg
        cur_key = None if int(target) == int(AiTarget.PLAYGROUND) else _tcfg.get_next_api_key()
    except Exception:
        cur_key = None
    setting = {
        "ai_target": target,
        "api_key": cur_key,
        "model_name": model_name,
        "system_instruction": SYSTEM_PROMPT_EXTRACTION,
        "temperature": 0.1,
        "top_p": 0.8,
        "safety_settings": get_safety_settings(),
        "session_id": session_id,
    }

    try:
        response = await route.send_text(
            message=f"다음 일본어 본문에서 용어집을 추출하십시오.\n\n{chunk_text}",
            setting=setting
        )

        if _is_blocked_by_safety(response=response):
            if log_callback:
                log_callback(f"[용어집 {chunk_idx}/{total_chunks}] 안전 검열에 의해 차단됨 -> 영구 포기")
            return False, None, True

        if not response or not response.text:
            return False, None, False

        parsed = _parse_glossary_response(response.text, log_callback, chunk_text=chunk_text)
        return True, parsed, False

    except Exception as e:
        if _is_blocked_by_safety(exception=e):
            if log_callback:
                log_callback(f"[용어집 {chunk_idx}/{total_chunks}] 검열 예외 감지 ({e}) -> 영구 포기")
            return False, None, True

        if route.is_connection_error(e):
            route.refresh_client(session_id=session_id)
            if log_callback:
                log_callback(f"[용어집 {chunk_idx}/{total_chunks}] 세션 연결 끊김 -> 재연결 완료")

        err_str = str(e)
        if "503" in err_str or "UNAVAILABLE" in err_str.upper() or "429" in err_str or "RATE" in err_str.upper():
            await asyncio.sleep(2.0)
        if log_callback:
            log_callback(f"[용어집 {chunk_idx}/{total_chunks}] 일시 오류: {e} (다른 청크로 순서 양보)")
        return False, None, False


def _parse_filter_keywords(raw_text):
    keywords = set()
    for part in raw_text.replace("\n", ",").split(","):
        item = part.strip()
        if not item:
            continue
        item = re.sub(r"^\d+\.\s*", "", item)
        item = item.lstrip("-•* ").strip().strip("\"'`")
        if ":" in item:
            item = item.split(":", 1)[0].strip()
        if item:
            keywords.add(item)
    return keywords


async def _filter_system_and_terms_async(
    terms_to_check,
    rate_limiter: AsyncRateLimiter,
    log_callback=None,
    model=None,
    ai_target=None,
    session_id=None,
    check=None,
):
    if not terms_to_check or (check and check()):
        return {}

    if log_callback:
        log_callback(f"[2차 검증] {len(terms_to_check)}개 항목 중 당연한 일반 어휘 필터링 시작...")

    items = list(terms_to_check.items())
    batch_size = 80
    remove_keywords = set()

    for start in range(0, len(items), batch_size):
        if check and check():
            break
        batch = items[start:start + batch_size]
        terms_list_str = "\n".join([f"{k}: {v}" for k, v in batch])

        await rate_limiter.wait()
        if check and check():
            break
        route, target, model_name = _get_route(model, ai_target)

        try:
            from trans.trans_ai import config as _tcfg
            cur_key = None if int(target) == int(AiTarget.PLAYGROUND) else _tcfg.get_next_api_key()
        except Exception:
            cur_key = None
        setting = {
            "ai_target": target,
            "api_key": cur_key,
            "model_name": model_name,
            "system_instruction": FILTER_SYSTEM_PROMPT,
            "temperature": 0.0,
            "top_p": 0.8,
            "safety_settings": get_safety_settings(),
            "session_id": session_id,
        }

        try:
            response = await route.send_text(
                message=f"다음 목록 중 제외할 너무 당연한 일반 단어를 골라내십시오.\n\n{terms_list_str}",
                setting=setting
            )

            if _is_blocked_by_safety(response=response):
                if log_callback:
                    log_callback("[2차 검증] 검열 차단됨 (해당 항목 원본 유지)")
                continue

            if not response or not response.text:
                continue

            raw_text = response.text.strip()
            if raw_text:
                remove_keywords.update(_parse_filter_keywords(raw_text))

        except Exception as e:
            if log_callback:
                log_callback(f"[2차 검증 오류] {e} (해당 항목 원본 유지)")

    filtered = {k: v for k, v in terms_to_check.items() if k not in remove_keywords}
    removed_count = len(terms_to_check) - len(filtered)

    if log_callback:
        log_callback(f"[2차 검증 완료] 불필요한 제도/명칭 단어 {removed_count}개 제외 완료")

    return filtered


def _select_best_category(categories):
    counts = Counter(categories)
    return max(
        counts.keys(),
        key=lambda cat: (counts[cat], -_CATEGORY_PRIORITY.get(cat, 99)),
    )


async def _extract_glossary_async(
    all_text,
    paserent,
    chunk,
    log_callback=None,
    model=None,
    RPM=5,
    max_retries=2,
    ai_target=None,
    session_id=None,
    check=None,
    chunk_callback=None,
    max_concurrent=1,
):
    if not all_text:
        if log_callback:
            log_callback("용어집 추출 실패: 입력 텍스트가 비어있음")
        return {}

    try:
        paserent_value = float(paserent)
    except (TypeError, ValueError):
        paserent_value = 10.0

    try:
        chunk_value = int(chunk)
    except (TypeError, ValueError):
        chunk_value = 5000

    sample_text = _extract_glossary_sample(all_text, paserent_value)
    if not sample_text:
        return {}

    chunks = _split_glossary_text(sample_text, chunk_value)
    if not chunks:
        return {}

    route, target, resolved_model = _get_route(model, ai_target)
    total_chunks = len(chunks)
    if chunk_callback:
        chunk_callback({
            "type": "init",
            "session_id": session_id or f"glossary_{id(chunks)}",
            "kind": "AI 용어집",
            "title": "AI 용어집 추출",
            "retry_config": {
                "model_name": resolved_model,
                "rpm": RPM,
                "ai_target": target,
            },
            "chunks": [
                {"idx": i, "source": c, "status": "대기중", "result": ""}
                for i, c in enumerate(chunks, 1)
            ] + [{"idx": total_chunks + 1, "label": "최종 검증", "source": "", "status": "대기중", "result": ""}],
        })
    try:
        concurrent_count = max(1, int(max_concurrent))
    except (TypeError, ValueError):
        concurrent_count = 1
    try:
        from trans.trans_ai import config as _tcfg
        use_burst = concurrent_count if _tcfg.ONE_MAX else 1
    except Exception:
        use_burst = 1
    if log_callback:
        log_callback(f"용어집 분석 시작: 총 {total_chunks}개 청크 (타깃: {target}, 모델: {resolved_model}, RPM: {RPM}, 동시: {concurrent_count})")

    rate_limiter = AsyncRateLimiter(rpm=RPM, burst=use_burst)
    sem = asyncio.Semaphore(concurrent_count)
    pending_queue = list(enumerate(chunks, 1))
    sid_val = session_id or f"glossary_{id(chunks)}"

    glossary_raw_data = {}

    async def _process_one(idx, chunk_text):
        if check and check():
            return idx, chunk_text, False, None, False
        async with sem:
            if check and check():
                return idx, chunk_text, False, None, False
            if chunk_callback:
                chunk_callback({"type": "status", "session_id": sid_val, "idx": idx, "status": "진행중"})
            if log_callback:
                log_callback(f"[용어집 {idx}/{total_chunks}] 추출 요청 중...")
            success, parsed_dict, is_censored = await _call_chunk_api_once(
                chunk_text=chunk_text,
                chunk_idx=idx,
                total_chunks=total_chunks,
                rate_limiter=rate_limiter,
                log_callback=log_callback,
                model=resolved_model,
                ai_target=target,
                session_id=session_id,
                check=check,
            )
            if not is_censored:
                if success and parsed_dict is not None:
                    if chunk_callback:
                        formatted_terms = "\n".join(f"{src} -> {tgt} ({cat})" for src, (tgt, cat) in parsed_dict.items())
                        chunk_callback({"type": "status", "session_id": sid_val, "idx": idx, "status": "완료", "result": formatted_terms})
                    if log_callback:
                        log_callback(f"[용어집 {idx}/{total_chunks}] {len(parsed_dict)}개 단어 추출 완료")
                else:
                    if chunk_callback:
                        chunk_callback({"type": "status", "session_id": sid_val, "idx": idx, "status": "오류", "result": ""})
            return idx, chunk_text, success, parsed_dict, is_censored

    for round_num in range(1, max_retries + 2):
        if not pending_queue or (check and check()):
            break

        failed_queue = []
        if round_num > 1 and log_callback:
            log_callback(f"[재시도 {round_num - 1}] 남은 실패 청크 {len(pending_queue)}개 후순위 재시도 시작")

        tasks = [asyncio.create_task(_process_one(idx, chunk_text)) for idx, chunk_text in pending_queue]

        async def _watch_cancel():
            while True:
                if check and check():
                    for t in tasks:
                        if not t.done():
                            t.cancel()
                    return
                await asyncio.sleep(0.15)

        watcher = asyncio.create_task(_watch_cancel()) if check else None
        try:
            raw_results = await asyncio.gather(*tasks, return_exceptions=True)
        finally:
            if watcher and not watcher.done():
                watcher.cancel()

        if check and check():
            if log_callback:
                log_callback("용어집 추출 중지 요청으로 작업을 중단합니다.")
            return {}

        results = [r for r in raw_results if isinstance(r, tuple) and len(r) == 5]

        for idx, chunk_text, success, parsed_dict, is_censored in results:
            if is_censored:
                continue

            if success and parsed_dict is not None:
                for src, (tgt, cat) in parsed_dict.items():
                    if src not in glossary_raw_data:
                        glossary_raw_data[src] = {"targets": [], "categories": []}
                    glossary_raw_data[src]["targets"].append(tgt)
                    glossary_raw_data[src]["categories"].append(cat)
            else:
                failed_queue.append((idx, chunk_text))

        pending_queue = failed_queue

    if pending_queue and log_callback:
        log_callback(f"[경고] 최종적으로 {len(pending_queue)}개 청크가 처리되지 못했습니다.")

    safe_glossary = {}
    check_glossary = {}
    ignored_general = 0
    ignored_invalid = 0

    for source, data in glossary_raw_data.items():
        targets = data["targets"]
        categories = data["categories"]

        if not targets:
            continue

        best_target, _ = Counter(targets).most_common(1)[0]
        best_category = _select_best_category(categories)

        if not _is_valid_source_term(source) or not _is_valid_target_term(source, best_target):
            ignored_invalid += 1
            continue

        if get_japanese_ratio and get_japanese_ratio(best_target) != 0:
            ignored_invalid += 1
            continue

        if best_category == "일반":
            ignored_general += 1
            continue
        elif best_category in ("이름", "고유명사"):
            safe_glossary[source] = best_target
        elif best_category in ("제도", "명칭"):
            check_glossary[source] = best_target

    if check and check():
        return {}

    if log_callback:
        log_callback(
            f"1차 분류 집계: 확정 보존 {len(safe_glossary)}개, "
            f"검증 대상 {len(check_glossary)}개, "
            f"자동 탈락 {ignored_general + ignored_invalid}개"
        )

    if chunk_callback:
        chunk_callback({"type": "status", "session_id": session_id or f"glossary_{id(chunks)}", "idx": total_chunks + 1, "status": "진행중"})

    filtered_terms = await _filter_system_and_terms_async(
        terms_to_check=check_glossary,
        rate_limiter=rate_limiter,
        log_callback=log_callback,
        model=resolved_model,
        ai_target=target,
        session_id=session_id,
        check=check,
    )

    if chunk_callback:
        chunk_callback({"type": "status", "session_id": session_id or f"glossary_{id(chunks)}", "idx": total_chunks + 1, "status": "완료", "result": ""})

    final_glossary = {**safe_glossary, **filtered_terms}

    if log_callback:
        log_callback(f"최종 용어집 확정: 총 {len(final_glossary)}개 (확정 {len(safe_glossary)}개 + 검증 통과 {len(filtered_terms)}개)")

    return final_glossary


def extract_glossary(
    all_text,
    paserent=10,
    chunk=5000,
    log_callback=None,
    model=None,
    RPM=5,
    ai_target=None,
    session_id=None,
    check=None,
    chunk_callback=None,
    max_concurrent=1,
):
    return asyncio.run(
        _extract_glossary_async(
            all_text=all_text,
            paserent=paserent,
            chunk=chunk,
            log_callback=log_callback,
            model=model,
            RPM=RPM,
            ai_target=ai_target,
            session_id=session_id,
            check=check,
            chunk_callback=chunk_callback,
            max_concurrent=max_concurrent,
        )
    )