import html
from datetime import datetime
import re
import threading
from PySide6.QtCore import (
    QEasingCurve,
    QObject,
    QPropertyAnimation,
    QRunnable,
    Qt,
    QThread,
    QThreadPool,
    Signal,
)
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from system.load_save import load_data
from system.data import open_external_url
from trans.trans import Translator
from UI.home.custom_widgets import SmoothScrollArea
from .fetcher import (
    CACHE_VERSION,
    SITE_LABELS,
    collect_all_author_news,
    fetch_news_detail,
    load_news_cache,
)

PAGE_SIZE = 20
_RE_URL = re.compile(r"(https?://[^\s<>\"'\)\]]+)")
_ACTIVE_WORKERS: set[QThread] = set()


def _track_worker(worker: QThread) -> None:
    _ACTIVE_WORKERS.add(worker)

    def _cleanup():
        _ACTIVE_WORKERS.discard(worker)
        worker.deleteLater()

    worker.finished.connect(_cleanup)


def _item_id(item: dict) -> str:
    return item.get("id") or f"{item.get('site')}:{item.get('url')}"


def _linkify_html(text: str) -> str:
    escaped = html.escape(text or "")
    linked = _RE_URL.sub(r'<a href="\1" style="color: #7aa2f7;">\1</a>', escaped)
    return linked.replace("\n", "<br>")


class SmoothTextBrowser(QTextBrowser):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setOpenExternalLinks(False)
        self.anchorClicked.connect(lambda qurl: open_external_url(qurl.toString()))
        self._target_value = self.verticalScrollBar().value()

        self._anim = QPropertyAnimation(self.verticalScrollBar(), b"value", self)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.setDuration(220)

        self.verticalScrollBar().sliderPressed.connect(self._anim.stop)
        self.verticalScrollBar().valueChanged.connect(self._on_value_changed)

    def _on_value_changed(self, value):
        if self._anim.state() != QPropertyAnimation.State.Running:
            self._target_value = value

    def wheelEvent(self, event):
        if not event.pixelDelta().isNull():
            super().wheelEvent(event)
            self._target_value = self.verticalScrollBar().value()
            return

        delta_y = event.angleDelta().y()
        if delta_y == 0:
            super().wheelEvent(event)
            return

        scrollbar = self.verticalScrollBar()
        step = (delta_y / 120.0) * (self.fontMetrics().lineSpacing() * 3.5)
        base = (
            self._target_value
            if self._anim.state() == QPropertyAnimation.State.Running
            else scrollbar.value()
        )
        new_target = max(scrollbar.minimum(), min(int(base - step), scrollbar.maximum()))

        if new_target != scrollbar.value():
            self._target_value = new_target
            self._anim.stop()
            self._anim.setStartValue(scrollbar.value())
            self._anim.setEndValue(self._target_value)
            self._anim.start()

        event.accept()


class ClickableUrlLabel(QLabel):
    def __init__(self, url_string: str, parent=None):
        super().__init__(url_string, parent)
        self.url_string = url_string
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setWordWrap(True)
        self.setObjectName("lbl_url")

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.url_string:
            open_external_url(self.url_string)
        super().mousePressEvent(event)


class AuthorNewsWorker(QThread):
    progress = Signal(int, int, str)
    batch_items = Signal(list)
    finished_items = Signal(list)
    failed = Signal(str)

    def __init__(self, force_author_refresh: bool = False, target_work: str | None = None):
        super().__init__(None)
        self.force_author_refresh = force_author_refresh
        self.target_work = target_work
        self._cancel_event = threading.Event()

    def cancel(self):
        self._cancel_event.set()

    def _emit_progress(self, done: int, total: int, text: str):
        if not self._cancel_event.is_set():
            self.progress.emit(done, total, text)

    def _emit_batch(self, items: list):
        if not self._cancel_event.is_set() and items:
            self.batch_items.emit(items)

    def run(self):
        try:
            items = collect_all_author_news(
                force_author_refresh=self.force_author_refresh,
                progress_cb=self._emit_progress,
                item_cb=self._emit_batch,
                cancel_event=self._cancel_event,
                target_work=self.target_work,
            )
            if not self._cancel_event.is_set():
                self.finished_items.emit(items)
        except Exception as e:
            if not self._cancel_event.is_set():
                self.failed.emit(str(e))


