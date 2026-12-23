import os
import re
import webbrowser
from PySide6.QtWidgets import (
    QWidget, QFrame, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QSizePolicy, QMenu,
    QMessageBox, QApplication
)
from PySide6.QtCore import Qt, Signal, QTimer
from PySide6.QtGui import QAction

import down.down as down
from app_state import state
from system.data import load_data, save_data, open_folder, open_external_url
import main.thread_pyqt as thread_pyqt
from .dialogs import EditTitleDialog, EditTitleRawDialog, EditActDialog, DownloadDetailDialog

_ACTIVE_ROW_WORKERS = set()


def _track_row_worker(worker, shadowed_finished=False):
    _ACTIVE_ROW_WORKERS.add(worker)

    def _cleanup(*_args, w=worker):
        if w.isRunning():
            QTimer.singleShot(50, lambda ww=w: _cleanup(w=ww))
            return
        _ACTIVE_ROW_WORKERS.discard(w)
        w.deleteLater()

    if shadowed_finished:
        worker.finished.connect(lambda *_args, w=worker: QTimer.singleShot(50, lambda ww=w: _cleanup(w=ww)))
    else:
        worker.finished.connect(_cleanup)


class AddressRowWidget(QWidget):
    status_updated = Signal()
    fetch_finished = Signal()
    ctrl_toggled = Signal(object)
    plain_clicked = Signal(object)

    def __init__(self, site_url, title_text=None, parent=None, last="0", down_time="0", act_massage="", title_raw_text="", main_window=None):
        super().__init__(parent)
        self.site_url = site_url
        self.main_window = main_window
        self.last = "0" if last == "" else last
        self.down_time = "0" if not down_time else down_time
        self.now = "-"
        self.time = ""
        self.act_massage = act_massage
        self.is_loading = False
        self.is_selected = False

        self.title_raw_text = title_raw_text
        self.is_empty = not site_url
        self._raw_title_worker = None

        if self.is_empty:
            self.title_text = ""
        elif title_text:
            self.title_text = title_text
        else:
            try:
                self.title_text = down.downin.CheckTitle(self.site_url)
            except Exception:
                self.title_text = "제목을 가져올 수 없습니다"
            if not self.title_raw_text:
                try:
                    self.title_raw_text = str(down.downin.CheckTitle_Raw(self.site_url) or "").strip()
                except Exception:
                    self.title_raw_text = ""

        self.init_ui()

    def init_ui(self):
        self.main_frame = QFrame()
        self.main_frame.setObjectName("CardFrame")

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 2, 0, 2)
        main_layout.addWidget(self.main_frame)

        if self.is_empty:
            card_layout = QVBoxLayout(self.main_frame)
            card_layout.setContentsMargins(20, 24, 20, 24)
            card_layout.setSpacing(6)
            card_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

            welcome_lbl = QLabel("처음 오셨나요?")
            welcome_lbl.setObjectName("title_lbl")
            welcome_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

            guide_lbl = QLabel("URL을 입력하여 직접 추가하시거나\n작품을 검색해서 추가하여 당신만의 목록을 만드세요!")
            guide_lbl.setObjectName("url_lbl")
            guide_lbl.setWordWrap(True)
            guide_lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            guide_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            guide_lbl.setMinimumWidth(0)
            guide_lbl.setStyleSheet("""
                                    font-size: 13px;
                                    font-weight: 570;
                                    """)

            card_layout.addWidget(welcome_lbl)
            card_layout.addWidget(guide_lbl)
            return

        card_layout = QHBoxLayout(self.main_frame)
        card_layout.setContentsMargins(16, 12, 16, 12)
        card_layout.setSpacing(16)

        info_layout = QVBoxLayout()
        info_layout.setSpacing(4)
        info_layout.setAlignment(Qt.AlignmentFlag.AlignVCenter)

        self.title_lbl = QLabel(self.title_text)
        self.title_lbl.setObjectName("title_lbl")
        self.title_lbl.setMinimumWidth(50)
        self.title_lbl.setSizePolicy(QSizePolicy.Policy.MinimumExpanding, QSizePolicy.Policy.Preferred)

        sub_layout = QHBoxLayout()
        sub_layout.setSpacing(12)
        sub_layout.setAlignment(Qt.AlignmentFlag.AlignLeft)

        self.new_and_now = QLabel("조회 중...")
        self.new_and_now.setObjectName("new_and_now")

        url_lbl = QLabel(self.site_url)
        url_lbl.setObjectName("url_lbl")
        url_lbl.setMinimumWidth(50)
        url_lbl.setSizePolicy(QSizePolicy.Policy.MinimumExpanding, QSizePolicy.Policy.Preferred)

        sub_layout.addWidget(self.new_and_now)
        sub_layout.addWidget(url_lbl)
        sub_layout.addStretch()

        info_layout.addWidget(self.title_lbl)
        info_layout.addLayout(sub_layout)

        button_layout = QHBoxLayout()
        button_layout.setSpacing(8)
        button_layout.setAlignment(Qt.AlignmentFlag.AlignVCenter)

        self.select_btn = QPushButton("다운로드")
        self.select_btn.setObjectName("secondaryBtn")
        self.select_btn.setFixedSize(95, 32)
        self.select_btn.clicked.connect(self.open_detail_dialog)

        self.del_btn = QPushButton("삭제")
        self.del_btn.setFixedSize(65, 32)
        self.del_btn.setObjectName("del")
        self.del_btn.hide()

        button_layout.addWidget(self.select_btn)
        button_layout.addWidget(self.del_btn)

        card_layout.addLayout(info_layout, stretch=1)
        card_layout.addLayout(button_layout)

        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self.show_context_menu)
        self.start_async_fetch()
        if not self.title_raw_text:
            self.start_raw_title_fetch()

    def start_raw_title_fetch(self):
        if self.is_empty or self.title_raw_text:
            return
        if self._raw_title_worker is not None and self._raw_title_worker.isRunning():
            return
        worker = thread_pyqt.FetchRawTitleWorker(self.site_url)
        self._raw_title_worker = worker
        _track_row_worker(worker, shadowed_finished=False)
        worker.title_fetched.connect(self._on_raw_title_fetched)
        worker.start()

    def _on_raw_title_fetched(self, raw_title):
        raw_title = str(raw_title or "").strip()
        if not raw_title:
            return
        self.title_raw_text = raw_title
        data = load_data()
        if "list" in data and self.title_text in data["list"]:
            if data["list"][self.title_text].get("original_title") != raw_title:
                data["list"][self.title_text]["original_title"] = raw_title
                save_data(data)

    def start_async_fetch(self):
        if self.is_empty:
            return
        self.is_loading = True
        self.new_and_now.setText("조회 중...")
        worker = thread_pyqt.FetchNewNumberWorker(self.site_url, True)
        self.worker = worker
        _track_row_worker(worker, shadowed_finished=True)
        worker.finished.connect(self.update_new_label)
        worker.start()

    def update_new_label(self, result_text):
        self.is_loading = False
        self.now = str(result_text[0])
        self.time = str(result_text[1]) if len(result_text) > 1 and result_text[1] else ""
        time_display = f" - {self.time}" if self.time else ""
        self.new_and_now.setText(f"{self.last} / {self.now} 화{time_display}")
        self.status_updated.emit()
        self.fetch_finished.emit()

    def update_download_info(self, last, down_time):
        self.last = str(last)
        self.down_time = str(down_time)
        time_display = f" - {self.time}" if self.time else ""
        self.new_and_now.setText(f"{self.last} / {self.now} 화{time_display}")
        self.status_updated.emit()

    def set_download_state(self, state_text, enabled=True):
        self.select_btn.setText(state_text)
        self.select_btn.setEnabled(enabled)

    def get_remaining_episodes(self):
        if self.now.isdigit() and self.last.isdigit():
            return max(0, int(self.now) - int(self.last))
        return 0

    def show_context_menu(self, pos):
        menu = QMenu(self)

        edit_title_action = QAction("제목 수정", self)
        edit_title_original_action = QAction("제목 수정 (원본)", self)
        act_massege_action = QAction("작가의 말 트리거 수정", self)
        copy_action = QAction("URL 복사", self)
        visit_action = QAction("브라우저 열기", self)
        backup_action = QAction("백업 바로가기", self)
        delete_action = QAction("삭제", self)

        edit_title_action.triggered.connect(self.open_edit_title_dialog)
        edit_title_original_action.triggered.connect(self.open_edit_title_original_dialog)
        act_massege_action.triggered.connect(self.open_edit_act_massege_dialog)
        copy_action.triggered.connect(lambda: QApplication.clipboard().setText(self.site_url))
        visit_action.triggered.connect(self.open_browser)
        backup_action.triggered.connect(self.open_backup_folder)
        delete_action.triggered.connect(self.del_btn.click)

        menu.addAction(edit_title_action)
        menu.addAction(edit_title_original_action)
        if "https://kakuyomu.jp/" in self.site_url:
            menu.addAction(act_massege_action)
        menu.addSeparator()
        menu.addAction(copy_action)
        menu.addAction(visit_action)
        menu.addAction(backup_action)
        menu.addSeparator()
        selected_rows = getattr(self.main_window, "_selected_rows", []) if self.main_window else []
        if selected_rows and self in selected_rows:
            bulk_del_action = QAction(f"선택 삭제 ({len(selected_rows)}개)", self)
            bulk_del_action.triggered.connect(self.main_window.delete_selected_rows)
            menu.addAction(bulk_del_action)
        else:
            menu.addAction(delete_action)

        menu.exec(self.mapToGlobal(pos))

    def open_edit_title_dialog(self):
        dialog = EditTitleDialog(self.title_text, self)

        if dialog.exec():
            new_title = dialog.get_new_title()
            if not new_title or new_title == self.title_text:
                return

            data = load_data()

            if "list" in data and self.title_text in data["list"]:
                item_data = data["list"].pop(self.title_text)
                data["list"][new_title] = item_data

            dictionary = data.get("dictionary", {})

            if isinstance(dictionary, dict) and self.title_text in dictionary:
                if new_title in dictionary:
                    QMessageBox.warning(
                        self,
                        "알림",
                        f"'{new_title}'의 용어집이 이미 존재합니다."
                    )
                    return
                dictionary[new_title] = dictionary.pop(self.title_text)

            data["dictionary"] = dictionary
            save_data(data)

            self.title_text = new_title
            self.title_lbl.setText(new_title)

    def open_edit_title_original_dialog(self):
        data = load_data()
        if self.title_raw_text == "":
            base = down.downin.CheckTitle_Raw(self.site_url)
        else:
            base = data["list"][self.title_text].get("original_title", "")

        dialog = EditTitleRawDialog(base, self)

        if dialog.exec():
            new_title = dialog.get_new_title()
            if not new_title or new_title == base:
                return

            data = load_data()
            if "list" in data and self.title_text in data["list"]:
                data["list"][self.title_text]["original_title"] = new_title

            save_data(data)
            self.title_raw_text = new_title

    def open_edit_act_massege_dialog(self):
        dialog = EditActDialog(self.act_massage, self)

        if dialog.exec():
            new_massage = dialog.get_new_massage()
            data = load_data()

            if "list" in data and self.title_text in data["list"]:
                data["list"][self.title_text]["act_masseage"] = new_massage

            save_data(data)
            self.act_massage = new_massage

    def set_selected(self, selected: bool):
        self.is_selected = bool(selected)
        if hasattr(self, "main_frame"):
            self.main_frame.setStyleSheet("")
            self.main_frame.setProperty("selected", "true" if self.is_selected else "false")
            self.main_frame.style().unpolish(self.main_frame)
            self.main_frame.style().polish(self.main_frame)

    def mousePressEvent(self, event):
        if not self.is_empty and event.button() == Qt.MouseButton.LeftButton:
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                self.ctrl_toggled.emit(self)
                event.accept()
                return
            self.plain_clicked.emit(self)
        super().mousePressEvent(event)

    def open_browser(self):
        open_external_url(self.site_url)

    def open_detail_dialog(self):
        main_win = self.main_window if self.main_window else self.window()
        dialog = DownloadDetailDialog(
            self.site_url, self.title_text, self.last, self, self.now,
            self.act_massage, self, self.title_raw_text, main_win
        )
        dialog.show()

    def open_backup_folder(self):
        from site_web.down.utils import clean_raw_title
        raw_title = (self.title_raw_text or "").strip()
        if not raw_title:
            data = load_data()
            raw_title = (data.get("list", {}).get(self.title_text, {}).get("original_title", "") or "").strip()
        if not raw_title:
            try:
                raw_title = (down.downin.CheckTitle_Raw(self.site_url) or "").strip()
            except Exception:
                raw_title = ""
        if not raw_title:
            raw_title = self.title_text or ""

        r_book_title = clean_raw_title(raw_title)
        r_book_title = re.sub(r'[\\/:*?"<>|]', "_", r_book_title).strip()
        r_book_title = down.downin.base_data.sanitize_file_name(r_book_title)

        outfolder = state.get("minedown_setting_src", "./out/")
        backup_dir = os.path.join(outfolder, "list", r_book_title)
        if os.path.exists(backup_dir):
            open_folder(backup_dir)
        else:
            QMessageBox.information(
                self,
                "알림",
                f"백업 폴더가 아직 생성되지 않았습니다.\n경로: {backup_dir}"
            )
