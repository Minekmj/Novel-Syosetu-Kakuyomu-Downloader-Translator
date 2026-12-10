from system.data import open_external_url
from PySide6.QtCore import (
    QThread, QUrl, Signal, Qt, QTimer,
    QPropertyAnimation, QEasingCurve
)
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QTextEdit, QDialog,
    QFrame, QApplication
)
from PySide6.QtGui import QCursor, QDesktopServices
from find.site_list import Sites, get_search_class, site_point_text
from trans.trans import Translator
import find.tag as tag_ui

DOWN = None


class SmoothTextEdit(QTextEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._target_value = self.verticalScrollBar().value()

        self._anim = QPropertyAnimation(self.verticalScrollBar(), b"value", self)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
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

        base = self._target_value if self._anim.state() == QPropertyAnimation.State.Running else scrollbar.value()
        new_target = int(base - step)
        
        new_target = max(scrollbar.minimum(), min(new_target, scrollbar.maximum()))

        if new_target != scrollbar.value():
            self._target_value = new_target
            self._anim.stop()
            self._anim.setStartValue(scrollbar.value())
            self._anim.setEndValue(self._target_value)
            self._anim.start()

        event.accept()


class ClickableUrlLabel(QLabel):
    def __init__(self, url_string, parent=None):
        super().__init__(url_string, parent)
        self.url_string = url_string
        self.setCursor(QCursor(Qt.PointingHandCursor))
        self.setWordWrap(True)
        self.setObjectName('lbl_url')

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            open_external_url(self.url_string)
        super().mousePressEvent(event)


class DetailWorker(QThread):
    finished = Signal(str, str)

    def __init__(self, work_url, auto_translate, site):
        super().__init__()
        self.work_url = work_url
        self.auto_translate = auto_translate
        self.site = site

    def run(self):
        try:
            search_class = get_search_class(self.site)
            if self.site == Sites.NAROU:
                description = search_class.fetch_detail_description_real(self.work_url)
            else:
                description = search_class.fetch_detail_description(self.work_url)
            translated_desc = description
            if self.auto_translate and description:
                try:
                    translated_desc = Translator(description, True)
                except Exception as e:
                    translated_desc = f'[번역 오류: {e}]\n\n{description}'
            self.finished.emit(description, translated_desc)
        except Exception as e:
            print(f'상세 정보 오류: {e}')
            self.finished.emit('', '')


class AverageWorker(QThread):
    finished = Signal(object)

    def __init__(self, site):
        super().__init__()
        self.site = site

    def run(self):
        try:
            result = DOWN.number_average(self.site)
            self.finished.emit(result)
        except Exception as e:
            print(f'연재 간격 계산 오류: {e}')
            self.finished.emit((None, None, None, None))


class CopyTagButton(QPushButton):
    def __init__(self, display_text, original_text, parent=None):
        super().__init__(display_text, parent)
        self.display_text = display_text
        self.original_text = original_text
        self.setObjectName('btn')
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(self.copy_original_tag)

    def copy_original_tag(self):
        QApplication.clipboard().setText(self.original_text)
        self.setText('✓ 복사됨')
        QTimer.singleShot(800, lambda: self.setText(self.display_text))


class DetailDialog(QDialog):
    def __init__(self, item_data, auto_translate, site, parent=None):
        super().__init__(parent)
        self.item_data = item_data
        self.auto_translate = auto_translate
        self.site = site
        self.setWindowTitle('작품 상세 정보')
        self.resize(760, 760)
        self.setMinimumSize(620, 620)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 22, 22, 20)
        layout.setSpacing(12)

        title = self.item_data.get('title_ko', self.item_data.get('title', ''))
        original_title = self.item_data.get('title', '')
        stars_value = self.item_data.get('stars', '')
        status_value = self.item_data.get('status_episodes', '')
        updated_value = self.item_data.get('updated_at', '')
        self.url = self.item_data.get('url', '')
        self.kewords = self.item_data.get('keywords', '')

        title_label = QLabel(title)
        title_label.setObjectName('detail_dialog_title')
        title_label.setWordWrap(True)
        layout.addWidget(title_label)

        if original_title and original_title != title:
            original_label = QLabel(original_title)
            original_label.setObjectName('detail_original_title')
            original_label.setWordWrap(True)
            layout.addWidget(original_label)

        meta_frame = QFrame()
        meta_frame.setObjectName('detail_meta')
        meta_layout = QHBoxLayout(meta_frame)
        meta_layout.setContentsMargins(13, 10, 13, 10)
        meta_layout.setSpacing(18)

        rating_label = QLabel(site_point_text(self.site, stars_value))
        rating_label.setObjectName('detail_rating')
        meta_layout.addWidget(rating_label)

        if status_value:
            status_label = QLabel(str(status_value))
            status_label.setObjectName('detail_meta_text')
            meta_layout.addWidget(status_label)

        if updated_value:
            updated_label = QLabel(f'최근 갱신  ·  {updated_value}')
            updated_label.setObjectName('detail_meta_text')
            meta_layout.addWidget(updated_label)

        meta_layout.addStretch()
        layout.addWidget(meta_frame)

        self.average_frame = QFrame()
        self.average_frame.setObjectName('detail_meta')
        average_layout = QHBoxLayout(self.average_frame)
        average_layout.setContentsMargins(13, 7, 13, 7)
        average_layout.setSpacing(10)
        
        self.average_labels = {}
        average_items = [
            ('recent', '최근 갱신'),
            ('10', '최근 10화'),
            ('30', '최근 30일'),
            ('all', '전체 평균')
        ]
        
        for idx, (key, text) in enumerate(average_items):
            title_lbl = QLabel(text)
            title_lbl.setObjectName('detail_meta_text')
            average_layout.addWidget(title_lbl)

            val_lbl = QLabel('계산 중…')
            val_lbl.setObjectName('detail_average_value')
            val_lbl.setMinimumWidth(48)
            val_lbl.setAlignment(Qt.AlignCenter)
            average_layout.addWidget(val_lbl)
            
            average_layout.addStretch()

            self.average_labels[key] = val_lbl

            if idx < len(average_items) - 1:
                separator = QFrame()
                separator.setFrameShape(QFrame.VLine)
                separator.setObjectName('dialog_separator')
                average_layout.addWidget(separator)

        layout.addWidget(self.average_frame)

        if self.url:
            url_title = QLabel('작품 주소')
            url_title.setObjectName('detail_section_title')
            layout.addWidget(url_title)

            url_label = ClickableUrlLabel(str(self.url))
            url_label.setObjectName('detail_url')
            layout.addWidget(url_label)

        description_title = QLabel('작품 소개')
        description_title.setObjectName('detail_section_title')
        layout.addWidget(description_title)

        self.text_detail = SmoothTextEdit()
        self.text_detail.setObjectName('detail_description')
        self.text_detail.setReadOnly(True)
        self.text_detail.setPlaceholderText('작품 소개가 없습니다.')
        self.text_detail.setText('상세 정보를 불러오는 중입니다...')
        self.text_detail.viewport().setStyleSheet('background: transparent;')
        layout.addWidget(self.text_detail, 1)

        tag_title = QLabel('태그')
        tag_title.setObjectName('detail_section_title')
        layout.addWidget(tag_title)

        tag_desc = QLabel('태그를 클릭하면 일본어 원문이 클립보드에 복사됩니다.')
        tag_desc.setObjectName('dialog_hint')
        layout.addWidget(tag_desc)

        self.tags_widget = QWidget()
        self.tags_widget.setObjectName('detail_tags')
        self.tags_layout = tag_ui.FlowLayout(self.tags_widget, margin=0, spacing=6)
        layout.addWidget(self.tags_widget)

        bottom_line = QFrame()
        bottom_line.setObjectName('dialog_separator')
        bottom_line.setFixedHeight(1)
        layout.addWidget(bottom_line)

        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 5, 0, 0)
        bottom.addStretch()

        close_button = QPushButton('닫기')
        close_button.setObjectName('secondaryBtn')
        close_button.setMinimumWidth(100)
        close_button.setStyleSheet('QPushButton#secondaryBtn { min-height: 22px; padding: 8px 16px; font-weight: 650; }')
        close_button.clicked.connect(self.accept)
        bottom.addWidget(close_button)

        add_button = QPushButton('작품 추가')
        add_button.setObjectName('primaryBtn')
        add_button.setMinimumWidth(100)
        add_button.clicked.connect(self.on_add_clicked)
        bottom.addWidget(add_button)

        layout.addLayout(bottom)

        self.load_detail()
        self.load_average_auto()

    def load_average_auto(self):
        target_url = self.url
        self.avg_worker = AverageWorker(target_url)
        self.avg_worker.finished.connect(self.on_average_finished)
        self.avg_worker.start()

    def on_average_finished(self, results):
        if not results or not isinstance(results, (tuple, list)) or len(results) < 4:
            for lbl in self.average_labels.values():
                lbl.setText('—')
            return

        def format_day(val):
            if val is None:
                return '—'
            try:
                num = float(val)
                if num < 1:
                    return f'{num:.2f}일'
                elif num == int(num):
                    return f'{int(num)}일'
                else:
                    return f'{num:.1f}일'
            except (ValueError, TypeError):
                return str(val)

        recent_gap, avg_last_10, avg_last_30d, avg_total = results

        self.average_labels['recent'].setText(format_day(recent_gap))
        self.average_labels['10'].setText(format_day(avg_last_10))
        self.average_labels['30'].setText(format_day(avg_last_30d))
        self.average_labels['all'].setText(format_day(avg_total))

    def load_detail(self):
        target_url = self.item_data.get('url' if (self.site == Sites.NAROU or self.site == Sites.KAKUYOMU or self.site == Sites.HAMELLEUN or self.site == Sites.HAMELLEUN18) else 'story', '')
        self.worker = DetailWorker(target_url, self.auto_translate, self.site)
        self.worker.finished.connect(self.on_finished)
        self.worker.start()

    def on_finished(self, raw_desc, translated_desc):
        raw_data = str(raw_desc).split('_____1234_____')
        translated_data = str(translated_desc).split('_____1234_____')
        description = translated_data[0].strip()
        self.text_detail.setText(description if (description and description != "error") else '작품 소개가 없습니다.')

        original_tags = []
        translated_tags = []

        if len(raw_data) > 1 and raw_data[1].strip():
            original_tags = [tag.strip() for tag in raw_data[1].strip().split(',') if tag.strip()]

        if len(translated_data) > 1 and translated_data[1].strip():
            translated_tags = [tag.strip() for tag in translated_data[1].strip().split(',') if tag.strip()]

        if original_tags:
            self.display_tags(original_tags, translated_tags)

    def display_tags(self, original_tags, translated_tags=None):
        while self.tags_layout.count():
            item = self.tags_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        translated_tags = translated_tags or []

        for index, original_tag in enumerate(original_tags):
            display_text = translated_tags[index] if index < len(translated_tags) else original_tag
            button = CopyTagButton(display_text, original_tag)
            button.setObjectName('detail_tag_btn')
            self.tags_layout.addWidget(button)

    def on_add_clicked(self):
        global click_plus_url, click
        click_plus_url = self.item_data.get('url', '')
        click = True
        self.accept()

click = False
click_plus_url = ''