class TranslateSignals(QObject):
    translated = Signal(str, str, str)


class CardTranslateRunnable(QRunnable):
    def __init__(
        self,
        item_id: str,
        title: str,
        preview: str,
        signals: TranslateSignals,
        cancel_event: threading.Event,
    ):
        super().__init__()
        self.setAutoDelete(True)
        self.item_id = item_id
        self.title = title
        self.preview = preview
        self.signals = signals
        self.cancel_event = cancel_event

    def run(self):
        if self.cancel_event.is_set():
            return
        t_ko = self.title
        p_ko = self.preview
        try:
            if self.title:
                res = Translator(self.title, True)
                if res and res != "error":
                    t_ko = res
        except Exception:
            pass
        if self.cancel_event.is_set():
            return
        try:
            if self.preview:
                res = Translator(self.preview, True)
                if res and res != "error":
                    p_ko = res
        except Exception:
            pass
        if not self.cancel_event.is_set():
            try:
                self.signals.translated.emit(self.item_id, t_ko, p_ko)
            except RuntimeError:
                pass


class AuthorNewsDetailWorker(QThread):
    loaded = Signal(str, str, str)

    def __init__(self, item: dict):
        super().__init__(None)
        self.item = item
        self._cancel_event = threading.Event()

    def cancel(self):
        self._cancel_event.set()

    def run(self):
        if self._cancel_event.is_set():
            return
        try:
            body_ja = fetch_news_detail(self.item)
        except Exception as e:
            body_ja = self.item.get("preview", "") or f"본문을 불러오지 못했습니다: {e}"

        if self._cancel_event.is_set():
            return

        title_ja = self.item.get("title") or ""
        title_ko = self.item.get("title_ko") or title_ja
        body_ko = self.item.get("body_ko") or body_ja

        try:
            if title_ja and not self.item.get("title_ko"):
                res = Translator(title_ja, True)
                if res and res != "error":
                    title_ko = res
        except Exception:
            pass
        if self._cancel_event.is_set():
            return
        try:
            if body_ja and not self.item.get("body_ko"):
                res = Translator(body_ja, True)
                if res and res != "error":
                    body_ko = res
        except Exception:
            pass

        if not self._cancel_event.is_set():
            self.loaded.emit(body_ja, title_ko, body_ko)


class AuthorNewsCard(QFrame):
    clicked = Signal(dict)

    def __init__(self, item: dict, parent=None):
        super().__init__(parent)
        self.item = item

        self.setObjectName("CardFrame")
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(6)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)

        author_name = item.get("author_name") or item.get("author_id") or "작가"
        author_lbl = QLabel(author_name)
        author_lbl.setObjectName("new_and_now")
        author_lbl.setStyleSheet("font-size: 9.5pt; font-weight: 700;")
        author_lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        site_key = item.get("site", "")
        site_text = SITE_LABELS.get(site_key, site_key)
        site_lbl = QLabel(site_text)
        site_lbl.setObjectName("lbl_stars")

        date_lbl = QLabel(item.get("date_str") or "")
        date_lbl.setObjectName("label_meta")

        top_row.addWidget(author_lbl)
        top_row.addWidget(site_lbl)
        top_row.addWidget(date_lbl)
        layout.addLayout(top_row)

        raw_title = item.get("title") or "(제목 없음)"
        disp_title = item.get("title_ko") or raw_title
        self.title_lbl = QLabel(disp_title)
        self.title_lbl.setObjectName("lbl_title")
        self.title_lbl.setWordWrap(True)
        layout.addWidget(self.title_lbl)

        raw_preview = item.get("preview") or ""
        disp_preview = item.get("preview_ko") or raw_preview
        self.preview_lbl = QLabel(disp_preview)
        self.preview_lbl.setObjectName("lbl_episodes")
        self.preview_lbl.setStyleSheet("font-size: 8.5pt; font-weight: 400;")
        self.preview_lbl.setWordWrap(True)
        self.preview_lbl.setMaximumHeight(44)
        if not disp_preview:
            self.preview_lbl.hide()
        layout.addWidget(self.preview_lbl)

        works = item.get("works") or []
        works_text = ", ".join(works) if works else "-"

        work_row = QHBoxLayout()
        work_row.setSpacing(6)

        work_header_lbl = QLabel("작품")
        work_header_lbl.setObjectName("cat_label")
        work_header_lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)

        self.works_lbl = QLabel(works_text)
        self.works_lbl.setObjectName("lbl_url")
        self.works_lbl.setWordWrap(True)

        work_row.addWidget(work_header_lbl, 0, Qt.AlignmentFlag.AlignTop)
        work_row.addWidget(self.works_lbl, 1)
        layout.addLayout(work_row)

    def apply_translation(self, title_ko: str, preview_ko: str):
        if title_ko:
            self.title_lbl.setText(title_ko)
        if preview_ko:
            self.preview_lbl.setText(preview_ko)
            self.preview_lbl.show()

    def update_works(self, works: list[str]):
        self.works_lbl.setText(", ".join(works) if works else "-")

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.item)
        super().mousePressEvent(event)


