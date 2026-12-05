import asyncio
import os
import re
import down.down as down
from trans.trans_ai_utils import (
    split_text_by_lines,
    detect_raw_text,
    prepare_raw_text,
    expand_dot_ruby_tags
)
from . import config
from .config import ForceStopException
from .model_worker import _create_model_workers
from .chunk_utils import repair_chunk_boundaries, _is_stopped
from .pipeline import TranslationItem, MultiTranslationJob, run_translation_batch, run_multi_translation_batch
import ai.targets as t


async def _translate_light_novel_async(
    text,
    max_chars,
    model_name,
    rpm,
    temperature,
    max_concurrent,
    title,
    progress_callback,
    log_callback,
    raw=False,
    dicts={},
    check=None,
    check_i=None,
    br_start=0,
    isno_x=False,
    thinking_budget=None,
    ai_target=None,
    session_id=None,
    chunk_callback=None
):
    target = config.AI_TARGET if ai_target is None else ai_target

    target_list = target if isinstance(target, (list, tuple)) else [target]
    needs_api_key = any(int(x) not in (int(t.AiTarget.OLLAMA), int(t.AiTarget.PLAYGROUND)) for x in target_list)
    if config.API == '' and needs_api_key:
        if log_callback:
            log_callback('에러: API 키가 설정되지 않았습니다.')
        return 'error', ''

    try:
        workers = _create_model_workers(
            model_name, rpm, max_concurrent, temperature, br_start, isno_x, thinking_budget, ai_target=target
        )
    except Exception as e:
        if log_callback:
            log_callback(f'에러: 모델 설정 오류: {e}')
        return 'error', ''

    chunks = repair_chunk_boundaries(split_text_by_lines(text, max_chars=max_chars), raw=raw)
    items = [
        TranslationItem(idx=i, source_text=chunk, orig_text=chunk, check_disk_cache=True, on_error='novel')
        for i, chunk in enumerate(chunks, 1)
    ]

    out = down.downin.base_data.OUTFOLDER + '/'
    
    os.makedirs(os.path.join(out, "epub"), exist_ok=True)
    os.makedirs(os.path.join(out, "epub", "raw_txt"), exist_ok=True)
    
    safe = re.sub(r'[\\/:*?"<>|]', '_', title).strip()

    model_info = ', '.join(
        f'{worker.model_name}(Target={worker.ai_target},RPM={worker.rpm},동시={worker.max_concurrent},'
        f'Temperature={worker.temperature},분할={worker.br_start},검열건너뜀={worker.isno_x},추론={worker.thinking_budget})'
        for worker in workers
    )
    msg = f'총 {len(chunks)}개 청크 분할 완료 (청크 크기: {max_chars}). 사용 모델: {model_info}, RAW: {raw}'
    if log_callback and not (check_i and check_i()):
        log_callback(msg)

    json_path = os.path.join(out, 'trs', f'save_{safe} _ {max_chars}.json')

    raw_txt_info = None
    if raw:
        txt_path = os.path.join(out, "epub", "raw_txt", f"{safe}.txt")
        if '_' in title:
            book_title, author = title.rsplit('_', 1)
        else:
            book_title = title
            author = ''
        r_title = f'''{book_title}
{author}
(raw)
+---+\n{book_title} | {author}

'''
        raw_txt_info = (txt_path, r_title)

    return await run_translation_batch(
        items=items,
        workers=workers,
        title=title,
        max_chars=max_chars,
        json_path=json_path,
        json_title=title,
        raw=raw,
        dicts=dicts,
        check=check,
        check_i=check_i,
        progress_callback=progress_callback,
        log_callback=log_callback,
        raw_txt_info=raw_txt_info,
        session_id=session_id,
        chunk_callback=chunk_callback
    )


