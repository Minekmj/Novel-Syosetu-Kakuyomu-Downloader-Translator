import asyncio
import inspect
import re
import sys
import traceback

from trans.trans import Translator
from ai import AiRoute, AiTarget
from system.load_save import load_data
import trans.trans_ai.config as trans_config
from .constants import (
    FAST_LEXICON_REPLACEMENTS, JP_PATTERN, KO_PATTERN, JP_BLOCK_PATTERN
)
from .text_cleaner import (
    has_japanese, resolve_arrows_and_memos, resolve_brackets_from_raw,
    clean_explanation_residue, sanitize_dot_addition, sanitize_translated_word,
    fix_japanese_interjections, fix_embedded_katakana
)


def _call_ai_translator(text_to_translate: str) -> str:
    try:
        data = load_data()
        if not bool(data.get('REVIEW_USE_AI', False)):
            return ''
        preset_name = str(data.get('REVIEW_AI_PRESET', '') or '').strip()
        if not preset_name:
            return ''
        presets = data.get('pre', {})
        if not isinstance(presets, dict) or preset_name not in presets:
            return ''
        preset_data = presets[preset_name]
        models = preset_data.get('models') or preset_data.get('selected_models') or []
        if isinstance(models, dict):
            models = [models]
        if not models:
            return ''
        m = models[0] if isinstance(models[0], dict) else {'model': str(models[0])}
        model_name = str(m.get('model') or m.get('name') or '').strip()
        if not model_name:
            return ''
        ai_target = m.get('ai_target', AiRoute.detect_target(model_name))
        temperature = float(m.get('temperature', 0.1) or 0.1)
        api_key = None if int(ai_target) == int(AiTarget.PLAYGROUND) else trans_config.get_next_api_key()
        setting = {
            'ai_target': ai_target,
            'api_key': api_key,
            'model_name': model_name,
            'system_instruction': '다음 일본어가 섞인 문장을 자연스러운 한국어로만 번역해서 출력하십시오. 설명이나 주석은 출력하지 마십시오.',
            'temperature': temperature,
            'top_p': 0.8,
        }
        route = trans_config.ai_route
        response = route.send_text_sync(text_to_translate, setting=setting)
        if response and response.text:
            return str(response.text).strip()
    except Exception:
        return ''
    return ''


def call_translator_safely(text_to_translate: str) -> str:
    try:
        try:
            loop = asyncio.get_event_loop()
        except RuntimeError:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

        stripped = text_to_translate.strip()
        has_curly_quotes = stripped.startswith('“') and stripped.endswith('”')
        has_straight_quotes = stripped.startswith('"') and stripped.endswith('"')

        res = _call_ai_translator(text_to_translate)
        if not res:
            if inspect.iscoroutinefunction(Translator):
                res = loop.run_until_complete(Translator(text_to_translate))
            else:
                res = Translator(text_to_translate)
                if inspect.iscoroutine(res):
                    res = loop.run_until_complete(res)

        res_str = str(res).strip()
        if has_curly_quotes:
            if not (res_str.startswith('“') and res_str.endswith('”')):
                res_str = res_str.strip('“"').strip('”"')
                res_str = f"“{res_str}”"
        elif has_straight_quotes:
            if not (res_str.startswith('"') and res_str.endswith('"')):
                res_str = res_str.strip('"')
                res_str = f'"{res_str}"'

        return res_str
    except Exception as e:
        print(f"\n{e}", file=sys.stderr)
        traceback.print_exc()
        raise e


def smart_translate(text: str, glossary: dict = None, is_word_mode: bool = False) -> str:
    if not text or not text.strip():
        return text

    orig_input = text

    res = resolve_arrows_and_memos(text)
    res = resolve_brackets_from_raw(res)

    if glossary:
        sorted_glossary = sorted(glossary.items(), key=lambda x: len(x[0]), reverse=True)
        for jp_word, ko_word in sorted_glossary:
            if jp_word and ko_word and jp_word != ko_word and jp_word in res:
                res = res.replace(jp_word, ko_word)

    for pattern, repl in FAST_LEXICON_REPLACEMENTS:
        res = re.sub(pattern, repl, res)

    res = fix_japanese_interjections(res)
    res = re.sub(r'([가-힣])ー+', r'\1―', res)
    res = clean_explanation_residue(res)
    res = re.sub(r' +', ' ', res).strip()

    if not has_japanese(res):
        if is_word_mode:
            res = sanitize_dot_addition(orig_input, res)
        return res

    jp_chars_count = len(JP_PATTERN.findall(res))
    ko_chars_count = len(KO_PATTERN.findall(res))

    if ko_chars_count >= 10 and jp_chars_count <= 4 and not is_word_mode:
        res = fix_embedded_katakana(res)
        if not has_japanese(res):
            return res

    try:
        translated = call_translator_safely(res)
        if is_word_mode:
            translated = sanitize_translated_word(translated, orig_text=res)
        res = translated
    except Exception as e:
        print(f"({e}), 폴백 진행", file=sys.stderr)

    res = resolve_arrows_and_memos(res)
    res = resolve_brackets_from_raw(res)
    res = fix_japanese_interjections(res)

    if has_japanese(res):
        jp_matches = list(JP_BLOCK_PATTERN.finditer(res))
        if jp_matches:
            chars = list(res)
            for m in reversed(jp_matches):
                sub_jp = m.group()
                if not JP_PATTERN.search(sub_jp):
                    chars[m.start():m.end()] = []
                    continue

                if len(sub_jp.strip()) >= 3:
                    try:
                        sub_trans = call_translator_safely(sub_jp)
                        sub_trans = sanitize_translated_word(sub_trans, orig_text=sub_jp)
                    except Exception:
                        sub_trans = fix_embedded_katakana(sub_jp)
                else:
                    sub_trans = fix_embedded_katakana(sub_jp)

                chars[m.start():m.end()] = list(sub_trans)
            res = "".join(chars)

    res = fix_embedded_katakana(res)
    res = clean_explanation_residue(res)
    res = re.sub(r'~{2,}', '~', res)
    res = re.sub(r' +', ' ', res).strip()

    if is_word_mode:
        res = sanitize_translated_word(res, orig_text=orig_input)
    return res