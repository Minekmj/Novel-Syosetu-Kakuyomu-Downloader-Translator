from system.BasicUi import ToggleSwitch
from PySide6.QtWidgets import (
    QWidget, QFrame, QHBoxLayout, QVBoxLayout,
    QLineEdit, QPushButton, QLabel, QComboBox,
    QCheckBox, QProgressBar, QSizePolicy
)
from PySide6.QtCore import Qt, Signal
import find.site_list as sl
import find.findsyou as findsyou
from .custom_widgets import MarqueeLabel

class HomeHeaderBar(QWidget):
    reco_clicked = Signal()
    author_news_clicked = Signal()
    gloss_clicked = Signal()
    epub_clicked = Signal()
    trans_clicked = Signal()
    qr_clicked = Signal()
    setting_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)
        layout.setAlignment(Qt.AlignmentFlag.AlignVCenter)

        app_title = QLabel("목록")
        app_title.setObjectName("app_title")
        layout.addWidget(app_title)
        layout.addStretch()

        def make_spacer():
            lbl = QLabel("‖")
            lbl.setObjectName("lbl_original_title")
            return lbl

        self.reco_bt = QPushButton("AI 작품 추천")
        self.reco_bt.setObjectName("secondaryBtn")
        self.reco_bt.clicked.connect(self.reco_clicked.emit)
        layout.addWidget(self.reco_bt)

        self.author_news_btn = QPushButton("작가 근황")
        self.author_news_btn.setObjectName("secondaryBtn")
        self.author_news_btn.clicked.connect(self.author_news_clicked.emit)
        layout.addWidget(self.author_news_btn)

        layout.addWidget(make_spacer())

        self.gloss_bt = QPushButton("용어집 관리")
        self.gloss_bt.setObjectName("secondaryBtn")
        self.gloss_bt.clicked.connect(self.gloss_clicked.emit)
        layout.addWidget(self.gloss_bt)

        layout.addWidget(make_spacer())

        self.epub_btn = QPushButton("EPUB 변환")
        self.epub_btn.setObjectName("secondaryBtn")
        self.epub_btn.clicked.connect(self.epub_clicked.emit)
        layout.addWidget(self.epub_btn)

        self.translate_btn = QPushButton("AI 번역")
        self.translate_btn.setObjectName("secondaryBtn")
        self.translate_btn.clicked.connect(self.trans_clicked.emit)
        layout.addWidget(self.translate_btn)

        self.qr_btn = QPushButton("번역 목록")
        self.qr_btn.setObjectName("secondaryBtn")
        self.qr_btn.clicked.connect(self.qr_clicked.emit)
        layout.addWidget(self.qr_btn)

        layout.addWidget(make_spacer())

        self.manager_path_btn = QPushButton("환경 설정")
        self.manager_path_btn.setObjectName("secondaryBtn")
        self.manager_path_btn.clicked.connect(self.setting_clicked.emit)
        layout.addWidget(self.manager_path_btn)

class SiteSearchBar(QFrame):
    def __init__(self, main_window, parent=None):
        super().__init__(parent)
        self.setObjectName("CardFrame_ui")
        self.main_window = main_window

        layout = QHBoxLayout(self)
        layout.setSpacing(8)
        layout.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        layout.addStretch()

        for site_key in sl.Sites:
            btn = QPushButton(f"{sl.SITES.get(site_key, {}).get('name')} 검색")
            btn.setObjectName("secondaryBtn")
            btn.clicked.connect(lambda _, k=site_key: self.open_search_window(k))
            layout.addWidget(btn)

        layout.addStretch()

    def open_search_window(self, site_key):
        dialog = findsyou.MainWindow_Find(site_key, self.main_window)
        dialog.show()

class UrlInputBar(QWidget):
    submitted = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.address_edit = QLineEdit(self)
        self.address_edit.setPlaceholderText("작품 URL을 입력하세요")
        self.address_edit.setFixedHeight(40)
        self.address_edit.returnPressed.connect(self.submitted.emit)

        self.add_btn = QPushButton("추가")
        self.add_btn.setObjectName("primaryBtn")
        self.add_btn.setFixedSize(90, 40)
        self.add_btn.clicked.connect(self.submitted.emit)

        layout.addWidget(self.address_edit, 1)
        layout.addWidget(self.add_btn)