def translate_light_novel(
    text,
    max_chars=5000,
    model_name=config.MODEL_NAME,
    rpm=15,
    temperature=0.5,
    max_concurrent=4,
    title='save',
    progress_callback=None,
    log_callback=None,
    raw=False,
    dicts={},
    check=None,
    check_i=None,
    br_start=0,
    isno_x=False,
    thinking_budget=None,
    ai_target=None,
    session_id=None,
    chunk_callback=None
):
    return asyncio.run(
        _translate_light_novel_async(
            text,
            max_chars,
            model_name,
            rpm,
            temperature,
            max_concurrent,
            title,
            progress_callback,
            log_callback,
            raw,
            dicts,
            check,
            check_i,
            br_start,
            isno_x,
            thinking_budget,
            ai_target=ai_target,
            session_id=session_id,
            chunk_callback=chunk_callback
        )
    )


def TransAi_All(
    txt: str,
    max_chars=5000,
    model_name='gemini-2.5-flash-lite',
    rpm=15,
    temperature=0.1,
    max_concurrent=4,
    progress_callback=None,
    log_callback=None,
    dicts={},
    check=None,
    check_i=None,
    br_start=0,
    isno_x=False,
    thinking_budget=None,
    ai_target=None,
    session_id=None,
    chunk_callback=None
):
    try:
        raw = detect_raw_text(txt)

        if raw:
            lines = txt.splitlines(keepends=True)
            book_title = lines[0].strip() if len(lines) > 0 else '제목 미정'
            author = lines[1].strip() if len(lines) > 1 else ''

            raw_text, raw_title = prepare_raw_text(txt)

            if log_callback and not (check_i and check_i()):
                log_callback(
                    f"RAW 번역 시작: 제목 '{book_title}', 작가 '{author}', "
                    f'청크 크기: {max_chars}, 동시 작업수: {max_concurrent}, 추론: {thinking_budget}'
                )

            trans_out, saved_json_path = translate_light_novel(
                raw_text,
                max_chars=max_chars,
                model_name=model_name,
                rpm=rpm,
                temperature=temperature,
                max_concurrent=max_concurrent,
                title=raw_title,
                progress_callback=progress_callback,
                log_callback=log_callback,
                raw=True,
                dicts=dicts,
                check=check,
                check_i=check_i,
                br_start=br_start,
                isno_x=isno_x,
                thinking_budget=thinking_budget,
                ai_target=ai_target,
                session_id=session_id,
                chunk_callback=chunk_callback
            )

            if trans_out in ('ignore', 'error') or not saved_json_path:
                return ''

            translated_result = '+---+\n' + trans_out
            epub_text = f'{book_title}\n{author}\n(raw)\n+---+\n{translated_result}'

            if _is_stopped(check, check_i):
                return ''

            down.create_epub_from_merged_txt(
                txt_value=epub_text,
                RAW=True
            )

            if _is_stopped(check, check_i):
                return ''

            return saved_json_path

        A = '_번역\n'

        if '+---+' in txt:
            split_pos = txt.find('+---+')
            f = txt[:split_pos - 1]
            g = txt[split_pos + 6:]
        else:
            f = '제목 미정'
            g = txt

        first_newline = f.find('\n')
        if first_newline == -1:
            t = f
        else:
            t = f[:first_newline] + '_' + f[first_newline + 1:]

        if log_callback and not (check_i and check_i()):
            log_callback(
                f"전체 번역 시작: 제목 '{t}', 청크 크기: {max_chars}, "
                f'동시 작업수: {max_concurrent}, 추론: {thinking_budget}'
            )

        trans_out, saved_json_path = translate_light_novel(
            g,
            max_chars=max_chars,
            model_name=model_name,
            rpm=rpm,
            temperature=temperature,
            max_concurrent=max_concurrent,
            title=t,
            progress_callback=progress_callback,
            log_callback=log_callback,
            raw=False,
            dicts=dicts,
            check=check,
            check_i=check_i,
            br_start=br_start,
            isno_x=isno_x,
            thinking_budget=thinking_budget,
            ai_target=ai_target,
            session_id=session_id,
            chunk_callback=chunk_callback
        )

        if trans_out in ('ignore', 'error') or not saved_json_path:
            return ''

        translated_result = '+---+\n' + trans_out

        title_end = f.find('\n')
        if title_end == -1:
            epub_text = f + A + translated_result
        else:
            epub_text = f[:title_end] + A + f[title_end + 1:] + '\n' + translated_result

        if _is_stopped(check, check_i):
            return ''

        down.create_epub_from_merged_txt(
            txt_value=epub_text,
            RAW=False
        )

        if _is_stopped(check, check_i):
            return ''

        return saved_json_path

    except (ForceStopException, asyncio.CancelledError):
        if log_callback:
            log_callback('번역이 강제로 종료 되었습니다.')
        return ''
    except Exception as e:
        if log_callback:
            log_callback(f'번역 오류 발생: {e}')
        return ''


