from app_state import state

import os
from PySide6.QtWidgets import (
    QDialog, QSizePolicy, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QComboBox, QCheckBox, QSpinBox,
    QTextEdit, QTabWidget, QGroupBox, QScrollArea, QFrame,
    QFileDialog, QMessageBox
)
from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices
import system.v as vsc
import main.epub_setting as ep
import main.update as im
import sqlite3
import system.config as sys_config
import system.data as data_iteam
from system.load_save import load_data as load_sys_data, save_data as save_sys_data


def export_env_settings(settings_dict):
    if not isinstance(settings_dict, dict):
        return
    for data_name, val in settings_dict.items():
        type_s = type(val)
        if type_s == bool:
            state[f"minedown_setting_{data_name}"] = str(val)
        elif type_s == str:
            if "\n" not in val and "\r" not in val:
                state[f"minedown_setting_{data_name}"] = val
        elif type_s == int or type_s == float:
            state[f"minedown_setting_{data_name}"] = str(val)


class BaseSettingItem:
    def __init__(self, key, default=None):
        self.key = key
        self.default = default
        self.widget = None

    def get_value(self):
        return self.default

    def set_value(self, value):
        pass


class SettingPathEdit(BaseSettingItem):
    def __init__(self, key, default="", placeholder="저장 폴더를 선택하세요", parent=None):
        super().__init__(key, default)
        self.parent = parent
        self.widget = QWidget(parent)
        self.widget.setObjectName("noback")
        layout = QHBoxLayout(self.widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.edit = QLineEdit(self.widget)
        self.edit.setPlaceholderText(placeholder)
        self.edit.setReadOnly(True)

        self.btn = QPushButton("찾기", self.widget)
        self.btn.setObjectName("secondaryBtn")
        self.btn.clicked.connect(self.browse)

        layout.addWidget(self.edit)
        layout.addWidget(self.btn)

    def browse(self):
        directory = QFileDialog.getExistingDirectory(self.parent, "저장 폴더 선택", self.edit.text().strip())
        if directory:
            self.edit.setText(directory)

    def get_value(self):
        return self.edit.text().strip()

    def set_value(self, value):
        self.edit.setText(str(value) if value is not None else self.default)


class SettingCheckBox(BaseSettingItem):
    def __init__(self, key, text="", default=False, clickable_label=False, parent=None):
        super().__init__(key, default)
        self.text = text
        self.clickable_label = clickable_label
        self.checkbox = QCheckBox(parent)
        self.checkbox.setChecked(default)

        if clickable_label:
            self.widget = QWidget(parent)
            self.widget.setObjectName("noback")
            
            layout = QHBoxLayout(self.widget)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(8)
            self.label = QLabel(text, self.widget)
            self.label.setCursor(Qt.PointingHandCursor)
            self.label.mousePressEvent = lambda *_: self.checkbox.setChecked(not self.checkbox.isChecked())
            layout.addWidget(self.label)
            layout.addWidget(self.checkbox)
            layout.addStretch()
        else:
            self.checkbox.setText(text)
            self.widget = self.checkbox

    def get_value(self):
        return self.checkbox.isChecked()

    def set_value(self, value):
        self.checkbox.setChecked(bool(value) if value is not None else self.default)



class SettingSpinBox(BaseSettingItem):
    def __init__(self, key, label_text="", min_val=1, max_val=50, default=1, parent=None):
        super().__init__(key, default)
        self.widget = QWidget(parent)
        self.widget.setObjectName("noback")

        layout = QHBoxLayout(self.widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        if label_text:
            self.label = QLabel(label_text, self.widget)
            layout.addWidget(self.label)

        self.spin = QSpinBox(self.widget)
        self.spin.setRange(min_val, max_val)
        self.spin.setValue(default)
        layout.addWidget(self.spin)
        layout.addStretch()

    def get_value(self):
        return self.spin.value()

    def set_value(self, value):
        try:
            self.spin.setValue(int(value) if value is not None else self.default)
        except Exception:
            self.spin.setValue(self.default)


class SettingComboBox(BaseSettingItem):
    def __init__(self, key, label_text="", items=None, default=None, stretch=False, parent=None):
        super().__init__(key, default)
        self.widget = QWidget(parent)
        self.widget.setObjectName("noback")
        
        layout = QHBoxLayout(self.widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        if label_text:
            self.label = QLabel(label_text, self.widget)
            layout.addWidget(self.label)

        self.combo = QComboBox(self.widget)
        if stretch:
            layout.addWidget(self.combo, 1)
        else:
            layout.addWidget(self.combo)
            layout.addStretch()

        if items:
            self.set_items(items)
            if default is not None:
                self.set_value(default)

    def set_items(self, items):
        self.combo.clear()
        if isinstance(items, dict):
            for k, v in items.items():
                self.combo.addItem(str(k), v)
        elif isinstance(items, (list, tuple)):
            for item in items:
                if isinstance(item, (list, tuple)) and len(item) == 2:
                    self.combo.addItem(str(item[0]), item[1])
                else:
                    self.combo.addItem(str(item), item)

    def get_value(self):
        data = self.combo.currentData()
        if data is not None:
            return data
        return self.combo.currentText()

    def set_value(self, value):
        if value is None:
            value = self.default
        idx = self.combo.findData(value)
        if idx >= 0:
            self.combo.setCurrentIndex(idx)
            return
        idx = self.combo.findText(str(value))
        if idx >= 0:
            self.combo.setCurrentIndex(idx)


class SettingTextEdit(BaseSettingItem):
    def __init__(self, key, default="", placeholder="", min_height=70, parent=None):
        super().__init__(key, default)
        self.text_edit = QTextEdit(parent)
        self.text_edit.setPlaceholderText(placeholder)
        self.text_edit.setMinimumHeight(min_height)
        self.text_edit.setObjectName("detail_description")
        self.text_edit.viewport().setStyleSheet("background: transparent;")
        self.widget = self.text_edit

    def get_value(self):
        return self.text_edit.toPlainText().strip()

    def set_value(self, value):
        self.text_edit.setPlainText(str(value) if value is not None else self.default)


class BaseSettingsTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._items = []

    def register_item(self, item):
        self._items.append(item)
        return item

    def set_data(self, data):
        if not isinstance(data, dict):
            return
        for item in self._items:
            if item.key in data:
                item.set_value(data[item.key])

    def get_data(self):
        result = {}
        for item in self._items:
            result[item.key] = item.get_value()
        return result


class GeneralTab(BaseSettingsTab):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setSpacing(16)
        layout.setContentsMargins(16, 16, 16, 16)

        path_group = QGroupBox("기본 저장 경로")
        path_group.setObjectName('group_box')
        path_layout = QVBoxLayout(path_group)
        self.path_item = self.register_item(
            SettingPathEdit("src", default="", placeholder="저장 폴더를 선택하세요", parent=self)
        )
        path_layout.addWidget(self.path_item.widget)
        layout.addWidget(path_group)

        theme_group = QGroupBox("테마")
        theme_group.setObjectName('group_box')
        theme_layout = QVBoxLayout(theme_group)
        self.theme_item = self.register_item(
            SettingComboBox("theme", label_text="테마 선택:", stretch=True, default="DARK", parent=self)
        )
        self._refresh_theme_items()
        theme_layout.addWidget(self.theme_item.widget)
        layout.addWidget(theme_group)

        layout.addStretch()

    def _refresh_theme_items(self):
        data_iteam.rest()
        items = [(k, v) for k, v in data_iteam.THEME_DATA.items()]
        self.theme_item.set_items(items)
        inv_map = {v: k for k, v in data_iteam.THEME_DATA.items()}
        current_theme = inv_map.get(data_iteam.THEME_NAME, None)
        if current_theme:
            self.theme_item.combo.setCurrentText(current_theme)

    def set_data(self, data):
        self._refresh_theme_items()
        super().set_data(data)


class DownloadTab(BaseSettingsTab):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.epub_data = ep.merge_epub_data(None)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)

        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setSpacing(14)
        layout.setContentsMargins(16, 16, 16, 16)

        down_group = QGroupBox("다운로드 파일 옵션")
        down_group.setObjectName('group_box')
        down_layout = QVBoxLayout(down_group)
        down_layout.setSpacing(8)

        self.origin_name_item = self.register_item(
            SettingCheckBox("origin_name", text="원문 제목으로 파일 저장", default=False, parent=self)
        )
        down_layout.addWidget(self.origin_name_item.widget)
        
        self.no_change_text_item = self.register_item(
            SettingCheckBox("change_no_mark", text="따옴표 자동 변경 금지", default=False, parent=self)
        )
        down_layout.addWidget(self.no_change_text_item.widget)

        self.raw_text_item = self.register_item(
            SettingCheckBox("RAW_TEXT", text="원문(RAW) 다운로드", default=False, parent=self)
        )
        down_layout.addWidget(self.raw_text_item.widget)
        
        raw_desc = QLabel("• 줄바꿈 구조를 원문 그대로 유지하여 TXT로 함께 저장합니다.\n• AI 번역 시에도 원문 줄바꿈 기준을 유지합니다.")
        raw_desc.setObjectName("lbl_original_title")
        raw_desc.setWordWrap(True)
        down_layout.addWidget(raw_desc)

        self.use_ruby_item = self.register_item(
            SettingCheckBox("USE_RUBY", text="ruby 사용하기", default=False, parent=self)
        )
        down_layout.addWidget(self.use_ruby_item.widget)

        self.remove_dup_ruby_item = self.register_item(
            SettingCheckBox("remove_duplicate_ruby", text="중복 루비 제거 (원문과 루비가 같으면 숨김)", default=True, parent=self)
        )
        down_layout.addWidget(self.remove_dup_ruby_item.widget)

        layout.addWidget(down_group)

        epub_group = QGroupBox("EPUB 설정")
        epub_group.setObjectName('group_box')
        epub_layout = QHBoxLayout(epub_group)
        epub_label = QLabel("EPUB 서식 및 본문 레이아웃 설정")
        epub_btn = QPushButton("EPUB 상세 설정")
        epub_btn.setObjectName("secondaryBtn")
        epub_btn.clicked.connect(self.open_epub_settings)
        epub_layout.addWidget(epub_label)
        epub_layout.addStretch()
        epub_layout.addWidget(epub_btn)
        layout.addWidget(epub_group)


        layout.addStretch()

        scroll.setWidget(widget)
        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.addWidget(scroll)

    def open_epub_settings(self):
        dlg = ep.EpubSettingsDialog(self.epub_data, self)
        if dlg.exec():
            self.epub_data = dlg.get_config()

    def set_data(self, data):
        super().set_data(data)
        if isinstance(data, dict) and "epub_data" in data:
            self.epub_data = ep.merge_epub_data(data["epub_data"])

    def get_data(self):
        data = super().get_data()
        try:
            val = self.epub_data.get("epub_data") if isinstance(self.epub_data, dict) else self.epub_data
            data["epub_data"] = val
        except Exception:
            data["epub_data"] = None
        return data


class TranslationTab(BaseSettingsTab):
    def __init__(self, parent=None):
        super().__init__(parent)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)

        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setSpacing(14)
        layout.setContentsMargins(16, 16, 16, 16)

        prompt_group = QGroupBox("사용자 지정 AI 프롬프트")
        prompt_group.setObjectName('group_box')
        prompt_layout = QVBoxLayout(prompt_group)
        self.ai_prompt_item = self.register_item(
            SettingTextEdit(
                "AI_PROMPT",
                placeholder="AI 번역 시 사용할 추가 프롬프트를 입력하세요.\n비워두면 기본 번역 프롬프트만 사용합니다.",
                parent=self
            )
        )
        prompt_layout.addWidget(self.ai_prompt_item.widget)
        layout.addWidget(prompt_group)
        
        self.miniprom = self.register_item(
            SettingCheckBox("miniprom", text="미니 프롬프트 사용", default=False, parent=self)
        )
        layout.addWidget(self.miniprom.widget)
        
        desc = QLabel("• 적은 토큰을 위해 미니 프롬프트를 사용합니다.")
        desc.setObjectName("lbl_original_title")
        desc.setWordWrap(True)
        layout.addWidget(desc)
        
        self.auto_check = self.register_item(
            SettingCheckBox("auto_check", text="자동 일본어 치환 사용", default=False, parent=self)
        )
        layout.addWidget(self.auto_check.widget)
        
        descq = QLabel("• 번역 완료 후 자동으로 일본어를 삭제&치환 시킵니다.\n• 기준 : 일본어 글자수 1자 이상")
        descq.setObjectName("lbl_original_title")
        descq.setWordWrap(True)
        layout.addWidget(descq)

        censor_group = QGroupBox("AI 검열 우회 및 방지 옵션")
        censor_group.setObjectName('group_box')
        censor_layout = QVBoxLayout(censor_group)
        censor_layout.setSpacing(10)

        self.censor_item = self.register_item(
            SettingCheckBox("CENSOR_ADVANCED", text="세분화된 검열 옵션 활성화", default=False, clickable_label=True, parent=self)
        )
        censor_layout.addWidget(self.censor_item.widget)

        self.censor_sub_widget = QWidget(self)
        self.censor_sub_widget.setMinimumHeight(0)
        self.censor_sub_widget.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.censor_sub_widget.setStyleSheet("#trans_back{background-color: transparent;}")
        self.censor_sub_widget.setObjectName("trans_back")
        censor_sub_layout = QVBoxLayout(self.censor_sub_widget)
        censor_sub_layout.setContentsMargins(16, 2, 0, 2)
        censor_sub_layout.setSpacing(4)

        self.shuffle_item = self.register_item(
            SettingCheckBox("CENSOR_SHUFFLE", text="문맥 검열 방지 - 셔플", default=True, clickable_label=True, parent=self)
        )
        censor_sub_layout.addWidget(self.shuffle_item.widget)

        mode_items = [("단어 검열", "word"), ("줄 검열", "sentence")]
        self.mode_item = self.register_item(
            SettingComboBox("CENSOR_MODE", label_text="검열 모드", items=mode_items, default="word", stretch=False, parent=self)
        )
        censor_sub_layout.addWidget(self.mode_item.widget)

        self.papago_item = self.register_item(
            SettingCheckBox("CENSOR_PAPAGO", text="검열 항목 파파고 사전 번역 적용", default=False, clickable_label=True, parent=self)
        )
        censor_sub_layout.addWidget(self.papago_item.widget)

        self.censor_sub_widget.setVisible(False)
        self.censor_item.checkbox.toggled.connect(self.censor_sub_widget.setVisible)
        censor_layout.addWidget(self.censor_sub_widget)

        censor_desc = QLabel("※ 단어 유지 및 재시도(최대 3회), 셔플을 통해 AI 검열 회피율을 높입니다.\n(단, 셔플 활성화 시 문맥 흐름이 부자연스러울 수 있습니다.)")
        censor_desc.setObjectName("lbl_original_title")
        censor_desc.setWordWrap(True)
        censor_layout.addWidget(censor_desc)

        layout.addWidget(censor_group)

        exec_group = QGroupBox("번역 실행 옵션")
        exec_group.setObjectName('group_box')
        exec_layout = QVBoxLayout(exec_group)
        exec_layout.setSpacing(10)

        retry_items = [(f"{i}회", i) for i in range(1, 21)]
        self.max_retries_item = self.register_item(
            SettingComboBox("MAX_RETRIES", label_text="시도 횟수:", items=retry_items, default=3, stretch=False, parent=self)
        )
        exec_layout.addWidget(self.max_retries_item.widget)

        split_items = [(f"{i}단계", i) for i in range(0, 9)]
        self.max_split_depth_item = self.register_item(
            SettingComboBox("MAX_SPLIT_DEPTH", label_text="청크 분할 한계:", items=split_items, default=4, stretch=False, parent=self)
        )
        exec_layout.addWidget(self.max_split_depth_item.widget)

        self.one_max_item = self.register_item(
            SettingCheckBox("ONE_MAX", text="One-Max (첫 요청 시 동시 작업 수만큼 즉시 동시 요청)", default=False, clickable_label=True, parent=self)
        )
        exec_layout.addWidget(self.one_max_item.widget)

        self.multi_api_item = self.register_item(
            SettingCheckBox("MULTI_API_CONCURRENT", text="동시 진행 설정", default=False, clickable_label=True, parent=self)
        )
        exec_layout.addWidget(self.multi_api_item.widget)

        multi_api_desc = QLabel("• 여러 API 키가 등록된 경우 요청마다 다음 키로 순환하여 과부하를 분산합니다.")
        multi_api_desc.setObjectName("lbl_original_title")
        multi_api_desc.setWordWrap(True)
        exec_layout.addWidget(multi_api_desc)

        layout.addWidget(exec_group)

        start_glossary_group = QGroupBox("시작 용어집")
        start_glossary_group.setObjectName('group_box')
        start_glossary_layout = QVBoxLayout(start_glossary_group)
        start_glossary_layout.setSpacing(8)

        self.start_glossary_enabled_item = self.register_item(
            SettingCheckBox("START_GLOSSARY_ENABLED", text="시작 용어집 추출 사용", default=False, clickable_label=True, parent=self)
        )
        start_glossary_layout.addWidget(self.start_glossary_enabled_item.widget)

        self.start_glossary_preset_item = self.register_item(
            SettingComboBox("START_GLOSSARY_PRESET", label_text="프리셋 선택:", default="", stretch=True, parent=self)
        )
        start_glossary_layout.addWidget(self.start_glossary_preset_item.widget)

        self.start_glossary_sub_widget = QWidget(self)
        self.start_glossary_sub_widget.setObjectName("trans_back")
        self.start_glossary_sub_widget.setStyleSheet("#trans_back{background-color: transparent;}")
        sg_sub_layout = QVBoxLayout(self.start_glossary_sub_widget)
        sg_sub_layout.setContentsMargins(16, 2, 0, 2)
        sg_sub_layout.setSpacing(6)

        sg_percent_items = [(f"{v}%", v) for v in range(10, 101, 10)]
        self.start_glossary_percent_item = self.register_item(
            SettingComboBox("START_GLOSSARY_PERCENT", label_text="분석 비율:", items=sg_percent_items, default=20, stretch=False, parent=self)
        )
        sg_sub_layout.addWidget(self.start_glossary_percent_item.widget)

        sg_chunk_items = [(f"{v:,}자", v) for v in range(3000, 35001, 2000)]
        self.start_glossary_chunk_item = self.register_item(
            SettingComboBox("START_GLOSSARY_CHUNK", label_text="청크 글자수:", items=sg_chunk_items, default=5000, stretch=False, parent=self)
        )
        sg_sub_layout.addWidget(self.start_glossary_chunk_item.widget)

        self.start_glossary_sub_widget.setVisible(False)
        self.start_glossary_preset_item.combo.currentIndexChanged.connect(self._update_start_glossary_sub_visibility)
        start_glossary_layout.addWidget(self.start_glossary_sub_widget)
        layout.addWidget(start_glossary_group)

        review_group = QGroupBox("검사 번역")
        review_group.setObjectName('group_box')
        review_layout = QVBoxLayout(review_group)
        review_layout.setSpacing(8)

        self.review_use_ai_item = self.register_item(
            SettingCheckBox("REVIEW_USE_AI", text="검사 번역 AI 사용", default=False, clickable_label=True, parent=self)
        )
        review_layout.addWidget(self.review_use_ai_item.widget)

        self.review_ai_preset_item = self.register_item(
            SettingComboBox("REVIEW_AI_PRESET", label_text="검사 AI 프리셋:", default="", stretch=True, parent=self)
        )
        review_layout.addWidget(self.review_ai_preset_item.widget)
        layout.addWidget(review_group)

        self._refresh_preset_items()
        layout.addStretch()

        scroll.setWidget(widget)
        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.addWidget(scroll)

    def _refresh_preset_items(self):
        raw = load_sys_data()
        presets = raw.get("pre", {}) if isinstance(raw, dict) else {}
        items = [("선택 안 함", "")]
        if isinstance(presets, dict):
            for name in sorted(presets.keys()):
                items.append((name, name))
        self.start_glossary_preset_item.set_items(items)
        self.review_ai_preset_item.set_items(items)

    def _update_start_glossary_sub_visibility(self):
        preset_val = self.start_glossary_preset_item.get_value()
        self.start_glossary_sub_widget.setVisible(bool(preset_val))

    def set_data(self, data):
        self._refresh_preset_items()
        super().set_data(data)
        self.censor_sub_widget.setVisible(self.censor_item.get_value())
        self._update_start_glossary_sub_visibility()


class SystemTab(BaseSettingsTab):
    def __init__(self, parent=None):
        super().__init__(parent)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)

        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setSpacing(14)
        layout.setContentsMargins(16, 16, 16, 16)

        news_group = QGroupBox("근황")
        news_group.setObjectName('group_box')
        news_layout = QVBoxLayout(news_group)
        self.author_news_max_pages_item = self.register_item(
            SettingSpinBox("author_news_max_pages", label_text="최대 갱신 페이지:", min_val=1, max_val=50, default=1, parent=self)
        )
        news_layout.addWidget(self.author_news_max_pages_item.widget)
        layout.addWidget(news_group)

        sys_group = QGroupBox("시스템 동작")
        sys_group.setObjectName('group_box')
        sys_layout = QVBoxLayout(sys_group)
        sys_layout.setSpacing(8)

        self.independent_win_item = self.register_item(
            SettingCheckBox("open_site_independent_window", text="사이트 독립창 열기", default=False, parent=self)
        )
        sys_layout.addWidget(self.independent_win_item.widget)

        self.no_open_folder_item = self.register_item(
            SettingCheckBox("no_open_folder_on_download", text="다운로드 시 폴더 열지 않기", default=False, parent=self)
        )
        sys_layout.addWidget(self.no_open_folder_item.widget)

        layout.addWidget(sys_group)

        cache_group = QGroupBox("캐시 관리")
        cache_group.setObjectName('group_box')
        cache_layout = QVBoxLayout(cache_group)
        cache_layout.setSpacing(8)

        btn_work_cache = QPushButton("작품 데이터 캐시 지우기", self)
        btn_work_cache.setObjectName("secondaryBtn")
        btn_work_cache.clicked.connect(self._clear_work_cache)
        cache_layout.addWidget(btn_work_cache)

        btn_trans_cache = QPushButton("번역 캐시 지우기", self)
        btn_trans_cache.setObjectName("secondaryBtn")
        btn_trans_cache.clicked.connect(self._clear_trans_cache)
        cache_layout.addWidget(btn_trans_cache)

        btn_news_cache = QPushButton("작가 근황 캐시 지우기", self)
        btn_news_cache.setObjectName("secondaryBtn")
        btn_news_cache.clicked.connect(self._clear_news_cache)
        cache_layout.addWidget(btn_news_cache)

        btn_qr_cache = QPushButton("번역 목록 캐시 지우기", self)
        btn_qr_cache.setObjectName("secondaryBtn")
        btn_qr_cache.clicked.connect(self._clear_qr_cache)
        cache_layout.addWidget(btn_qr_cache)

        btn_raw_title_cache = QPushButton("원문 제목 캐시 지우기", self)
        btn_raw_title_cache.setObjectName("secondaryBtn")
        btn_raw_title_cache.clicked.connect(self._clear_raw_title_cache)
        cache_layout.addWidget(btn_raw_title_cache)

        layout.addWidget(cache_group)
        layout.addStretch()

        scroll.setWidget(widget)
        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.addWidget(scroll)

    def _confirm_clear(self, label):
        reply = QMessageBox.question(
            self,
            "캐시 지우기",
            f"{label} 항목을 지우시겠습니까?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        return reply == QMessageBox.StandardButton.Yes

    def _clear_sqlite_db(self, db_path, label):
        if not self._confirm_clear(label):
            return
        try:
            if os.path.exists(db_path):
                with sqlite3.connect(db_path) as conn:
                    cur = conn.cursor()
                    cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
                    for (tname,) in cur.fetchall():
                        cur.execute(f'DELETE FROM "{tname}"')
                    conn.commit()
            QMessageBox.information(self, "완료", f"{label} 항목을 지웠습니다.")
        except Exception as e:
            QMessageBox.critical(self, "오류", f"캐시 삭제 실패: {e}")

    def _clear_json_file(self, file_path, label):
        if not self._confirm_clear(label):
            return
        try:
            if os.path.exists(file_path):
                os.remove(file_path)
            QMessageBox.information(self, "완료", f"{label} 항목을 지웠습니다.")
        except Exception as e:
            QMessageBox.critical(self, "오류", f"캐시 삭제 실패: {e}")

    def _clear_work_cache(self):
        self._clear_sqlite_db(sys_config.DB_FILE_WORKED, "작품 데이터 캐시")

    def _clear_trans_cache(self):
        self._clear_sqlite_db(sys_config.DB_FILE_TRANS, "번역 캐시")

    def _clear_news_cache(self):
        self._clear_json_file(sys_config.DATA_FILE_AUTHOR_NEWS, "작가 근황 캐시")

    def _clear_qr_cache(self):
        qr_path = os.path.join("DATA", "qr_cache.json")
        self._clear_json_file(qr_path, "번역 목록 캐시")

    def _clear_raw_title_cache(self):
        if not self._confirm_clear("원문 제목 캐시"):
            return
        try:
            data = load_sys_data()
            items = data.get("list", {})
            if isinstance(items, dict):
                for entry in items.values():
                    if isinstance(entry, dict) and "original_title" in entry:
                        entry.pop("original_title", None)
                save_sys_data(data)
            QMessageBox.information(self, "완료", "원문 제목 캐시 항목을 지웠습니다.")
        except Exception as e:
            QMessageBox.critical(self, "오류", f"캐시 삭제 실패: {e}")


class InfoTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.setContentsMargins(20, 20, 20, 20)

        version_str = vsc.V
        version_label = QLabel(f"<b>MINE DOWNLOADER</b><br>{version_str}")
        version_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(version_label)

        layout.addSpacing(10)

        link_layout = QHBoxLayout()
        link_layout.setSpacing(12)

        def create_link_btn(text, url: str):
            btn = QPushButton(text)
            btn.setCursor(Qt.PointingHandCursor)
            if "UpdateView" == url:
                btn.clicked.connect(lambda: im.UpdateView(self).show())
            else:
                btn.clicked.connect(lambda: data_iteam.open_external_url(url))
            return btn

        btn_opinion = create_link_btn("의견 보내기", "https://minekmj.github.io/Novel-Syosetu-Kakuyomu-Downloader-Translator/opinion/home.html")
        btn_release = create_link_btn("릴리즈", "https://github.com/Minekmj/Novel-Syosetu-Kakuyomu-Downloader-Translator/releases")
        btn_github = create_link_btn("GitHub", "https://github.com/Minekmj/Novel-Syosetu-Kakuyomu-Downloader-Translator")
        btn_update = create_link_btn("업데이트 내역", "UpdateView")

        link_layout.addStretch(1)
        link_layout.addWidget(btn_opinion)
        link_layout.addWidget(btn_release)
        link_layout.addWidget(btn_github)
        link_layout.addWidget(btn_update)
        link_layout.addStretch(1)

        layout.addLayout(link_layout)
        layout.addStretch()

    def set_data(self, data):
        pass

    def get_data(self):
        return {}


class PathSettingsDialog(QDialog):
    def __init__(self, initial_data=None, parent=None):
        if isinstance(initial_data, QWidget) and parent is None:
            parent = initial_data
            initial_data = None
        super().__init__(parent)
        self.setWindowTitle("환경 설정")
        self.resize(580, 520)
        self.setMinimumSize(500, 420)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(16, 16, 16, 16)
        main_layout.setSpacing(12)

        self.tab_widget = QTabWidget(self)
        self.tab_widget.setObjectName("settingsTab")
        main_layout.addWidget(self.tab_widget)

        self.general_tab = GeneralTab(self)
        self.download_tab = DownloadTab(self)
        self.translation_tab = TranslationTab(self)
        self.system_tab = SystemTab(self)
        self.info_tab = InfoTab(self)

        self.tab_widget.addTab(self.general_tab, "일반")
        self.tab_widget.addTab(self.download_tab, "다운로드 / 출력")
        self.tab_widget.addTab(self.translation_tab, "번역 / 검열")
        self.tab_widget.addTab(self.system_tab, "시스템")
        self.tab_widget.addTab(self.info_tab, "정보")

        bottom_layout = QHBoxLayout()
        bottom_layout.addStretch()

        cancel_btn = QPushButton("취소", self)
        cancel_btn.clicked.connect(self.reject)
        bottom_layout.addWidget(cancel_btn)

        save_btn = QPushButton("저장", self)
        save_btn.setObjectName("primaryBtn")
        save_btn.setDefault(True)
        save_btn.clicked.connect(self.accept)
        bottom_layout.addWidget(save_btn)

        main_layout.addLayout(bottom_layout)

        if initial_data:
            self.set_data(initial_data)

    def set_data(self, data):
        if not isinstance(data, dict):
            return
        self.general_tab.set_data(data)
        self.download_tab.set_data(data)
        self.translation_tab.set_data(data)
        self.system_tab.set_data(data)
        self.info_tab.set_data(data)

    def get_data(self):
        result = {}
        result.update(self.general_tab.get_data())
        result.update(self.download_tab.get_data())
        result.update(self.translation_tab.get_data())
        result.update(self.system_tab.get_data())
        result.update(self.info_tab.get_data())
        export_env_settings(result)
        return result

    @property
    def path_edit(self):
        return self.general_tab.path_item.edit

    @property
    def theme_combo(self):
        return self.general_tab.theme_item.combo

    @property
    def origin_name_toggle(self):
        return self.download_tab.origin_name_item.checkbox

    @property
    def raw_text_toggle(self):
        return self.download_tab.raw_text_item.checkbox

    @property
    def epub_data(self):
        return self.download_tab.epub_data

    @epub_data.setter
    def epub_data(self, value):
        self.download_tab.epub_data = value

    @property
    def ai_prompt_edit(self):
        return self.translation_tab.ai_prompt_item.text_edit

    @property
    def censor_toggle(self):
        return self.translation_tab.censor_item.checkbox

    @property
    def censor_sub_widget(self):
        return self.translation_tab.censor_sub_widget

    @property
    def shuffle_toggle(self):
        return self.translation_tab.shuffle_item.checkbox

    @property
    def mode_combo(self):
        return self.translation_tab.mode_item.combo

    @property
    def papago_toggle(self):
        return self.translation_tab.papago_item.checkbox

    def open_epub_settings(self):
        self.download_tab.open_epub_settings()

    def set_epub_data(self, data):
        self.download_tab.set_data({"epub_data": data})

    def get_epub_data(self):
        return self.download_tab.get_data().get("epub_data")

    def browse_folder(self):
        self.general_tab.path_item.browse()

    def get_theme_display_name(self):
        return self.theme_combo.currentText()

    def get_raw_text(self):
        return self.download_tab.raw_text_item.get_value()

    def get_origin_name(self):
        return self.download_tab.origin_name_item.get_value()

    def get_ai_prompt(self):
        return self.translation_tab.ai_prompt_item.get_value()

    def get_censor_advanced(self):
        return self.translation_tab.censor_item.get_value()

    def get_censor_shuffle(self):
        return self.translation_tab.shuffle_item.get_value()

    def get_censor_mode(self):
        return self.translation_tab.mode_item.get_value()

    def get_censor_papago(self):
        return self.translation_tab.papago_item.get_value()
