import asyncio
import os
import src.down.down as down
from src.ai import AiTarget
from src.trans.prompt_sanitizer import get_safety_settings
from src.trans.trans_ai_utils import save_translation_json, save_translation_txt
from .config import ForceStopException
from .chunk_utils import _is_stopped, prepare_output_paths
from .chunk_translator import translate_chunk_safe_async
from .runner import run_worker_pool


class TranslationItem:
    def __init__(self, idx, source_text=None, orig_text=None, pre_translated=None, check_disk_cache=False, on_error='novel', log_extra=None):
        self.idx = idx
        self.source_text = source_text
        self.orig_text = orig_text if orig_text is not None else (source_text or '')
        self.pre_translated = pre_translated
        self.check_disk_cache = check_disk_cache
        self.on_error = on_error
        self.log_extra = log_extra


async def run_translation_batch(
    items,
    workers,
    title,
    max_chars,
    json_path,
    json_title,
    raw=False,
    dicts=None,
    check=None,
    check_i=None,
    progress_callback=None,
    log_callback=None,
    raw_txt_info=None,
    epub_text_builder=None,
    session_id=None,
    chunk_callback=None
):
    out, safe, ai_dir = prepare_output_paths(title, max_chars)
    safety_settings = get_safety_settings()

    translated_parts = [None] * len(items)
    original_chunks = [None] * len(items)
    queue = asyncio.Queue()

    for pos, item in enumerate(items):
        await queue.put((pos, item))

    completed_count = 0
    ignored = False
    lock = asyncio.Lock()
    total_items = len(items)
    pending_items = sum(1 for it in items if it.pre_translated is None)
    if chunk_callback:
        first_w = workers[0] if workers else None
        chunk_callback({
            'type': 'init',
            'session_id': session_id or f'trans_{id(items)}',
            'kind': '번역',
            'title': title,
            'ai_dir': ai_dir,
            'json_path': json_path,
            'retry_config': {
                'model_name': first_w.model_name if first_w else 'gemini-2.5-flash-lite',
                'rpm': first_w.rpm if first_w else 15,
                'temperature': first_w.temperature if first_w else 0.1,
                'br_start': first_w.br_start if first_w else 0,
                'isno_x': first_w.isno_x if first_w else False,
                'thinking_budget': first_w.thinking_budget if first_w else '기본값',
                'ai_target': first_w.ai_target if first_w else 0,
                'raw': raw,
                'dicts': dicts or {},
            },
            'chunks': [
                {
                    'idx': it.idx,
                    'source': it.orig_text or it.source_text or '',
                    'status': '완료' if it.pre_translated is not None else '대기중',
                    'result': it.pre_translated or '',
                }
                for it in items
            ],
        })

    async def process_item(pos, item, worker):
        nonlocal completed_count, ignored
        if _is_stopped(check, check_i):
            if log_callback and not (check_i and check_i()):
                log_callback(f'[{item.idx}/{total_items}] [{worker.model_name}] 중지: 대기 중인 청크 건너뜀')
            return

        file_path = f'{ai_dir}/{item.idx}.txt'

        if item.check_disk_cache and os.path.exists(file_path):
            try:
                with open(file_path, 'r', encoding='utf-8') as f:
                    saved_text = f.read()
                if saved_text and not saved_text.startswith('[번역 실패'):
                    skip_msg = f'[{item.idx}/{total_items}] [{worker.model_name}] 이미 저장된 파일 존재 → 건너뜀'
                    if log_callback and not (check_i and check_i()):
                        log_callback(skip_msg)
                    if chunk_callback:
                        chunk_callback({'type': 'status', 'session_id': session_id or f'trans_{id(items)}', 'idx': item.idx, 'status': '완료', 'result': saved_text})
                    async with lock:
                        translated_parts[pos] = saved_text
                        original_chunks[pos] = item.orig_text
                        completed_count += 1
                        if progress_callback and not (check_i and check_i()):
                            progress_callback(completed_count, total_items, f'{completed_count}/{total_items} 청크 완료')
                    return
            except Exception:
                pass

        result_ignore_back = False
        try:
            if _is_stopped(check, check_i):
                if log_callback and not (check_i and check_i()):
                    log_callback(f'[{item.idx}/{total_items}] [{worker.model_name}] 실행 대기 중 청크 건너뜀')
                return

            if item.pre_translated is not None:
                if log_callback and not (check_i and check_i()):
                    log_callback(f'[{item.idx}/{total_items}] [{worker.model_name}] 기존 번역 청크 통과 (인덱스 {item.idx - 1})')
                result_text = item.pre_translated
            else:
                if chunk_callback:
                    chunk_callback({'type': 'status', 'session_id': session_id or f'trans_{id(items)}', 'idx': item.idx, 'status': '진행중'})
                if item.log_extra and log_callback and not (check_i and check_i()):
                    log_callback(item.log_extra)

                result_text, result_lines, result_ignore = await translate_chunk_safe_async(
                    chunk=item.source_text,
                    model_name=worker.model_name,
                    safety_settings=safety_settings,
                    rate_limiter=worker.rate_limiter,
                    temperature=worker.temperature,
                    log_callback=log_callback,
                    chunk_idx=item.idx,
                    raw=raw,
                    dicts=dicts or {},
                    check=check,
                    check_i=check_i,
                    br_start=worker.br_start,
                    isno_x=worker.isno_x,
                    thinking_budget=worker.thinking_budget,
                    ai_target=worker.ai_target,
                    semaphore=worker.semaphore,
                    concurrency=max(1, min(worker.max_concurrent, pending_items or total_items)) if int(worker.ai_target) == int(AiTarget.PLAYGROUND) else worker.max_concurrent,
                    session_id=session_id
                )

                if result_ignore or result_text is None or _is_stopped(check, check_i):
                    result_ignore_back = True
                    async with lock:
                        ignored = True
                    return

            _is_stopped(check, check_i)

            try:
                with open(file_path, 'w', encoding='utf-8') as f:
                    f.write(result_text)
            except Exception as save_err:
                if log_callback and not (check_i and check_i()):
                    log_callback(f'[{item.idx}번 청크] 파일 저장 실패: {save_err}')

            async with lock:
                translated_parts[pos] = result_text
                original_chunks[pos] = item.orig_text

            if _is_stopped(check, check_i):
                result_ignore_back = True
                async with lock:
                    ignored = True
                return

            if chunk_callback:
                chunk_callback({'type': 'status', 'session_id': session_id or f'trans_{id(items)}', 'idx': item.idx, 'status': '완료', 'result': result_text})
            if item.pre_translated is None and log_callback and not (check_i and check_i()):
                log_callback(f'[{item.idx}/{total_items}] [{worker.model_name}] 청크 번역 완료: 성공')

        except (ForceStopException, asyncio.CancelledError):
            result_ignore_back = True
            raise ForceStopException()
        except Exception as e:
            if chunk_callback:
                chunk_callback({'type': 'status', 'session_id': session_id or f'trans_{id(items)}', 'idx': item.idx, 'status': '오류', 'result': str(e)})
            if log_callback and not (check_i and check_i()):
                log_callback(f' └ [{item.idx}번 청크] [{worker.model_name}] 번역 최종 실패: {e}')

            if item.on_error == 'novel':
                err_text = f'''
+---+

[번역 실패: {item.idx}번째 청크]

error+---+

error 청크 next

'''
                async with lock:
                    translated_parts[pos] = err_text
                    original_chunks[pos] = item.orig_text

                try:
                    error_path = f'{ai_dir}/{item.idx}_error.txt'
                    with open(error_path, 'w', encoding='utf-8') as f:
                        f.write(item.source_text)
                except Exception:
                    pass
            else:
                result_text = item.source_text
                try:
                    with open(file_path, 'w', encoding='utf-8') as f_out:
                        f_out.write(result_text)
                except Exception:
                    pass
                async with lock:
                    translated_parts[pos] = result_text
                    original_chunks[pos] = item.orig_text

        finally:
            if check_i and check_i():
                result_ignore_back = True

            if not result_ignore_back and not (check_i and check_i()):
                async with lock:
                    completed_count += 1
                    if progress_callback:
                        progress_callback(completed_count, total_items, f'{completed_count}/{total_items} 청크 완료')

    async def model_worker(worker, worker_number):
        while True:
            if _is_stopped(check, check_i):
                return
            try:
                pos, item = queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            try:
                await process_item(pos, item, worker)
            finally:
                queue.task_done()

    await run_worker_pool(workers, model_worker, check_i)

    _is_stopped(check, check_i)

    json_saved = False
    try:
        first_br = workers[0].br_start if workers else 0
        first_tb = workers[0].thinking_budget if workers else None
        save_translation_json(
            translated_parts, original_chunks, max_chars, json_title, json_path,
            raw=raw, br_start=first_br, thinking_budget=first_tb
        )
        json_saved = True
    except Exception as e:
        if log_callback and not (check_i and check_i()):
            log_callback(f'JSON 저장 실패: {e}')

    if ignored or _is_stopped(check, check_i):
        if epub_text_builder and log_callback and not (check_i and check_i()):
            log_callback('JSON 복원 중지됨 → EPUB 변환은 생략합니다.')
        return 'ignore', ''

    final_result = '\n\n'.join(p for p in translated_parts if p)

    if raw and raw_txt_info:
        txt_path, r_title = raw_txt_info
        _is_stopped(check, check_i)
        if not _is_stopped(check, check_i):
            save_translation_txt(translated_parts, r_title, txt_path)

    if epub_text_builder:
        epub_text = epub_text_builder(final_result)
        _is_stopped(check, check_i)
        if not _is_stopped(check, check_i):
            down.create_epub_from_merged_txt(txt_value=epub_text, RAW=raw)

    saved_path = json_path if (json_saved and os.path.exists(json_path)) else (json_path if json_saved else '')
    return final_result, saved_path


