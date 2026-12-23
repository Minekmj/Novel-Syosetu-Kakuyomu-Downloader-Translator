from app_state import state

import os
import re
import threading
import uuid
from typing import Optional

from PySide6.QtCore import QObject, QThread, Signal
from ai import AiRoute, AiTarget
import find.findsyou as findsyou
from recommend.suggestion import NovelRecommender
from trans.trans import Translator
import trans.trans_ai as trans_ai
from trans.trans_check_jp import JapaneseCheckCode
from trans.trans_ai_utils import inspect_json_japanese

DOWN = None
STOP_CLICK = False


class ClickWatcher(QObject):
    update_address = Signal(str)
    add_address = Signal()

    def __init__(self):
        super().__init__()
        self.stop_event = threading.Event()
        self.thread = None

    def start(self):
        self.stop_event.clear()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        while not self.stop_event.is_set():
            if STOP_CLICK:
                break
            if findsyou.detail_ui.click:
                url = findsyou.detail_ui.click_plus_url
                findsyou.detail_ui.click = False
                self.update_address.emit(url)
                self.add_address.emit()
            self.stop_event.wait(0.05)

    def stop(self):
        self.stop_event.set()
        if self.thread and self.thread.is_alive() and threading.current_thread() is not self.thread:
            self.thread.join(timeout=1)
        self.thread = None


class DownloadThread(QThread):
    finished_signal = Signal(bool, str)

    def __init__(self, site_url, start, end, label, title, act_massage, raw_title):
        super().__init__()
        self.site_url = site_url
        self.start_num = start
        self.end_num = end
        self.label = label
        self.title = title
        self.act_massage = act_massage
        self.raw_title = raw_title

    def run(self):
        try:
            DOWN.downin.Download(self.site_url, self.start_num, self.end_num, self.label, self.title, self.raw_title, self.act_massage)
            self.finished_signal.emit(True, "")
        except Exception as e:
            self.finished_signal.emit(False, str(e))


class EpubConvertThread(QThread):
    finished_signal = Signal(bool, str, str)

    def __init__(self, txt_paths):
        super().__init__()
        self.txt_paths = txt_paths

    def run(self):
        try:
            for path in self.txt_paths:
                DOWN.create_epub_from_merged_txt(path)

            output_dir = os.path.join(DOWN.downin.base_data.OUTFOLDER, "epub")
            self.finished_signal.emit(True, "EPUB 변환이 완료되었습니다.", output_dir)
        except Exception as e:
            self.finished_signal.emit(False, str(e), "")


class FetchNewNumberWorker(QThread):
    finished = Signal(tuple)
    _semaphore = threading.Semaphore(10)

    def __init__(self, site_url, use_have=False):
        super().__init__()
        self.site_url = site_url
        self.use_have = use_have

    def run(self):
        try:
            with FetchNewNumberWorker._semaphore:
                if self.use_have:
                    num, time = DOWN.downin.new_number(self.site_url, True)
                    self.finished.emit((str(num), time))
                else:
                    num = DOWN.downin.new_number(self.site_url)
                    self.finished.emit((str(num), ""))
        except Exception:
            self.finished.emit(("오류", ""))


class FetchRawTitleWorker(QThread):
    title_fetched = Signal(str)
    _semaphore = threading.Semaphore(5)

    def __init__(self, site_url):
        super().__init__()
        self.site_url = site_url

    def run(self):
        try:
            with FetchRawTitleWorker._semaphore:
                raw = DOWN.downin.CheckTitle_Raw(self.site_url) or ""
                self.title_fetched.emit(str(raw).strip())
        except Exception:
            self.title_fetched.emit("")


