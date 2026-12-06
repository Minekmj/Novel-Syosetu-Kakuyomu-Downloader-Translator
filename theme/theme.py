import json

from system.src import get_resource_path
from .theme_tools import make_dark_theme, make_light_theme

THEMES = {}
THEME_DATA = {}
THEME_COLORS = {}


def _load_themes_from_json():
    json_path = get_resource_path('theme/theme.json')
    with open(json_path, 'r', encoding='utf-8') as f:
        raw = json.load(f)

    themes_cfg = raw.get('themes', raw)
    for key, cfg in themes_cfg.items():
        colors = cfg.get('colors', {})
        dv = cfg.get('dv') or None
        theme_type = cfg.get('type', 'dark')
        builder = make_light_theme if theme_type == 'light' else make_dark_theme
        surface2_color, theme_dict = builder(colors, dv=dv)
        THEMES[key] = theme_dict
        THEME_COLORS[key] = surface2_color
        display_name = cfg.get('display_name', key)
        THEME_DATA[display_name] = key


_load_themes_from_json()
THEME_LAVENDER = THEMES.get('LAVENDER', next(iter(THEMES.values()), {}))