class MultiTranslationJob:
    def __init__(
        self,
        job_idx,
        session_id,
        title,
        max_chars,
        json_path,
        json_title,
        items,
        raw=False,
        dicts=None,
        raw_txt_info=None,
        epub_text_builder=None,
        on_completed=None
    ):
        self.job_idx = job_idx
        self.session_id = session_id
        self.title = title
        self.max_chars = max_chars
        self.json_path = json_path
        self.json_title = json_title
        self.items = items
        self.raw = raw
        self.dicts = dicts or {}
        self.raw_txt_info = raw_txt_info
        self.epub_text_builder = epub_text_builder
        self.on_completed = on_completed

        self.out = None
        self.safe = None
        self.ai_dir = None
        self.translated_parts = [None] * len(items)
        self.original_chunks = [None] * len(items)
        self.remaining = len(items)
        self.ignored = False
        self.saved_json_path = ''
        self.epub_error = None


async def run_multi_translation_batch(
    jobs,
    workers,
    batch_id,
    check=None,
    check_i=None,
    progress_callback=None,
    log_callback=None,
    chunk_callback=None
):
    safety_settings = get_safety_settings()
    queue = asyncio.Queue()

    total_items = sum(len(job.items) for job in jobs)
    pending_items = sum(1 for job in jobs for it in job.items if it.pre_translated is None)
    completed_count = 0
    lock = asyncio.Lock()
    finalize_lock = asyncio.Lock()
    finalize_tasks = []

    first_w = workers[0] if workers else None
    first_br = workers[0].br_start if workers else 0
    first_tb = workers[0].thinking_budget if workers else None

    unified_chunks = []
    batch_targets = []
    global_idx = 0

    for job in jobs:
        out, safe, ai_dir = prepare_output_paths(job.title, job.max_chars)
        job.out = out
        job.safe = safe
        job.ai_dir = ai_dir
        batch_targets.append(ai_dir)

        job_retry_config = {
            'model_name': first_w.model_name if first_w else 'gemini-2.5-flash-lite',
            'rpm': first_w.rpm if first_w else 15,
            'temperature': first_w.temperature if first_w else 0.1,
            'br_start': first_w.br_start if first_w else 0,
            'isno_x': first_w.isno_x if first_w else False,
            'thinking_budget': first_w.thinking_budget if first_w else '기본값',
            'ai_target': first_w.ai_target if first_w else 0,
            'raw': job.raw,
            'dicts': dict(job.dicts),
        }

        job_total = len(job.items)
        for pos, item in enumerate(job.items):
            global_idx += 1
            item.global_idx = global_idx
            unified_chunks.append({
                'idx': global_idx,
                'label': f'[{job.title}] {item.idx}/{job_total}',
                'source': item.orig_text or item.source_text or '',
                'status': '완료' if item.pre_translated is not None else '대기중',
                'result': item.pre_translated or '',
                'meta': {
                    'ai_dir': ai_dir,
                    'json_path': job.json_path,
                    'local_idx': item.idx,
                    'retry_config': job_retry_config,
                },
            })
            await queue.put((job, pos, item))

    if chunk_callback:
        chunk_callback({
            'type': 'init',
            'session_id': batch_id,
            'batch_id': batch_id,
            'batch_targets': batch_targets,
            'kind': '번역',
            'title': f'다중 번역 ({len(jobs)}개 파일)',
            'ai_dir': batch_targets[0] if batch_targets else '',
            'json_path': jobs[0].json_path if jobs else '',
            'retry_config': {
                'model_name': first_w.model_name if first_w else 'gemini-2.5-flash-lite',
                'rpm': first_w.rpm if first_w else 15,
                'temperature': first_w.temperature if first_w else 0.1,
                'br_start': first_w.br_start if first_w else 0,
                'isno_x': first_w.isno_x if first_w else False,
                'thinking_budget': first_w.thinking_budget if first_w else '기본값',
                'ai_target': first_w.ai_target if first_w else 0,
                'raw': False,
                'dicts': {},
            },
            'chunks': unified_chunks,
        })

    async def finalize_job(job):
        async with finalize_lock:
            json_saved = False
            try:
                save_translation_json(
                    job.translated_parts,
                    job.original_chunks,
                    job.max_chars,
                    job.json_title,
                    job.json_path,
                    raw=job.raw,
                    br_start=first_br,
                    thinking_budget=first_tb
                )
                json_saved = True
            except Exception as e:
                if log_callback and not (check_i and check_i()):
                    log_callback(f'[{job.title}] JSON 저장 실패: {e}')

            if job.ignored or _is_stopped(check, check_i):
                if log_callback and not (check_i and check_i()):
                    log_callback(f'[{job.title}] 중지됨 → EPUB 변환을 생략합니다.')
                return

            final_result = '\n\n'.join(p for p in job.translated_parts if p)

            if job.raw and job.raw_txt_info:
                try:
                    txt_path, r_title = job.raw_txt_info
                    if not _is_stopped(check, check_i):
                        await asyncio.to_thread(save_translation_txt, job.translated_parts, r_title, txt_path)
                except Exception as e:
                    if log_callback and not (check_i and check_i()):
                        log_callback(f'[{job.title}] RAW TXT 저장 실패: {e}')

            saved_path = job.json_path if (json_saved and os.path.exists(job.json_path)) else (job.json_path if json_saved else '')
            job.saved_json_path = saved_path

            if job.on_completed and saved_path and not _is_stopped(check, check_i):
                try:
                    await asyncio.to_thread(job.on_completed, saved_path)
                except Exception as e:
                    if log_callback and not (check_i and check_i()):
                        log_callback(f'[{job.title}] 자동 검사 중 오류: {e}')

            if job.epub_text_builder and not _is_stopped(check, check_i):
                try:
                    epub_source = final_result
                    if saved_path and os.path.exists(saved_path):
                        try:
                            import json as _json
                            with open(saved_path, 'r', encoding='utf-8') as jf:
                                jdata = _json.load(jf)
                            updated_parts = [
                                jdata.get(str(i))
                                for i in range(len(job.items))
                                if jdata.get(str(i))
                            ]
                            if updated_parts:
                                epub_source = '\n\n'.join(updated_parts)
                        except Exception:
                            pass
                    epub_text = job.epub_text_builder(epub_source)
                    if not _is_stopped(check, check_i):
                        epub_ok = await asyncio.to_thread(down.create_epub_from_merged_txt, txt_value=epub_text, RAW=job.raw)
                        if log_callback and not (check_i and check_i()):
                            if epub_ok:
                                log_callback(f'[{job.title}] EPUB 생성 완료')
                            else:
                                log_callback(f'[{job.title}] 오류: EPUB 생성 실패 (본문 없음 또는 변환 오류)')
                except Exception as e:
                    job.epub_error = str(e)
                    if log_callback and not (check_i and check_i()):
                        log_callback(f'[{job.title}] 오류: EPUB 생성 실패 ({e})')

    def _schedule_finalize(job):
        task = asyncio.create_task(finalize_job(job))
        finalize_tasks.append(task)

    async def process_item(job, pos, item, worker):
        nonlocal completed_count
        job_total = len(job.items)
        g_idx = getattr(item, 'global_idx', item.idx)
        if _is_stopped(check, check_i):
            if log_callback and not (check_i and check_i()):
                log_callback(f'[{job.title}] [{g_idx}] 중지: 대기 중인 청크 건너뜀')
            return

        file_path = f'{job.ai_dir}/{item.idx}.txt'

        if item.check_disk_cache and os.path.exists(file_path):
            try:
                with open(file_path, 'r', encoding='utf-8') as f:
                    saved_text = f.read()
                if saved_text and not saved_text.startswith('[번역 실패'):
                    if log_callback and not (check_i and check_i()):
                        log_callback(f'[{job.title}] [{g_idx} - {worker.model_name}] 이미 저장된 파일 존재 → 건너뜀')
                    if chunk_callback:
                        chunk_callback({'type': 'status', 'session_id': batch_id, 'idx': g_idx, 'status': '완료', 'result': saved_text})
                    should_finalize = False
                    async with lock:
                        job.translated_parts[pos] = saved_text
                        job.original_chunks[pos] = item.orig_text
                        job.remaining -= 1
                        should_finalize = (job.remaining == 0)
                        completed_count += 1
                        if progress_callback and not (check_i and check_i()):
                            progress_callback(completed_count, total_items, f'{completed_count}/{total_items} 청크 완료')
                    if should_finalize:
                        _schedule_finalize(job)
                    return
            except Exception:
                pass

        result_ignore_back = False
        should_finalize = False
        try:
            if _is_stopped(check, check_i):
                return

            if item.pre_translated is not None:
                if log_callback and not (check_i and check_i()):
                    log_callback(f'[{job.title}] [{g_idx} - {worker.model_name}] 기존 번역 청크 통과')
                result_text = item.pre_translated
            else:
                if chunk_callback:
                    chunk_callback({'type': 'status', 'session_id': batch_id, 'idx': g_idx, 'status': '진행중'})
                if item.log_extra and log_callback and not (check_i and check_i()):
                    log_callback(f'[{job.title}] {item.log_extra}')

                result_text, result_lines, result_ignore = await translate_chunk_safe_async(
                    chunk=item.source_text,
                    model_name=worker.model_name,
                    safety_settings=safety_settings,
                    rate_limiter=worker.rate_limiter,
                    temperature=worker.temperature,
                    log_callback=log_callback,
                    chunk_idx=g_idx,
                    raw=job.raw,
                    dicts=job.dicts,
                    check=check,
                    check_i=check_i,
                    br_start=worker.br_start,
                    isno_x=worker.isno_x,
                    thinking_budget=worker.thinking_budget,
                    ai_target=worker.ai_target,
                    semaphore=worker.semaphore,
                    concurrency=max(1, min(worker.max_concurrent, pending_items or total_items)) if int(worker.ai_target) == int(AiTarget.PLAYGROUND) else worker.max_concurrent,
                    session_id=batch_id
                )

                if result_ignore or result_text is None or _is_stopped(check, check_i):
                    result_ignore_back = True
                    async with lock:
                        job.ignored = True
                    return

            _is_stopped(check, check_i)

            try:
                with open(file_path, 'w', encoding='utf-8') as f:
                    f.write(result_text)
            except Exception as save_err:
                if log_callback and not (check_i and check_i()):
                    log_callback(f'[{job.title}] [{g_idx}번 청크] 파일 저장 실패: {save_err}')

            async with lock:
                job.translated_parts[pos] = result_text
                job.original_chunks[pos] = item.orig_text
                job.remaining -= 1
                should_finalize = (job.remaining == 0)

            if _is_stopped(check, check_i):
                result_ignore_back = True
                async with lock:
                    job.ignored = True
                return

            if chunk_callback:
                chunk_callback({'type': 'status', 'session_id': batch_id, 'idx': g_idx, 'status': '완료', 'result': result_text})
            if item.pre_translated is None and log_callback and not (check_i and check_i()):
                log_callback(f'[{job.title}] [{item.idx}/{job_total}] [{worker.model_name}] 청크 번역 완료: 성공')

        except (ForceStopException, asyncio.CancelledError):
            result_ignore_back = True
            raise ForceStopException()
        except Exception as e:
            if chunk_callback:
                chunk_callback({'type': 'status', 'session_id': batch_id, 'idx': g_idx, 'status': '오류', 'result': str(e)})
            if log_callback and not (check_i and check_i()):
                log_callback(f'[{job.title}] └ [{g_idx}번 청크] [{worker.model_name}] 번역 최종 실패: {e}')

            if item.on_error == 'novel':
                err_text = f"""
+---+

[번역 실패: {item.idx}번째 청크]

error+---+

error 청크 next

"""
                async with lock:
                    job.translated_parts[pos] = err_text
                    job.original_chunks[pos] = item.orig_text
                    job.remaining -= 1
                    should_finalize = (job.remaining == 0)

                try:
                    error_path = f'{job.ai_dir}/{item.idx}_error.txt'
                    with open(error_path, 'w', encoding='utf-8') as f:
                        f.write(item.source_text)
                except Exception:
                    pass
            else:
                result_text = item.source_text
                try:
                    with open(file_path, 'w', encoding='utf-8') as f_out:
                        f_out.write(result_text)
                except Exception:
                    pass
                async with lock:
                    job.translated_parts[pos] = result_text
                    job.original_chunks[pos] = item.orig_text
                    job.remaining -= 1
                    should_finalize = (job.remaining == 0)

        finally:
            if check_i and check_i():
                result_ignore_back = True

            if not result_ignore_back and not (check_i and check_i()):
                async with lock:
                    completed_count += 1
                    if progress_callback:
                        progress_callback(completed_count, total_items, f'{completed_count}/{total_items} 청크 완료')

            if should_finalize and not result_ignore_back and not _is_stopped(check, check_i):
                _schedule_finalize(job)

    async def model_worker(worker, worker_number):
        while True:
            if _is_stopped(check, check_i):
                return
            try:
                job, pos, item = queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            try:
                await process_item(job, pos, item, worker)
            finally:
                queue.task_done()

    await run_worker_pool(workers, model_worker, check_i)
    if finalize_tasks:
        await asyncio.gather(*finalize_tasks, return_exceptions=True)
    _is_stopped(check, check_i)

    return [job.saved_json_path for job in jobs if job.saved_json_path]