async def _TransAi_Multi_async(
    file_entries,
    max_chars=5000,
    model_name='gemini-2.5-flash-lite',
    rpm=15,
    temperature=0.1,
    max_concurrent=4,
    progress_callback=None,
    log_callback=None,
    dicts_by_title=None,
    check=None,
    check_i=None,
    br_start=0,
    isno_x=False,
    thinking_budget=None,
    ai_target=None,
    session_id=None,
    chunk_callback=None,
    on_file_completed=None
):
    import json as _json
    from trans.trans_ai_utils import get_japanese_ratio
    from .json_translator import _parse_json_title_metadata

    target = config.AI_TARGET if ai_target is None else ai_target
    target_list = target if isinstance(target, (list, tuple)) else [target]
    needs_api_key = any(int(x) not in (int(t.AiTarget.OLLAMA), int(t.AiTarget.PLAYGROUND)) for x in target_list)
    if config.API == '' and needs_api_key:
        if log_callback:
            log_callback('에러: API 키가 설정되지 않았습니다.')
        return []

    try:
        workers = _create_model_workers(
            model_name, rpm, max_concurrent, temperature, br_start, isno_x, thinking_budget, ai_target=target
        )
    except Exception as e:
        if log_callback:
            log_callback(f'에러: 모델 설정 오류: {e}')
        return []

    out = down.downin.base_data.OUTFOLDER + '/'
    os.makedirs(os.path.join(out, "trs"), exist_ok=True)
    os.makedirs(os.path.join(out, "epub"), exist_ok=True)
    os.makedirs(os.path.join(out, "epub", "raw_txt"), exist_ok=True)

    dicts_by_title = dicts_by_title or {}
    base_sid = session_id or 'multi'
    jobs = []
    used_titles = set()

    for idx, entry in enumerate(file_entries):
        fpath = entry['path']
        dict_title = entry.get('title', '')
        job_dicts = dict(dicts_by_title.get(dict_title, {}))
        job_sid = f'{base_sid}_{idx}'

        if fpath.lower().endswith('.json'):
            if not os.path.exists(fpath):
                if log_callback:
                    log_callback(f'에러: JSON 파일을 찾을 수 없습니다 | {fpath}')
                continue
            with open(fpath, 'r', encoding='utf-8') as f:
                data = _json.load(f)

            j_title = data.get('name', 'restored')
            j_max_chars = data.get('chunk', max_chars)
            raw = bool(data.get('raw', False))

            chunk_indices = sorted(list(set(
                int(k[:-2]) if (k.endswith('-j') and k[:-2].isdigit()) else int(k)
                for k in data.keys() if k.isdigit() or (k.endswith('-j') and k[:-2].isdigit())
            )))

            items = []
            for pos, chunk_idx in enumerate(chunk_indices, 1):
                display_idx = chunk_idx + 1
                trans_text = data.get(str(chunk_idx))
                orig_text = data.get(f"{chunk_idx}-j")
                if orig_text is None and trans_text is not None:
                    orig_text = trans_text

                need_translate = False
                source_to_use = orig_text if orig_text else trans_text
                if not trans_text or str(trans_text).startswith('[번역 실패'):
                    need_translate = True
                elif get_japanese_ratio(str(trans_text)) >= 0.1:
                    need_translate = True

                if need_translate:
                    clean_source = expand_dot_ruby_tags(str(source_to_use or '').replace("%'%", '"').replace('\\\n', '\n'))
                    items.append(TranslationItem(
                        idx=display_idx,
                        source_text=clean_source,
                        orig_text=orig_text,
                        check_disk_cache=False,
                        on_error='json'
                    ))
                else:
                    clean_trans = str(trans_text).replace("%'%", '"').replace('\\\n', '\n')
                    items.append(TranslationItem(
                        idx=display_idx,
                        source_text=None,
                        orig_text=orig_text,
                        pre_translated=clean_trans,
                        check_disk_cache=False,
                        on_error='json'
                    ))

            restored_book_title, author, episode, restored_name = _parse_json_title_metadata(j_title)
            unique_title = restored_book_title
            if unique_title in used_titles:
                unique_title = f'{restored_book_title}_{idx + 1}'
            used_titles.add(unique_title)

            safe_title = re.sub(r'[\\/:*?"<>|]', '_', unique_title).strip()
            save_path = os.path.join(out, "trs", f'save_{safe_title}_{j_max_chars}_복원.json')

            raw_txt_info = None
            if raw:
                txt_path = os.path.join(out, "epub", "raw_txt", f"{safe_title}.txt")
                r_title = f"{unique_title}\n{author}\n(raw)\n+---+\n{unique_title} | {author}\n\n"
                raw_txt_info = (txt_path, r_title)

            def _make_json_builder(r_flag, r_book, auth, ep):
                def _builder(final_res):
                    if r_flag:
                        hdr = [r_book, auth, '(raw)']
                        if ep:
                            hdr.append(ep)
                        return '\n'.join(hdr) + f'\n+---+\n{final_res}'
                    else:
                        hdr = [f'{r_book}_번역']
                        if auth:
                            hdr.append(auth)
                        if ep:
                            hdr.append(ep)
                        return '\n'.join(hdr) + f'\n+---+\n{final_res}'
                return _builder

            jobs.append(MultiTranslationJob(
                job_idx=idx,
                session_id=job_sid,
                title=unique_title,
                max_chars=j_max_chars,
                json_path=save_path,
                json_title=restored_name,
                items=items,
                raw=raw,
                dicts=job_dicts,
                raw_txt_info=raw_txt_info,
                epub_text_builder=_make_json_builder(raw, restored_book_title, author, episode),
                on_completed=on_file_completed
            ))
        else:
            with open(fpath, 'r', encoding='utf-8') as f:
                txt = f.read()

            first_line = txt.splitlines()[0].strip() if txt.splitlines() else ''
            if first_line and set(first_line) == {'='}:
                ff = os.path.basename(os.path.dirname(fpath))
                filename = os.path.splitext(os.path.basename(fpath))[0]
                s = re.sub(r"^\[.*?[\]\"\x27\)]\s*", "", filename) if filename.startswith("[") else filename
                txt = f'{ff}\n{s}\n(raw)\n+---+\n' + txt

            raw = detect_raw_text(txt)
            if raw:
                lines = txt.splitlines(keepends=True)
                book_title = lines[0].strip() if len(lines) > 0 else '제목 미정'
                author = lines[1].strip() if len(lines) > 1 else ''
                raw_text, raw_title = prepare_raw_text(txt)

                unique_title = raw_title
                if unique_title in used_titles:
                    unique_title = f'{raw_title}_{idx + 1}'
                used_titles.add(unique_title)

                chunks = repair_chunk_boundaries(split_text_by_lines(raw_text, max_chars=max_chars), raw=True)
                items = [
                    TranslationItem(idx=i, source_text=chunk, orig_text=chunk, check_disk_cache=True, on_error='novel')
                    for i, chunk in enumerate(chunks, 1)
                ]
                safe = re.sub(r'[\\/:*?"<>|]', '_', unique_title).strip()
                json_path = os.path.join(out, 'trs', f'save_{safe} _ {max_chars}.json')
                txt_path = os.path.join(out, "epub", "raw_txt", f"{safe}.txt")
                r_title = f"{book_title}\n{author}\n(raw)\n+---+\n{book_title} | {author}\n\n"

                def _make_raw_builder(bt, auth):
                    def _builder(final_res):
                        return f'{bt}\n{auth}\n(raw)\n+---+\n+---+\n{final_res}'
                    return _builder

                jobs.append(MultiTranslationJob(
                    job_idx=idx,
                    session_id=job_sid,
                    title=unique_title,
                    max_chars=max_chars,
                    json_path=json_path,
                    json_title=unique_title,
                    items=items,
                    raw=True,
                    dicts=job_dicts,
                    raw_txt_info=(txt_path, r_title),
                    epub_text_builder=_make_raw_builder(book_title, author),
                    on_completed=on_file_completed
                ))
            else:
                A = '_번역\n'
                if '+---+' in txt:
                    split_pos = txt.find('+---+')
                    f_hdr = txt[:split_pos - 1]
                    g_body = txt[split_pos + 6:]
                else:
                    f_hdr = os.path.splitext(os.path.basename(fpath))[0] or '제목 미정'
                    g_body = txt

                first_nl = f_hdr.find('\n')
                t_name = f_hdr if first_nl == -1 else (f_hdr[:first_nl] + '_' + f_hdr[first_nl + 1:])
                unique_title = t_name
                if unique_title in used_titles:
                    unique_title = f'{t_name}_{idx + 1}'
                used_titles.add(unique_title)

                chunks = repair_chunk_boundaries(split_text_by_lines(g_body, max_chars=max_chars), raw=False)
                items = [
                    TranslationItem(idx=i, source_text=chunk, orig_text=chunk, check_disk_cache=True, on_error='novel')
                    for i, chunk in enumerate(chunks, 1)
                ]
                safe = re.sub(r'[\\/:*?"<>|]', '_', unique_title).strip()
                json_path = os.path.join(out, 'trs', f'save_{safe} _ {max_chars}.json')

                def _make_norm_builder(hdr, suffix_a):
                    def _builder(final_res):
                        tr = '+---+\n' + final_res
                        te = hdr.find('\n')
                        if te == -1:
                            return hdr + suffix_a + tr
                        return hdr[:te] + suffix_a + hdr[te + 1:] + '\n' + tr
                    return _builder

                jobs.append(MultiTranslationJob(
                    job_idx=idx,
                    session_id=job_sid,
                    title=unique_title,
                    max_chars=max_chars,
                    json_path=json_path,
                    json_title=unique_title,
                    items=items,
                    raw=False,
                    dicts=job_dicts,
                    raw_txt_info=None,
                    epub_text_builder=_make_norm_builder(f_hdr, A),
                    on_completed=on_file_completed
                ))

    if not jobs:
        return []

    if log_callback and not (check_i and check_i()):
        total_chunks = sum(len(j.items) for j in jobs)
        log_callback(f'다중 번역 준비 완료: 총 {len(jobs)}개 파일, 총 {total_chunks}개 청크 (청크 크기: {max_chars})')

    return await run_multi_translation_batch(
        jobs=jobs,
        workers=workers,
        batch_id=base_sid,
        check=check,
        check_i=check_i,
        progress_callback=progress_callback,
        log_callback=log_callback,
        chunk_callback=chunk_callback
    )