class AuthorNewsDetailDialog(QDialog):
    def __init__(self, item: dict, parent=None):
        super().__init__(parent)
        self.item = item
        self.worker: AuthorNewsDetailWorker | None = None

        author_name = item.get("author_name") or item.get("author_id") or "작가"
        site_text = SITE_LABELS.get(item.get("site", ""), "")
        self.setWindowTitle(f"작가 근황 상세 - {author_name}")
        self.resize(700, 620)
        self.setMinimumSize(540, 440)
        self.setWindowFlags(self.windowFlags() | Qt.WindowMaximizeButtonHint)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(8)
        author_lbl = QLabel(author_name)
        author_lbl.setObjectName("new_and_now")
        author_lbl.setStyleSheet("font-size: 10pt; font-weight: 700;")
        site_lbl = QLabel(site_text)
        site_lbl.setObjectName("lbl_stars")
        date_lbl = QLabel(item.get("date_str") or "")
        date_lbl.setObjectName("label_meta")

        meta_row.addWidget(author_lbl)
        meta_row.addStretch()
        if site_text:
            meta_row.addWidget(site_lbl)
        meta_row.addWidget(date_lbl)
        layout.addLayout(meta_row)

        self.title_lbl = QLabel(item.get("title_ko") or item.get("title") or "(제목 없음)")
        self.title_lbl.setObjectName("detail_dialog_title")
        self.title_lbl.setWordWrap(True)
        layout.addWidget(self.title_lbl)

        info_card = QFrame()
        info_card.setObjectName("CardFrame_ui")
        info_layout = QVBoxLayout(info_card)
        info_layout.setContentsMargins(12, 10, 12, 10)
        info_layout.setSpacing(4)

        works = item.get("works") or []
        works_lbl = QLabel(f"작품: {', '.join(works) if works else '-'}")
        works_lbl.setObjectName("lbl_episodes")
        works_lbl.setWordWrap(True)
        info_layout.addWidget(works_lbl)

        post_url = item.get("url") or ""
        if post_url:
            link_row = QHBoxLayout()
            link_row.setSpacing(6)
            link_prefix = QLabel("링크:")
            link_prefix.setObjectName("label_meta")
            link_prefix.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
            link_lbl = ClickableUrlLabel(post_url, self)
            link_row.addWidget(link_prefix)
            link_row.addWidget(link_lbl, 1)
            info_layout.addLayout(link_row)

        layout.addWidget(info_card)

        self.body_browser = SmoothTextBrowser(self)
        self.body_browser.setObjectName("CardFrame_ui")
        layout.addWidget(self.body_browser, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        close_btn = QPushButton("닫기")
        close_btn.setObjectName("primaryBtn")
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        if item.get("full_body") and item.get("body_ko"):
            self._render_body()
        else:
            self.body_browser.setPlainText("본문을 불러와 번역하는 중...")
            self.worker = AuthorNewsDetailWorker(item)
            _track_worker(self.worker)
            self.worker.loaded.connect(self._on_loaded)
            self.worker.start()

    def _on_loaded(self, body_ja: str, title_ko: str, body_ko: str):
        self.item["full_body"] = body_ja
        self.item["title_ko"] = title_ko
        self.item["body_ko"] = body_ko
        self._render_body()

    def _render_body(self):
        self.title_lbl.setText(self.item.get("title_ko") or self.item.get("title") or "(제목 없음)")
        body_text = self.item.get("body_ko") or self.item.get("full_body") or ""
        self.body_browser.setHtml(_linkify_html(body_text))

    def _stop_worker(self):
        if self.worker is not None:
            self.worker.cancel()
            try:
                self.worker.loaded.disconnect(self._on_loaded)
            except Exception:
                pass
            self.worker = None

    def closeEvent(self, event):
        self._stop_worker()
        super().closeEvent(event)

    def reject(self):
        self._stop_worker()
        super().reject()

    def accept(self):
        self._stop_worker()
        super().accept()


class AuthorNewsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("작가 근황")
        self.resize(900, 740)
        self.setMinimumSize(700, 540)
        self.setWindowFlags(self.windowFlags() | Qt.WindowMaximizeButtonHint)

        self.all_items: list[dict] = []
        self._item_by_id: dict[str, dict] = {}
        self._card_by_id: dict[str, AuthorNewsCard] = {}
        self._seen_item_ids: set[str] = set()
        self._translating_ids: set[str] = set()
        self.current_page: int = 1
        self.worker: AuthorNewsWorker | None = None

        self.translate_pool = QThreadPool(self)
        self.translate_pool.setMaxThreadCount(10)
        self._translate_cancel_event = threading.Event()
        self._translate_signals = TranslateSignals(self)
        self._translate_signals.translated.connect(self._on_card_translated)

        self._setup_ui()
        self._load_initial()

    def _setup_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(20, 18, 20, 18)
        main_layout.setSpacing(12)

        header_row = QHBoxLayout()
        header_row.setSpacing(10)

        title_lbl = QLabel("작가 근황")
        title_lbl.setObjectName("app_title")
        header_row.addWidget(title_lbl)

        self.status_lbl = QLabel("")
        self.status_lbl.setObjectName("label_meta")
        header_row.addWidget(self.status_lbl)
        header_row.addStretch()

        self.refresh_btn = QPushButton("새로고침")
        self.refresh_btn.setObjectName("secondaryBtn")
        self.refresh_btn.clicked.connect(self._on_refresh_clicked)
        header_row.addWidget(self.refresh_btn)

        main_layout.addLayout(header_row)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)

        self.search_edit = QLineEdit(self)
        self.search_edit.setPlaceholderText("제목 검색")
        self.search_edit.setFixedHeight(36)
        self.search_edit.textChanged.connect(self._on_filter_changed)

        self.work_combo = QComboBox(self)
        self.work_combo.setFixedHeight(36)
        self.work_combo.setMaximumWidth(260)
        self._populate_work_combo()
        self.work_combo.currentIndexChanged.connect(self._on_filter_changed)

        self.site_combo = QComboBox(self)
        self.site_combo.setFixedHeight(36)
        self.site_combo.addItem("전체 사이트", "")
        self.site_combo.addItem("카쿠요무", "kakuyomu")
        self.site_combo.addItem("나로우", "narou")
        self.site_combo.addItem("하멜른", "hameln")
        self.site_combo.currentIndexChanged.connect(self._on_filter_changed)

        self.sort_combo = QComboBox(self)
        self.sort_combo.setFixedHeight(36)
        self.sort_combo.addItem("최신순", "desc")
        self.sort_combo.addItem("오래된순", "asc")
        self.sort_combo.currentIndexChanged.connect(self._on_filter_changed)

        filter_row.addWidget(self.search_edit, 1)
        filter_row.addWidget(self.work_combo)
        filter_row.addWidget(self.site_combo)
        filter_row.addWidget(self.sort_combo)
        main_layout.addLayout(filter_row)

        self.progress_widget = QWidget(self)
        progress_row = QHBoxLayout(self.progress_widget)
        progress_row.setContentsMargins(0, 0, 0, 0)
        progress_row.setSpacing(10)

        self.progress_bar = QProgressBar(self.progress_widget)
        self.progress_bar.setFixedHeight(8)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)

        self.progress_lbl = QLabel("불러오는 중...")
        self.progress_lbl.setObjectName("label_meta")

        progress_row.addWidget(self.progress_bar, 1)
        progress_row.addWidget(self.progress_lbl)
        self.progress_widget.hide()
        main_layout.addWidget(self.progress_widget)

        self.scroll_area = SmoothScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.scroll_widget = QWidget()
        self.scroll_widget.setObjectName("tag_container")
        self.cards_layout = QVBoxLayout(self.scroll_widget)
        self.cards_layout.setContentsMargins(0, 4, 8, 8)
        self.cards_layout.setSpacing(10)
        self.cards_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        self.scroll_area.setWidget(self.scroll_widget)
        main_layout.addWidget(self.scroll_area, 1)

        page_row = QHBoxLayout()
        page_row.setSpacing(10)
        page_row.addStretch()

        self.prev_btn = QPushButton("이전")
        self.prev_btn.setObjectName("secondaryBtn")
        self.prev_btn.setFixedHeight(32)
        self.prev_btn.clicked.connect(self._go_prev_page)
        page_row.addWidget(self.prev_btn)

        self.page_lbl = QLabel("1 / 1 페이지")
        self.page_lbl.setObjectName("label_meta")
        self.page_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        page_row.addWidget(self.page_lbl)

        self.next_btn = QPushButton("다음")
        self.next_btn.setObjectName("secondaryBtn")
        self.next_btn.setFixedHeight(32)
        self.next_btn.clicked.connect(self._go_next_page)
        page_row.addWidget(self.next_btn)

        page_row.addStretch()
        main_layout.addLayout(page_row)

    def _populate_work_combo(self):
        current_val = self.work_combo.currentData() if self.work_combo.count() else ""
        self.work_combo.blockSignals(True)
        self.work_combo.clear()
        self.work_combo.addItem("전체 작품", "")

        works_set = []
        seen = set()
        for title in load_data().get("list", {}).keys():
            if title not in seen:
                seen.add(title)
                works_set.append(title)
        for item in self.all_items:
            for w in (item.get("works") or []):
                if w not in seen:
                    seen.add(w)
                    works_set.append(w)

        for title in sorted(works_set):
            self.work_combo.addItem(title, title)

        if current_val:
            idx = self.work_combo.findData(current_val)
            if idx >= 0:
                self.work_combo.setCurrentIndex(idx)
        self.work_combo.blockSignals(False)

    def _load_initial(self):
        cache = load_news_cache()
        cached_items = cache.get("news_items")
        cache_ver = cache.get("cache_version", 1)
        last_updated = cache.get("last_updated", "")
        if cache_ver == CACHE_VERSION and isinstance(cached_items, list) and cached_items:
            self.all_items = cached_items
            self._item_by_id = {_item_id(it): it for it in cached_items}
            self._seen_item_ids = set(self._item_by_id.keys())
            self._populate_work_combo()
            self.status_lbl.setText(f"마지막 갱신: {last_updated or '-'}")
            self._render_cards()
        else:
            self.status_lbl.setText("마지막 갱신: -")
            self.start_fetch(force_author_refresh=False)

    def _reset_translation_tasks(self):
        self._translate_cancel_event.set()
        self.translate_pool.clear()
        self._translate_cancel_event = threading.Event()
        self._translating_ids.clear()

    def _enqueue_translation(self, item: dict):
        iid = _item_id(item)
        if iid in self._translating_ids:
            return
        raw_title = item.get("title") or ""
        raw_preview = item.get("preview") or ""
        need_title = bool(raw_title and not item.get("title_ko"))
        need_preview = bool(raw_preview and not item.get("preview_ko"))
        if not need_title and not need_preview:
            return
        self._translating_ids.add(iid)
        runnable = CardTranslateRunnable(
            iid,
            raw_title if need_title else "",
            raw_preview if need_preview else "",
            self._translate_signals,
            self._translate_cancel_event,
        )
        self.translate_pool.start(runnable)

    def _on_card_translated(self, item_id: str, title_ko: str, preview_ko: str):
        self._translating_ids.discard(item_id)
        item = self._item_by_id.get(item_id)
        if item is None:
            return
        if title_ko:
            item["title_ko"] = title_ko
        if preview_ko:
            item["preview_ko"] = preview_ko
        card = self._card_by_id.get(item_id)
        if card is not None:
            card.apply_translation(
                item.get("title_ko") or "",
                item.get("preview_ko") or "",
            )

    def _stop_fetch_worker(self):
        if self.worker is not None:
            self.worker.cancel()
            try:
                self.worker.progress.disconnect(self._on_fetch_progress)
            except Exception:
                pass
            try:
                self.worker.batch_items.disconnect(self._on_batch_items)
            except Exception:
                pass
            try:
                self.worker.finished_items.disconnect(self._on_fetch_finished)
            except Exception:
                pass
            try:
                self.worker.failed.disconnect(self._on_fetch_failed)
            except Exception:
                pass
            self.worker = None

    def _on_refresh_clicked(self):
        selected_work = self.work_combo.currentData() or ""
        if self.all_items and selected_work:
            self.start_fetch(force_author_refresh=False, target_work=selected_work)
        else:
            self.start_fetch(force_author_refresh=False)

    def start_fetch(self, force_author_refresh: bool = False, target_work: str | None = None):
        if self.worker and self.worker.isRunning():
            return
        self._reset_translation_tasks()
        if not target_work:
            self.all_items = []
            self._item_by_id = {}
            self._seen_item_ids = set()
            self.current_page = 1
            self._render_cards()
        self.refresh_btn.setEnabled(False)
        self.refresh_btn.setText("갱신 중...")
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        self.progress_lbl.setText("준비 중...")
        self.progress_widget.show()

        self.worker = AuthorNewsWorker(force_author_refresh=force_author_refresh, target_work=target_work)
        _track_worker(self.worker)
        self.worker.progress.connect(self._on_fetch_progress)
        self.worker.batch_items.connect(self._on_batch_items)
        self.worker.finished_items.connect(self._on_fetch_finished)
        self.worker.failed.connect(self._on_fetch_failed)
        self.worker.start()

    def _on_fetch_progress(self, done: int, total: int, text: str):
        self.progress_bar.setRange(0, max(1, total))
        self.progress_bar.setValue(min(done, max(1, total)))
        self.progress_lbl.setText(f"불러오는 중... {text}")

    def _matches_filter(self, item: dict) -> bool:
        query = self.search_edit.text().strip().lower()
        selected_work = self.work_combo.currentData() or ""
        site_filter = self.site_combo.currentData() or ""
        if site_filter and item.get("site") != site_filter:
            return False
        if selected_work and selected_work not in (item.get("works") or []):
            return False
        if query:
            haystack = " ".join([
                item.get("title", ""),
                item.get("title_ko", ""),
            ]).lower()
            if query not in haystack:
                return False
        return True

    def _get_filtered_sorted(self) -> list[dict]:
        sort_dir = self.sort_combo.currentData() or "desc"
        filtered = [item for item in self.all_items if self._matches_filter(item)]
        if sort_dir == "asc":
            filtered.sort(key=lambda x: (x.get("timestamp", 0.0) == 0.0, x.get("timestamp", 0.0)))
        else:
            filtered.sort(key=lambda x: x.get("timestamp", 0.0), reverse=True)
        return filtered

    def _update_page_controls(self, total_count: int) -> int:
        total_pages = max(1, (total_count + PAGE_SIZE - 1) // PAGE_SIZE)
        self.current_page = max(1, min(self.current_page, total_pages))
        self.page_lbl.setText(f"{self.current_page} / {total_pages} 페이지 (총 {total_count}개)")
        self.prev_btn.setEnabled(self.current_page > 1)
        self.next_btn.setEnabled(self.current_page < total_pages)
        return total_pages

    def _on_filter_changed(self):
        self.current_page = 1
        self._reset_translation_tasks()
        self._render_cards()
        self.scroll_area.verticalScrollBar().setValue(0)

    def _go_prev_page(self):
        if self.current_page > 1:
            self.current_page -= 1
            self._reset_translation_tasks()
            self._render_cards()
            self.scroll_area.verticalScrollBar().setValue(0)

    def _go_next_page(self):
        filtered = self._get_filtered_sorted()
        total_pages = max(1, (len(filtered) + PAGE_SIZE - 1) // PAGE_SIZE)
        if self.current_page < total_pages:
            self.current_page += 1
            self._reset_translation_tasks()
            self._render_cards()
            self.scroll_area.verticalScrollBar().setValue(0)

    def _remove_empty_label(self):
        for i in range(self.cards_layout.count() - 1, -1, -1):
            w = self.cards_layout.itemAt(i).widget()
            if w is not None and not isinstance(w, AuthorNewsCard):
                self.cards_layout.takeAt(i)
                w.deleteLater()

    def _show_empty_label(self):
        if self.cards_layout.count() == 0:
            empty_lbl = QLabel("표시할 작가 근황이 없습니다.")
            empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty_lbl.setObjectName("label_meta")
            empty_lbl.setContentsMargins(0, 40, 0, 40)
            self.cards_layout.addWidget(empty_lbl)

    def _sync_current_page_cards(self):
        filtered = self._get_filtered_sorted()
        self._update_page_controls(len(filtered))

        start = (self.current_page - 1) * PAGE_SIZE
        page_items = filtered[start : start + PAGE_SIZE]
        if not page_items:
            self._clear_cards()
            self._show_empty_label()
            return

        self._remove_empty_label()
        target_ids = [_item_id(it) for it in page_items]
        target_set = set(target_ids)

        for iid in list(self._card_by_id.keys()):
            if iid not in target_set:
                card = self._card_by_id.pop(iid)
                self.cards_layout.removeWidget(card)
                card.deleteLater()

        for idx, item in enumerate(page_items):
            iid = _item_id(item)
            card = self._card_by_id.get(iid)
            if card is None:
                card = AuthorNewsCard(item, parent=self.scroll_widget)
                card.clicked.connect(self._open_detail)
                self._card_by_id[iid] = card
                self.cards_layout.insertWidget(idx, card)
            else:
                card.item = item
                card.update_works(item.get("works") or [])
                cur_idx = self.cards_layout.indexOf(card)
                if cur_idx != idx:
                    self.cards_layout.removeWidget(card)
                    self.cards_layout.insertWidget(idx, card)
            self._enqueue_translation(item)

    def _on_batch_items(self, items: list):
        added = False
        for item in items:
            iid = _item_id(item)
            if iid not in self._seen_item_ids:
                self._seen_item_ids.add(iid)
                self.all_items.append(item)
                self._item_by_id[iid] = item
                added = True
        if not added:
            return

        self._populate_work_combo()
        self._sync_current_page_cards()

    def _on_fetch_finished(self, items: list):
        for it in items:
            iid = _item_id(it)
            old = self._item_by_id.get(iid)
            if old:
                if old.get("title_ko") and not it.get("title_ko"):
                    it["title_ko"] = old["title_ko"]
                if old.get("preview_ko") and not it.get("preview_ko"):
                    it["preview_ko"] = old["preview_ko"]
                if old.get("full_body") and not it.get("full_body"):
                    it["full_body"] = old["full_body"]
                if old.get("body_ko") and not it.get("body_ko"):
                    it["body_ko"] = old["body_ko"]

        self.all_items = items
        self._item_by_id = {_item_id(it): it for it in items}
        self._seen_item_ids = set(self._item_by_id.keys())
        self.worker = None

        self._populate_work_combo()
        self.progress_widget.hide()
        self.refresh_btn.setEnabled(True)
        self.refresh_btn.setText("새로고침")
        self.status_lbl.setText(f"마지막 갱신: {datetime.now().strftime('%Y-%m-%d %H:%M')}")
        self._sync_current_page_cards()

    def _on_fetch_failed(self, err: str):
        self.worker = None
        self.progress_widget.hide()
        self.refresh_btn.setEnabled(True)
        self.refresh_btn.setText("새로고침")
        self.status_lbl.setText("마지막 갱신: 실패")

    def _clear_cards(self):
        self._card_by_id.clear()
        while self.cards_layout.count():
            child = self.cards_layout.takeAt(0)
            w = child.widget()
            if w is not None:
                w.deleteLater()

    def _render_cards(self):
        self._clear_cards()

        filtered = self._get_filtered_sorted()
        self._update_page_controls(len(filtered))

        start = (self.current_page - 1) * PAGE_SIZE
        page_items = filtered[start : start + PAGE_SIZE]

        if not page_items:
            self._show_empty_label()
            return

        for item in page_items:
            iid = _item_id(item)
            card = AuthorNewsCard(item, parent=self.scroll_widget)
            card.clicked.connect(self._open_detail)
            self._card_by_id[iid] = card
            self.cards_layout.addWidget(card)
            self._enqueue_translation(item)

    def _open_detail(self, item: dict):
        dlg = AuthorNewsDetailDialog(item, parent=self)
        dlg.exec()

    def closeEvent(self, event):
        self._translate_cancel_event.set()
        self.translate_pool.clear()
        self._stop_fetch_worker()
        super().closeEvent(event)