class TranslateThread(QThread):
    progress_changed = Signal(int, int, str)
    log_changed = Signal(str)
    chunk_changed = Signal(dict)
    finished_signal = Signal(bool, str, str)

    def __init__(
        self,
        file_path,
        model_name,
        rpm,
        temperature,
        max_concurrent,
        max_chars,
        dicts,
        check,
        check_i,
        br_start,
        isno_x,
        thinking_budget=None,
        ai_target=None,
        session_id=None
    ):
        super().__init__()
        self.file_path = file_path
        self.model_name = model_name
        self.rpm = rpm
        self.temperature = temperature
        self.max_concurrent = max_concurrent
        self.max_chars = max_chars
        self.dict = dicts
        self.check = check
        self.check_i = check_i
        self.br_start = br_start
        self.isno_x = isno_x
        self.thinking_budget = thinking_budget
        self.ai_target = ai_target
        self.session_id = session_id

    def _read_source_text_for_glossary(self, path):
        if not path or not os.path.exists(path):
            return ""
        try:
            if path.lower().endswith(".txt"):
                with open(path, "r", encoding="utf-8-sig") as f:
                    return f.read()
            if path.lower().endswith(".json"):
                import json as _json
                with open(path, "r", encoding="utf-8") as f:
                    data = _json.load(f)
                texts = []
                source_keys = {"original", "source", "japanese", "jp", "raw", "raw_text", "source_text", "original_text", "text"}
                def walk(value):
                    if isinstance(value, dict):
                        for key, child in value.items():
                            kl = str(key).lower()
                            if (kl in source_keys or kl.endswith("-j")) and isinstance(child, str) and child.strip():
                                texts.append(child)
                            elif isinstance(child, (dict, list)):
                                walk(child)
                    elif isinstance(value, list):
                        for child in value:
                            if isinstance(child, (dict, list)):
                                walk(child)
                walk(data)
                return "\n".join(texts)
        except Exception:
            pass
        return ""

    def _run_start_glossary(self, target_path, title, base_dict):
        from system.load_save import load_data, save_data
        data = load_data()
        enabled = bool(data.get("START_GLOSSARY_ENABLED", False))
        preset_name = str(data.get("START_GLOSSARY_PRESET", "") or "").strip()
        if not enabled or not preset_name:
            return base_dict
        presets = data.get("pre", {})
        if not isinstance(presets, dict) or preset_name not in presets:
            self.log_changed.emit(f"시작 용어집 프리셋을 찾을 수 없습니다: {preset_name}")
            return base_dict
        preset_data = presets[preset_name]
        models = preset_data.get("models") or preset_data.get("selected_models") or []
        if isinstance(models, dict):
            models = [models]
        if not models:
            return base_dict
        m = models[0] if isinstance(models[0], dict) else {"model": str(models[0])}
        model_name = str(m.get("model") or m.get("name") or "").strip()
        if not model_name:
            return base_dict
        rpm = int(m.get("rpm", 5) or 5)
        concurrency = int(m.get("concurrency", 1) or 1)
        ai_target = m.get("ai_target", AiRoute.detect_target(model_name))
        try:
            sg_percent = max(10, min(100, int(data.get("START_GLOSSARY_PERCENT", 20))))
        except (ValueError, TypeError):
            sg_percent = 20
        try:
            sg_chunk = max(1000, int(data.get("START_GLOSSARY_CHUNK", preset_data.get("max_chars", self.max_chars)) or 5000))
        except (ValueError, TypeError):
            sg_chunk = int(preset_data.get("max_chars", self.max_chars) or self.max_chars)
        all_text = self._read_source_text_for_glossary(target_path)
        if not all_text.strip():
            return base_dict
        def _is_stopped():
            return bool((self.check and self.check()) or (self.check_i and self.check_i()))
        if _is_stopped():
            return base_dict
        glossary_session_id = f"start_glossary_{uuid.uuid4().hex[:8]}"
        self.log_changed.emit(f"시작 용어집 추출 시작: {preset_name} / {model_name} / {sg_percent}% / {sg_chunk}")
        extracted = trans_ai.extract_glossary(
            all_text,
            paserent=sg_percent,
            chunk=sg_chunk,
            log_callback=lambda msg: self.log_changed.emit(f"[시작 용어집] {msg}"),
            model=model_name,
            RPM=rpm,
            ai_target=ai_target,
            session_id=glossary_session_id,
            check=_is_stopped,
            chunk_callback=self.chunk_changed.emit,
            max_concurrent=concurrency
        )
        if _is_stopped():
            return base_dict
        if not isinstance(extracted, dict) or not extracted:
            self.log_changed.emit("시작 용어집 추출 결과 없음")
            return base_dict
        merged = dict(base_dict) if isinstance(base_dict, dict) else {}
        added = 0
        for k, v in extracted.items():
            ks = str(k).strip()
            vs = str(v).strip()
            if ks and vs and ks not in merged:
                merged[ks] = vs
                added += 1
        if title:
            if not isinstance(data.get("dictionary"), dict):
                data["dictionary"] = {}
            saved = dict(data["dictionary"].get(title, {})) if isinstance(data["dictionary"].get(title), dict) else {}
            for k, v in extracted.items():
                ks = str(k).strip()
                vs = str(v).strip()
                if ks and vs and ks not in saved:
                    saved[ks] = vs
            data["dictionary"][title] = saved
            save_data(data)
        self.log_changed.emit(f"시작 용어집 병합 및 저장 완료: 추가 {added}개")
        return merged

    def _run_auto_check_for_json(self, json_path):
        F = bool(json_path) and str(state.get("minedown_setting_auto_check", False)).lower() in ("true", "1")
        if not F:
            return False
        self.log_changed.emit(f"일본어 잔존 자동 검사 및 수정 시작: {os.path.basename(json_path)}")
        result = inspect_json_japanese(json_path, ratio_threshold=0.0, char_count_threshold=1)
        is_change = JapaneseCheckCode(result, self.log_changed.emit)
        if is_change:
            try:
                import json as _json
                from trans.trans_ai.change_translator import _find_backup_dir
                bdir = _find_backup_dir(json_path, self.max_chars)
                if bdir and os.path.isdir(bdir) and os.path.isfile(json_path):
                    with open(json_path, "r", encoding="utf-8") as jf:
                        jdata = _json.load(jf)
                    for k, v in jdata.items():
                        if str(k).isdigit() and isinstance(v, str):
                            cpath = os.path.join(bdir, f"{int(k) + 1}.txt")
                            with open(cpath, "w", encoding="utf-8") as cf:
                                cf.write(v)
            except Exception as sync_err:
                self.log_changed.emit(f"백업 폴더 동기화 경고: {sync_err}")
        return is_change

    def run(self):
        try:
            def progress(done, total, message):
                self.progress_changed.emit(done, total, message)
                self.log_changed.emit(message)

            is_multi = isinstance(self.file_path, (list, tuple))
            self.log_changed.emit("=" * 60)
            if is_multi:
                self.log_changed.emit(f"다중 파일 ({len(self.file_path)}개)")
                for entry in self.file_path:
                    ep = entry["path"] if isinstance(entry, dict) else entry
                    self.log_changed.emit(f" - {ep}")
            else:
                self.log_changed.emit(f"파일: {self.file_path}")
            self.log_changed.emit(f"모델: {self.model_name}")
            self.log_changed.emit(f"RPM: {self.rpm}")
            self.log_changed.emit(f"Temperature: {self.temperature}")
            self.log_changed.emit(f"동시 작업수: {self.max_concurrent}")
            self.log_changed.emit(f"청크 글자수: {self.max_chars}")
            self.log_changed.emit(f"추론: {self.thinking_budget}")
            self.log_changed.emit("번역 작업 시작")
            self.log_changed.emit("=" * 60)
            
            json = ""

            if is_multi:
                file_entries = [
                    e if isinstance(e, dict) else {"path": e, "title": ""}
                    for e in self.file_path
                ]
                dicts_by_title = self.dict if isinstance(self.dict, dict) else {}
                for e in file_entries:
                    if self.check() or (self.check_i and self.check_i()):
                        break
                    et = e.get('title', '')
                    ep = e.get('path', '')
                    cur_d = dicts_by_title.get(et, {})
                    dicts_by_title[et] = self._run_start_glossary(ep, et, cur_d)
                if self.check() or (self.check_i and self.check_i()):
                    self.log_changed.emit("=" * 60)
                    self.log_changed.emit("번역 중지")
                    self.log_changed.emit("=" * 60)
                    self.finished_signal.emit(False, "번역이 중지 되었습니다.", "")
                    return

                def _on_multi_file_done(json_path):
                    if not self.check():
                        self._run_auto_check_for_json(json_path)

                trans_ai.TransAi_Multi(
                    file_entries,
                    max_chars=self.max_chars,
                    model_name=self.model_name,
                    rpm=self.rpm,
                    temperature=self.temperature,
                    max_concurrent=self.max_concurrent,
                    progress_callback=progress,
                    log_callback=self.log_changed.emit,
                    dicts_by_title=dicts_by_title,
                    check=self.check,
                    check_i=self.check_i,
                    br_start=self.br_start,
                    isno_x=self.isno_x,
                    thinking_budget=self.thinking_budget,
                    ai_target=self.ai_target,
                    session_id=self.session_id,
                    chunk_callback=self.chunk_changed.emit,
                    on_file_completed=_on_multi_file_done
                )
            elif self.file_path.lower().endswith(".json"):
                self.log_changed.emit("JSON 파일 감지 → 복원/재번역 모드")
                self.dict = self._run_start_glossary(self.file_path, os.path.splitext(os.path.basename(self.file_path))[0], self.dict)
                if self.check() or (self.check_i and self.check_i()):
                    self.log_changed.emit("=" * 60)
                    self.log_changed.emit("번역 중지")
                    self.log_changed.emit("=" * 60)
                    self.finished_signal.emit(False, "번역이 중지 되었습니다.", "")
                    return

                json = trans_ai.TransAi_From_Json(
                    self.file_path,
                    model_name=self.model_name,
                    rpm=self.rpm,
                    temperature=self.temperature,
                    max_concurrent=self.max_concurrent,
                    progress_callback=progress,
                    log_callback=self.log_changed.emit,
                    dicts=self.dict,
                    check=self.check,
                    check_i=self.check_i,
                    br_start=self.br_start,
                    isno_x=self.isno_x,
                    thinking_budget=self.thinking_budget,
                    ai_target=self.ai_target,
                    session_id=self.session_id,
                    chunk_callback=self.chunk_changed.emit
                )

            else:
                self.log_changed.emit("TXT 파일 감지 → 전체 번역 모드")

                with open(self.file_path, "r", encoding="utf-8") as f:
                    text = f.read()

                title_hint = text.splitlines()[0].strip() if text.splitlines() else ""
                if not title_hint or set(title_hint) == {"="}:
                    title_hint = os.path.splitext(os.path.basename(self.file_path))[0]
                self.dict = self._run_start_glossary(self.file_path, title_hint, self.dict)
                if self.check() or (self.check_i and self.check_i()):
                    self.log_changed.emit("=" * 60)
                    self.log_changed.emit("번역 중지")
                    self.log_changed.emit("=" * 60)
                    self.finished_signal.emit(False, "번역이 중지 되었습니다.", "")
                    return

                first_line = text.splitlines()[0].strip() if text.splitlines() else ""
                if first_line and set(first_line) == {"="}:
                    filepath = self.file_path
                    ff = os.path.basename(os.path.dirname(filepath))
                    filename = os.path.splitext(os.path.basename(filepath))[0]
                    if filename.startswith("["):
                        s = re.sub(r"^\[.*?[\]\"'\)]\s*", "", filename)
                    else:
                        s = filename
                    result = f"{ff}\n{s}\n(raw)\n+---+\n"
                    text = result + text

                json = trans_ai.TransAi_All(
                    text,
                    max_chars=self.max_chars,
                    model_name=self.model_name,
                    rpm=self.rpm,
                    temperature=self.temperature,
                    max_concurrent=self.max_concurrent,
                    progress_callback=progress,
                    log_callback=self.log_changed.emit,
                    dicts=self.dict,
                    check=self.check,
                    check_i=self.check_i,
                    br_start=self.br_start,
                    isno_x=self.isno_x,
                    thinking_budget=self.thinking_budget,
                    ai_target=self.ai_target,
                    session_id=self.session_id,
                    chunk_callback=self.chunk_changed.emit
                )

            if not self.check():
                if not is_multi and json != "":
                    if self._run_auto_check_for_json(json):
                        trans_ai.Change_file(json, self.max_chars, self.check, self.check_i)
                        self.log_changed.emit("일본어 자동 수정 후 EPUB 재생성 완료")

                output_dir = os.path.join(DOWN.downin.base_data.OUTFOLDER, "epub")
                self.log_changed.emit("=" * 60)
                self.log_changed.emit("번역 완료")
                self.log_changed.emit(f"출력 폴더: {output_dir}")
                self.log_changed.emit("=" * 60)
                self.finished_signal.emit(True, "번역이 완료되었습니다.", output_dir)
                    
            else:
                self.log_changed.emit("=" * 60)
                self.log_changed.emit("번역 중지")
                self.log_changed.emit("=" * 60)
                self.finished_signal.emit(False, "번역이 중지 되었습니다.", "")

        except Exception as e:
            import traceback
            error_text = traceback.format_exc()
            self.log_changed.emit("=" * 60)
            self.log_changed.emit("번역 중 오류 발생")
            self.log_changed.emit(error_text)
            self.log_changed.emit("=" * 60)
            self.finished_signal.emit(False, str(e), "")


