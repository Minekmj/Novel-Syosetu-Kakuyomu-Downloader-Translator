from PySide6.QtWidgets import QMainWindow, QWidget, QVBoxLayout, QMessageBox, QApplication, QLineEdit
from PySide6.QtCore import QEvent, QTimer, Qt
from PySide6.QtGui import QIcon

from system.data import load_data
import main.thread_pyqt as thread_pyqt
import UI.trans_view as trans_view
import glossary.glossary_manager as glossary_manager
import qr.qr_view as qr_view
import recommend.recommend as recommend
import news
from system.src import resource_path
import system.v as vsc

from .custom_widgets import SmoothScrollArea
from .row_widget import AddressRowWidget
from .ui_components import (
    HomeHeaderBar, SiteSearchBar, UrlInputBar,
    ListControlBar, DownloadBottomBar
)
from .download_manager import DownloadManager
from .list_service import (
    normalize_site_url, filter_and_sort_rows,
    save_novel_entry, delete_novel_entry
)
from .handlers import (
    init_system_config, check_app_version,
    handle_settings_dialog, convert_txt_to_epub_flow
)

class MainWindow(QMainWindow):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.row_widgets = []
        self._selected_rows = []
        self.newly_added_widget = None
        self._author_news_dialog = None

        self.setWindowTitle(f"MINE DOWNLOADER - {vsc.V}")
        self.resize(1000, 750)
        self.setMinimumSize(820, 600)
        self.setWindowIcon(QIcon(resource_path("main.ico")))

        self._setup_ui()
        if QApplication.instance():
            QApplication.instance().installEventFilter(self)
        self._setup_services()
        self._load_initial_data()

    def _setup_ui(self):
        main_widget = QWidget()
        self.setCentralWidget(main_widget)

        self.main_layout = QVBoxLayout(main_widget)
        self.main_layout.setContentsMargins(24, 22, 24, 24)
        self.main_layout.setSpacing(12)

        self.header_bar = HomeHeaderBar(self)
        self.header_bar.reco_clicked.connect(lambda: recommend.NovelRecommendDialog(self).show())
        self.header_bar.author_news_clicked.connect(self.open_author_news_dialog)
        self.header_bar.gloss_clicked.connect(lambda: glossary_manager.GlossaryManagerDialog(self).show())
        self.header_bar.epub_clicked.connect(lambda: convert_txt_to_epub_flow(self, self.header_bar.epub_btn))
        self.header_bar.trans_clicked.connect(lambda: trans_view.TranslateDialog(self).show())
        self.header_bar.qr_clicked.connect(lambda: qr_view.QRViewDialog(self).show())
        self.header_bar.setting_clicked.connect(lambda: handle_settings_dialog(self))
        self.main_layout.addWidget(self.header_bar)

        self.site_search_bar = SiteSearchBar(self, self)
        self.main_layout.addWidget(self.site_search_bar)

        self.url_bar = UrlInputBar(self)
        self.url_bar.submitted.connect(self.add_address_row)
        self.main_layout.addWidget(self.url_bar)

        self.control_bar = ListControlBar(self)
        self.control_bar.filter_changed.connect(self.apply_filter_and_sort)
        self.control_bar.sort_changed.connect(self.on_sort_changed)
        self.control_bar.refresh_clicked.connect(self.refresh_all_rows)
        self.control_bar.bulk_download_clicked.connect(self.download_selected_rows)
        self.main_layout.addWidget(self.control_bar)

        self.scroll_area = SmoothScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.scroll_widget = QWidget()
        self.scroll_widget.setObjectName("tag_container")

        self.rows_layout = QVBoxLayout(self.scroll_widget)
        self.rows_layout.setContentsMargins(0, 4, 8, 8)
        self.rows_layout.setSpacing(8)
        self.rows_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        self.scroll_area.setWidget(self.scroll_widget)
        self.main_layout.addWidget(self.scroll_area, 1)

        self.bottom_bar = DownloadBottomBar(self)
        self.main_layout.addWidget(self.bottom_bar)
        self.bottom_bar.hide()

        self.main_address_edit = self.url_bar.address_edit
        self.add_btn = self.url_bar.add_btn
        self.search_edit = self.control_bar.search_edit
        self.sort_combo = self.control_bar.sort_combo
        self.refresh_btn = self.control_bar.refresh_btn
        self.filter_chk = self.control_bar.filter_chk
        self.epub_btn = self.header_bar.epub_btn

        self.is_first_massage = AddressRowWidget("")
        self.is_first_massage.hide()
        self.rows_layout.addWidget(self.is_first_massage)

    def _setup_services(self):
        self.download_manager = DownloadManager(self, self.bottom_bar)

        self.refresh_timer = QTimer(self)
        self.refresh_timer.setSingleShot(True)
        self.refresh_timer.timeout.connect(lambda: self.refresh_btn.setEnabled(True))

        self.click_watcher = thread_pyqt.ClickWatcher()
        self.click_watcher.update_address.connect(self.main_address_edit.setText)
        self.click_watcher.add_address.connect(self.add_address_row)
        self.click_watcher.start()

    def _load_initial_data(self):
        init_system_config()
        self.load_widgets_from_json()
        check_app_version(self)

    def add_download_task(self, task):
        self.download_manager.add_task(task)

    def check_all_fetched(self):
        if not self.row_widgets:
            return
        if not any(r.is_loading for r in self.row_widgets):
            self.refresh_timer.start(1000)

    def refresh_all_rows(self):
        if not self.row_widgets:
            return
        self.refresh_btn.setEnabled(False)
        self.refresh_timer.stop()
        for row in self.row_widgets:
            row.start_async_fetch()

    def on_sort_changed(self):
        self.newly_added_widget = None
        self.apply_filter_and_sort()

    def apply_filter_and_sort(self):
        query = self.search_edit.text().strip().lower()
        mode = self.sort_combo.currentIndex()
        only_rem = self.filter_chk.isChecked()

        visible_widgets = filter_and_sort_rows(
            self.row_widgets, query, mode, only_rem, self.newly_added_widget
        )
        for row in visible_widgets:
            self.rows_layout.addWidget(row)

    def load_widgets_from_json(self):
        data = load_data()
        items = data.get("list", {})

        for title, item in items.items():
            row = AddressRowWidget(
                item.get("src", ""),
                title_text=title,
                parent=self,
                last=item.get("down", "0"),
                down_time=item.get("down_time", "0"),
                act_massage=item.get("act_masseage", ""),
                title_raw_text=item.get("original_title", ""),
                main_window=self
            )
            row.del_btn.clicked.connect(lambda _, r=row: self.delete_row(r))
            row.status_updated.connect(self.apply_filter_and_sort)
            row.fetch_finished.connect(self.check_all_fetched)
            row.ctrl_toggled.connect(self._on_row_ctrl_toggled)
            row.plain_clicked.connect(self._clear_row_selection)

            self.rows_layout.addWidget(row)
            self.row_widgets.append(row)

        if not self.row_widgets:
            self.is_first_massage.show()
        else:
            self.is_first_massage.hide()

        self.apply_filter_and_sort()

    def add_address_row(self):
        url = normalize_site_url(self.main_address_edit.text())
        if not url:
            return

        data = load_data()
        if any(item.get("src") == url for item in data.get("list", {}).values()):
            QMessageBox.warning(self, "알림", "이미 등록된 주소입니다.")
            self.main_address_edit.clear()
            return

        self.main_address_edit.setEnabled(False)
        self.add_btn.setEnabled(False)
        self.add_btn.setText("...")
        QApplication.processEvents()

        temp_row = AddressRowWidget(url, main_window=self)
        title_text = temp_row.title_text

        save_novel_entry(title_text, url, original_title=temp_row.title_raw_text)

        self.main_address_edit.clear()
        self.main_address_edit.setEnabled(True)
        self.add_btn.setEnabled(True)
        self.add_btn.setText("추가")

        row = temp_row
        row.setParent(self)
        row.del_btn.clicked.connect(lambda _, r=row: self.delete_row(r))
        row.status_updated.connect(self.apply_filter_and_sort)
        row.fetch_finished.connect(self.check_all_fetched)

        self.refresh_btn.setEnabled(False)
        self.refresh_timer.stop()

        self.row_widgets.insert(0, row)
        self.newly_added_widget = row
        self.is_first_massage.hide()

        if self.search_edit.text():
            self.search_edit.blockSignals(True)
            self.search_edit.clear()
            self.search_edit.blockSignals(False)

        self.apply_filter_and_sort()
        self.scroll_area.target_scroll_value = 0
        self.scroll_area.verticalScrollBar().setValue(0)

        QMessageBox.information(self, "완료", "주소가 성공적으로 추가되었습니다.")

    def delete_row(self, row_widget):
        if self.newly_added_widget == row_widget:
            self.newly_added_widget = None

        self.download_manager.remove_tasks_by_widget(row_widget)
        delete_novel_entry(row_widget.title_text)

        if row_widget in self._selected_rows:
            self._selected_rows.remove(row_widget)
        if row_widget in self.row_widgets:
            self.row_widgets.remove(row_widget)

        if not self.row_widgets:
            self.is_first_massage.show()

        row_widget.deleteLater()
        self.check_all_fetched()

    def closeEvent(self, event):
        thread_pyqt.STOP_CLICK = True
        self.click_watcher.stop()
        try:
            from ai.models.playground import PlaygroundModel
            PlaygroundModel.force_stop_all()
        except Exception:
            pass
        super().closeEvent(event)
        QApplication.quit()

    def _update_bulk_buttons(self, show_if_selected: bool = True):
        count = len(self._selected_rows)
        if count > 0 and show_if_selected:
            self.control_bar.bulk_download_btn.setText(f"전체 다운로드 ({count})")
            self.control_bar.bulk_download_btn.show()
        else:
            self.control_bar.bulk_download_btn.hide()

    def _on_row_ctrl_toggled(self, row_widget):
        if row_widget in self._selected_rows:
            self._selected_rows.remove(row_widget)
            row_widget.set_selected(False)
        else:
            self._selected_rows.append(row_widget)
            row_widget.set_selected(True)

        if not self._selected_rows:
            self._update_bulk_buttons(False)
        elif not (QApplication.keyboardModifiers() & Qt.KeyboardModifier.ControlModifier):
            self._update_bulk_buttons(True)

    def _clear_row_selection(self, _row=None):
        for r in self._selected_rows:
            r.set_selected(False)
        self._selected_rows.clear()
        self._update_bulk_buttons(False)

    def delete_selected_rows(self):
        if not self._selected_rows:
            return
        count = len(self._selected_rows)
        reply = QMessageBox.question(
            self,
            "선택 삭제",
            f"선택한 {count}개 작품을 목록에서 삭제하시겠습니까?",
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        targets = list(self._selected_rows)
        self._clear_row_selection()
        for row in targets:
            self.delete_row(row)

    def download_selected_rows(self):
        if not self._selected_rows:
            return
        import down.down as down
        targets = list(self._selected_rows)
        self._clear_row_selection()
        for row in targets:
            end_str = str(row.now).strip()
            if not end_str.isdigit():
                try:
                    res = down.downin.CheckNewNumber(row.site_url)
                    if isinstance(res, (list, tuple)) and res:
                        end_str = str(res[0]).strip()
                    else:
                        end_str = str(res).strip()
                except Exception:
                    end_str = ""
            if not end_str.isdigit():
                continue
            end_num = max(1, int(end_str))
            start_num = int(row.last) + 1 if str(row.last).isdigit() else 1
            if start_num < 1:
                start_num = 1
            if start_num > end_num:
                start_num = end_num
            task = {
                "site_url": row.site_url,
                "title_text": row.title_text,
                "start": str(start_num),
                "end": str(end_num),
                "act_massage": row.act_massage,
                "raw_title": row.title_raw_text,
                "row_widget": row,
            }
            self.add_download_task(task)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.KeyRelease and event.key() == Qt.Key.Key_Control:
            self._update_bulk_buttons(bool(self._selected_rows))
        elif event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Delete:
            if self._selected_rows and not isinstance(QApplication.focusWidget(), QLineEdit):
                self.delete_selected_rows()
        elif event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            if self._selected_rows:
                self._clear_row_selection()
        elif event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            if self._selected_rows and not (event.modifiers() & Qt.KeyboardModifier.ControlModifier):
                if obj in (self.scroll_widget, self.scroll_area.viewport()):
                    self._clear_row_selection()
        return super().eventFilter(obj, event)

    def open_author_news_dialog(self):
        if self._author_news_dialog is None:
            self._author_news_dialog = news.AuthorNewsDialog(self)
        self._author_news_dialog.show()
        self._author_news_dialog.raise_()
        self._author_news_dialog.activateWindow()

    def closeEvent(self, event):
        if self._author_news_dialog is not None:
            self._author_news_dialog.close()
        super().closeEvent(event)
