import re
from collections import deque
from datetime import datetime
from urllib.parse import urlparse
from PySide6.QtWidgets import QMessageBox
import down.down as down
from system.data import open_folder, save_data, load_data, should_open_folder_on_download
import main.thread_pyqt as thread_pyqt
from .custom_widgets import ThreadProgressBridge


def _get_site_key(url):
    try:
        host = urlparse(str(url or "")).netloc.lower()
    except Exception:
        host = ""
    if "syosetu.com" in host:
        return "syosetu.com"
    if "kakuyomu.jp" in host:
        return "kakuyomu.jp"
    if "syosetu.org" in host:
        return "syosetu.org"
    return host or "default"


class DownloadManager:
    def __init__(self, window, bottom_bar):
        self.window = window
        self.bottom_bar = bottom_bar
        self.queue = deque()
        self.active_tasks = {}
        self._running_threads = set()

    def add_task(self, task):
        row_widget = task.get("row_widget")
        if row_widget:
            row_widget.set_download_state("대기", False)
        self.queue.append(task)
        self.update_ui()
        self.process_next()

    def process_next(self):
        if not self.queue:
            self.update_ui()
            return

        remaining = deque()
        while self.queue:
            task = self.queue.popleft()
            site_key = _get_site_key(task.get("site_url", ""))
            if site_key in self.active_tasks:
                remaining.append(task)
                continue
            self._start_task(site_key, task)

        self.queue = remaining
        self.update_ui()

    def _start_task(self, site_key, task):
        site_url = task["site_url"]
        start = task["start"]
        end = task["end"]
        title_text = task["title_text"]
        act_massage = task["act_massage"]
        row_widget = task["row_widget"]
        raw_title = task["raw_title"]

        if row_widget:
            row_widget.set_download_state("다운 중...", False)

        bridge = ThreadProgressBridge()
        bridge.progress_updated.connect(lambda text, sk=site_key: self.on_progress(sk, text))

        worker = thread_pyqt.DownloadThread(
            site_url, start, end, bridge, title_text, act_massage, raw_title
        )
        self._running_threads.add(worker)

        def _cleanup(w=worker):
            self._running_threads.discard(w)
            w.deleteLater()

        worker.finished.connect(_cleanup)
        worker.finished_signal.connect(
            lambda success, err_msg, sk=site_key, t=task: self.on_finished(sk, success, err_msg, t)
        )

        self.active_tasks[site_key] = {
            "task": task,
            "thread": worker,
            "bridge": bridge,
        }
        self.bottom_bar.add_or_update_task(site_key, title_text, start, end)
        worker.start()

    def on_progress(self, site_key, text):
        match = re.search(r"(\d+(\.\d+)?)%", text)
        val = int(float(match.group(1))) if match else None
        self.bottom_bar.update_task_progress(site_key, text, val)

    def on_finished(self, site_key, success, err_msg, task):
        start = task["start"]
        end = task["end"]
        title_text = task["title_text"]
        row_widget = task["row_widget"]

        self.active_tasks.pop(site_key, None)
        self.bottom_bar.remove_task(site_key)

        if row_widget:
            row_widget.set_download_state("다운로드", True)

        if success:
            nums = [int(v) for v in [start, end] if str(v).isdigit()]
            now_time_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            if nums:
                max_num = max(nums)
                data = load_data()
                if title_text in data.get("list", {}):
                    data["list"][title_text]["down"] = str(max_num)
                    data["list"][title_text]["down_time"] = now_time_str
                    save_data(data)

            if row_widget:
                row_widget.update_download_info(end, now_time_str)

            if should_open_folder_on_download():
                target_folder = down.downin.base_data.OUTFOLDER
                open_folder(target_folder if (target_folder.endswith("\\") or target_folder.endswith("/")) else (target_folder + "/"))
        else:
            QMessageBox.critical(self.window, "오류", f"[{title_text}] 다운로드 실패:\n{err_msg}")

        self.process_next()

    def remove_tasks_by_widget(self, row_widget):
        self.queue = deque([t for t in self.queue if t.get("row_widget") != row_widget])
        self.update_ui()

    def update_ui(self):
        queue_count = len(self.queue)
        self.bottom_bar.update_queue_count(queue_count)
        if queue_count > 0 or len(self.active_tasks) > 0:
            self.bottom_bar.show()
        else:
            self.bottom_bar.hide()
