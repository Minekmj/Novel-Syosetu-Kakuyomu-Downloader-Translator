from src.app_state import state

import os
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QWidget, QLineEdit, QFileDialog, QMessageBox
from .ui_factory import create_layout, create_label, create_button
from .file_utils import extract_title


class FilePanel(QWidget):
    file_selected = Signal(str, str, str)
    files_selected = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.file_path = ''
        self.file_title = ''
        self.file_entries = []
        self.init_ui()

    def init_ui(self):
        layout = create_layout('v', spacing=5, parent=self)

        self.drop_label = create_label('TXT 또는 JSON 파일을 여기에 드래그하세요 (다중 선택 가능)', 'dropArea')
        self.drop_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.drop_label.setMinimumHeight(48)
        self.drop_label.setMaximumHeight(54)
        layout.addWidget(self.drop_label)

        file_row = create_layout('h')
        self.file_edit = QLineEdit()
        self.file_edit.setReadOnly(True)
        self.file_edit.setPlaceholderText('번역할 TXT 또는 JSON 파일 선택 (여러 파일 선택 가능)')
        self.file_edit.setMinimumHeight(35)
        file_row.addWidget(self.file_edit, 1)
        file_row.addWidget(create_button('파일 찾기', self.browse_file, w=90))
        layout.addLayout(file_row)

    def browse_file(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            '번역할 파일 선택',
            state.get("minedown_setting_src", "./out/"),
            '지원 파일 (*.txt *.json)'
        )
        if paths:
            self.set_files(paths)

    def set_file(self, path):
        self.set_files([path])

    def set_files(self, paths):
        valid_paths = []
        seen = set()
        for p in paths or []:
            if not p:
                continue
            norm = os.path.abspath(p)
            if p.lower().endswith(('.txt', '.json')) and norm not in seen:
                seen.add(norm)
                valid_paths.append(p)

        if not valid_paths:
            QMessageBox.warning(self, '알림', 'TXT 또는 JSON 파일만 선택할 수 있습니다.')
            return

        entries = []
        for p in valid_paths:
            title = extract_title(p)
            kind = 'JSON 복원/재번역' if p.lower().endswith('.json') else 'TXT 전체 번역'
            entries.append({'path': p, 'title': title, 'kind': kind})

        self.file_entries = entries
        self.file_path = entries[0]['path']
        self.file_title = entries[0]['title']

        if len(entries) == 1:
            e = entries[0]
            self.file_edit.setText(e['path'])
            self.drop_label.setText(f"선택됨: {os.path.basename(e['path'])}")
            self.file_selected.emit(e['path'], e['title'], e['kind'])
        else:
            names = ', '.join(os.path.basename(e['path']) for e in entries)
            self.file_edit.setText(f"[{len(entries)}개 파일] {names}")
            self.drop_label.setText(f"선택됨: {len(entries)}개 파일")

        self.files_selected.emit(entries)