def TransAi_Multi(
    file_entries,
    max_chars=5000,
    model_name='gemini-2.5-flash-lite',
    rpm=15,
    temperature=0.1,
    max_concurrent=4,
    progress_callback=None,
    log_callback=None,
    dicts_by_title=None,
    check=None,
    check_i=None,
    br_start=0,
    isno_x=False,
    thinking_budget=None,
    ai_target=None,
    session_id=None,
    chunk_callback=None,
    on_file_completed=None
):
    try:
        return asyncio.run(
            _TransAi_Multi_async(
                file_entries=file_entries,
                max_chars=max_chars,
                model_name=model_name,
                rpm=rpm,
                temperature=temperature,
                max_concurrent=max_concurrent,
                progress_callback=progress_callback,
                log_callback=log_callback,
                dicts_by_title=dicts_by_title,
                check=check,
                check_i=check_i,
                br_start=br_start,
                isno_x=isno_x,
                thinking_budget=thinking_budget,
                ai_target=ai_target,
                session_id=session_id,
                chunk_callback=chunk_callback,
                on_file_completed=on_file_completed
            )
        )
    except (ForceStopException, asyncio.CancelledError):
        if log_callback:
            log_callback('번역이 강제로 종료 되었습니다.')
        return []
    except Exception as e:
        if log_callback:
            log_callback(f'다중 번역 오류 발생: {e}')
        return []
