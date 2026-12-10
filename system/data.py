import json
import os
import re
import platform
import subprocess

from PySide6.QtGui import QColor

import theme.theme as theme
from system.load_save import load_data, save_data
from system.src import get_resource_path

THEME_DATA = theme.THEME_DATA
THEME_NAME = "LAVENDER"
MINIMAL_DARK_THEME = ""

VAR_PATTERN = re.compile(r"\|([a-zA-Z0-9_]+)\|\|")


def build_qss(template_qss: str, theme_dict: dict) -> str:
    preprocessed = {}
    for k, v in theme_dict.items():
        if v is None:
            preprocessed[k] = ""
            continue

        v_str = str(v).strip()
        if k.startswith("dv_") and v_str and not v_str.endswith(";"):
            preprocessed[k] = f"{v_str};"
        else:
            preprocessed[k] = str(v)

    return VAR_PATTERN.sub(lambda m: preprocessed.get(m.group(1), ""), template_qss)


def rest():
    global THEME_NAME, MINIMAL_DARK_THEME

    THEME_NAME = load_data().get("theme", "LAVENDER")
    css_file_path = get_resource_path("css/main.qss")

    try:
        with open(css_file_path, "r", encoding="UTF-8") as f:
            qss_content = f.read()

        theme_dict = theme.THEMES.get(THEME_NAME)
        if theme_dict is None:
            theme_dict = theme.THEMES.get("LAVENDER")
            THEME_NAME = "LAVENDER"

        MINIMAL_DARK_THEME = build_qss(qss_content, theme_dict)
        raw_color = get_item_background_color("CardFrame_ui", MINIMAL_DARK_THEME)

        def replace_color_to_rgba(match):
            hex_code = match.group(0)
            color = QColor(hex_code)
            return f"rgba({color.red()}, {color.green()}, {color.blue()}, 0.4)"

        transparent_gradient = re.sub(
            r"#[0-9a-fA-F]{6}", replace_color_to_rgba, raw_color
        )
        MINIMAL_DARK_THEME = change_item_background_color(
            "CardFrame_ui", MINIMAL_DARK_THEME, transparent_gradient
        )

    except FileNotFoundError:
        print(f"CSS 파일을 찾을 수 없습니다: {css_file_path}")


def return_theme():
    return theme.THEME_COLORS.get(THEME_NAME, "#000000")


def get_item_background_color(item, MINIMAL_DARK_THEME):
    th = str(MINIMAL_DARK_THEME)
    data = th[th.find(item):]
    return re.search(r'background-color\s*:\s*([^;]+);', data).group(1).strip()

def get_now_back_color(item):
    global MINIMAL_DARK_THEME
    rest()
    th = str(MINIMAL_DARK_THEME)
    data = th[th.find(item):]
    match = re.search(r'background-color\s*:\s*([^;]+);', data)
    if match:
        return match.group(1).strip()
    return None

def change_item_background_color(item, MINIMAL_DARK_THEME, new_color):
    th = str(MINIMAL_DARK_THEME)
    item_index = th.find(item)
    if item_index == -1:
        return th

    prefix = th[:item_index]
    target_data = th[item_index:]

    updated_data = re.sub(
        r'(background-color\s*:\s*)[^;]+(;)',
        rf'\g<1>{new_color}\2',
        target_data,
        count=1
    )

    return prefix + updated_data


def open_folder(path):
    if path == "./out/":
        path = os.path.join(os.getcwd(), "out")

    if not path or not os.path.exists(path):
        return

    try:
        if platform.system() == "Windows":
            os.startfile(path)
        elif platform.system() == "Darwin":
            subprocess.run(["open", path])
        else:
            subprocess.run(["xdg-open", path])
    except Exception as e:
        print(f"폴더 열기 실패: {e}")

def should_open_folder_on_download() -> bool:
    from app_state import state
    val = state.get("minedown_setting_no_open_folder_on_download")
    if val is None or val == "":
        val = load_data().get("no_open_folder_on_download", False)
    else:
        val = str(val).lower() == "true"
    return not bool(val)


def open_external_url(url: str) -> None:
    if not url:
        return
    import shutil
    import webbrowser
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    from app_state import state

    indep = state.get("minedown_setting_open_site_independent_window")
    if indep is None or indep == "":
        is_independent = bool(load_data().get("open_site_independent_window", False))
    else:
        is_independent = str(indep).lower() == "true"

    if not is_independent:
        QDesktopServices.openUrl(QUrl(url))
        return

    if os.name == "nt":
        candidates = [
            shutil.which("chrome"),
            shutil.which("chrome.exe"),
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
            shutil.which("msedge"),
            shutil.which("msedge.exe"),
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        ]
        for exe in candidates:
            if exe and os.path.exists(exe):
                try:
                    subprocess.Popen([exe, "--new-window", url])
                    return
                except Exception:
                    pass
    else:
        for cmd in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
            exe = shutil.which(cmd)
            if exe:
                try:
                    subprocess.Popen([exe, "--new-window", url])
                    return
                except Exception:
                    pass

    webbrowser.open_new(url)