class ModelLoadThread(QThread):
    finished = Signal(list, str)

    def __init__(self, api_key: str, ai_target: Optional[int] = None):
        super().__init__()
        self.api_key = api_key
        self.ai_target = ai_target

    def run(self):
        try:
            model_names = AiRoute.fetch_models(api_key=self.api_key, target=self.ai_target)
            self.finished.emit(model_names, "")
        except Exception as e:
            self.finished.emit([], str(e))


class GlossaryExtractThread(QThread):
    log_signal = Signal(str)
    chunk_signal = Signal(dict)
    finished_signal = Signal(dict, str)

    def __init__(self, all_text, paserent, chunk, model, rpm, parent=None, ai_target=None, session_id=None, check=None, max_concurrent=1):
        super().__init__(parent)
        self.all_text = all_text
        self.paserent = paserent
        self.chunk = chunk
        self.model = model
        self.rpm = rpm
        self.ai_target = ai_target
        self.session_id = session_id
        self.check = check
        self.max_concurrent = max(1, int(max_concurrent or 1))

    def run(self):
        try:
            def log_callback(text):
                self.log_signal.emit(str(text))

            self.log_signal.emit(
                f"AI 용어집 분석 시작 / 분석 비율: {self.paserent}% / 청크: {self.chunk}"
            )

            result = trans_ai.extract_glossary(
                self.all_text,
                paserent=self.paserent,
                chunk=self.chunk,
                log_callback=log_callback,
                model=self.model,
                RPM=self.rpm,
                ai_target=self.ai_target,
                session_id=self.session_id,
                check=self.check,
                chunk_callback=self.chunk_signal.emit,
                max_concurrent=self.max_concurrent
            )

            if not isinstance(result, dict):
                result = {}

            self.finished_signal.emit(result, "")

        except Exception as e:
            self.finished_signal.emit({}, str(e))