class ListControlBar(QWidget):
    filter_changed = Signal()
    sort_changed = Signal()
    refresh_clicked = Signal()
    bulk_download_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.search_edit = QLineEdit(self)
        self.search_edit.setPlaceholderText("목록에서 작품 검색")
        self.search_edit.setFixedHeight(36)
        self.search_edit.textChanged.connect(lambda *_: self.filter_changed.emit())

        self.sort_combo = QComboBox(self)
        self.sort_combo.setFixedHeight(36)
        self.sort_combo.addItems([
            "이름순", "역이름순", "남은 화수순", "역 남은 화수순",
            "최근 다운로드순", "역 최근 다운로드순", "최신화 날짜순", "역 최신화 날짜순"
        ])
        self.sort_combo.currentIndexChanged.connect(lambda *_: self.sort_changed.emit())

        self.refresh_btn = QPushButton("새로고침", self)
        self.refresh_btn.setObjectName("secondaryBtn")
        self.refresh_btn.setFixedHeight(36)
        self.refresh_btn.setEnabled(False)
        self.refresh_btn.clicked.connect(self.refresh_clicked.emit)

        self.bulk_download_btn = QPushButton("전체 다운로드", self)
        self.bulk_download_btn.setObjectName("primaryBtn")
        self.bulk_download_btn.setFixedHeight(36)
        self.bulk_download_btn.clicked.connect(self.bulk_download_clicked.emit)
        self.bulk_download_btn.hide()


        self.filter_chk = ToggleSwitch("남은 화수 있음", self)
        self.filter_chk.stateChanged.connect(lambda *_: self.filter_changed.emit())

        layout.addWidget(self.search_edit, 1)
        layout.addWidget(self.sort_combo)
        layout.addWidget(self.refresh_btn)
        layout.addWidget(self.bulk_download_btn)
        layout.addWidget(self.filter_chk)

class DownloadBottomBar(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("CardFrame_ui")
        self._task_rows = {}

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 8, 16, 8)
        outer.setSpacing(6)

        self.tasks_layout = QVBoxLayout()
        self.tasks_layout.setContentsMargins(0, 0, 0, 0)
        self.tasks_layout.setSpacing(6)
        outer.addLayout(self.tasks_layout)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.addStretch()

        self.queue_lbl = QLabel("대기: 0건")
        self.queue_lbl.setObjectName("lbl_original_title")
        self.queue_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        footer.addWidget(self.queue_lbl)
        outer.addLayout(footer)

    def _create_task_row(self, site_key):
        row_widget = QWidget(self)
        row_widget.setObjectName("noback")
        layout = QHBoxLayout(row_widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        title_lbl = MarqueeLabel("작품...")
        title_lbl.setObjectName("title_lbl")
        title_lbl.setMinimumWidth(140)
        title_lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        progress_bar = QProgressBar()
        progress_bar.setFixedHeight(12)
        progress_bar.setTextVisible(False)
        progress_bar.setRange(0, 100)
        progress_bar.setValue(0)

        progress_lbl = QLabel("0.0%")
        progress_lbl.setObjectName("prograss")
        progress_lbl.setFixedWidth(65)
        progress_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        layout.addWidget(title_lbl, 2)
        layout.addWidget(progress_bar, 3)
        layout.addWidget(progress_lbl)

        self.tasks_layout.addWidget(row_widget)
        return {
            "widget": row_widget,
            "title_lbl": title_lbl,
            "progress_bar": progress_bar,
            "progress_lbl": progress_lbl,
        }

    def add_or_update_task(self, site_key, title_text, start, end):
        entry = self._task_rows.get(site_key)
        if entry is None:
            entry = self._create_task_row(site_key)
            self._task_rows[site_key] = entry
        entry["title_lbl"].setText(f"{title_text} {start}~{end}화")
        entry["progress_lbl"].setText("0.0%")
        entry["progress_bar"].setValue(0)

    def update_task_progress(self, site_key, text, val=None):
        entry = self._task_rows.get(site_key)
        if entry is None:
            return
        entry["progress_lbl"].setText(text)
        if val is not None:
            entry["progress_bar"].setValue(val)

    def remove_task(self, site_key):
        entry = self._task_rows.pop(site_key, None)
        if entry is not None:
            self.tasks_layout.removeWidget(entry["widget"])
            entry["widget"].deleteLater()

    def set_task_info(self, title_text, start, end):
        self.add_or_update_task("default", title_text, start, end)

    def update_progress(self, text, val=None):
        if self._task_rows:
            first_key = next(iter(self._task_rows))
            self.update_task_progress(first_key, text, val)

    def update_queue_count(self, count):
        self.queue_lbl.setText(f"대기: {count}건")