class TitleTranslateWorker(QThread):
    finished = Signal(str)

    def __init__(self, text: str):
        super().__init__()
        self.text = text

    def run(self):
        try:
            res = Translator(self.text, True)
            self.finished.emit(res)
        except Exception:
            self.finished.emit(self.text)


class RecommendWorker(QThread):
    log_signal = Signal(str, str)
    finished_signal = Signal(dict)
    error_signal = Signal(str)

    def __init__(
        self,
        api_key: str,
        model: str,
        condition: str,
        top_k: int,
        user_data: dict,
        ai_target: Optional[int] = None,
        session_id: Optional[str] = None,
        check=None,
        conversation_history=None
    ):
        super().__init__()
        self.api_key = api_key
        self.model = model
        self.condition = condition
        self.top_k = top_k
        self.user_data = user_data
        self.ai_target = ai_target
        self.session_id = session_id
        self.check = check
        self.conversation_history = list(conversation_history) if conversation_history else []
        self.recommender = None

    def run(self):
        try:
            if NovelRecommender is None:
                raise RuntimeError("NovelRecommender 모듈을 찾을 수 없습니다.")

            def log_callback(l_type: str, text: str):
                self.log_signal.emit(l_type, str(text))

            recommender = NovelRecommender(
                api_key=self.api_key,
                model=self.model,
                user_data=self.user_data,
                log=log_callback,
                ai_target=self.ai_target,
                conversation_history=self.conversation_history,
                check=self.check,
                session_id=self.session_id
            )
            self.recommender = recommender

            result = recommender.run_recommendation(
                top_k=self.top_k,
                user_custom_prompt=self.condition
            )
            self.finished_signal.emit(result)

        except Exception as e:
            self.error_signal.emit(str(e))