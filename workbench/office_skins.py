"""Open community Pixel Office skin pack validator, catalog, and SQLite persistence."""
import copy
import json
import re

from .office_skins_catalog import EXTRA_BUILTIN_SKINS
from .store import Problem, now, rows, uid

SKIN_PACK_FORMAT = "apliot.skin-pack.v1"
MAX_CUSTOM_SKINS = 100
MAX_CUSTOM_ELEMENTS = 24
MAX_ELEMENT_SIZE = 16

SKIN_CATEGORIES = ("light", "dark", "specialty")
WALL_PATTERNS = ("solid", "panel", "brick", "wainscot")
FLOOR_PATTERNS = ("oak", "checker", "terrazzo", "tech-grid")
ELEMENT_ZONES = ("floor", "wall", "rug")

_HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
_RGBA_RE = re.compile(
    r"^rgba\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(0|1|0?\.\d+)\s*\)$"
)
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
_ELEM_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")

_CUSTOM_SKINS_META_KEY = "office_skins:custom"
_SKIN_STATS_META_KEY = "office_skins:stats"

PALETTE_HEX_KEYS = (
    "wallBg",
    "wallTrim",
    "floorBg",
    "floorAccent",
    "outerBg",
    "deskTop",
    "deskFront",
    "deskTrim",
    "plinthBorder",
    "plinthText",
    "plinthSub",
    "rackFill",
    "ceoCarpet",
    "ceoDesk",
    "accentGlow",
    "windowFrame",
)


def validate_hex_color(value, label="颜色"):
    """Validate and normalize a strict #RRGGBB hex color."""
    clean = str(value or "").strip()
    if not _HEX_RE.match(clean):
        raise Problem(f"{label}须为 #RRGGBB 十六进制色值")
    return "#" + clean[1:].upper()


def validate_safe_rgba(value, label="背景色"):
    """Validate either #RRGGBB or clamped rgba(r, g, b, a) with zero CSS injection risk."""
    clean = str(value or "").strip()
    if _HEX_RE.match(clean):
        return "#" + clean[1:].upper()
    m = _RGBA_RE.match(clean)
    if not m:
        raise Problem(f"{label}须为 #RRGGBB 或 rgba(r, g, b, a)")
    r, g, b = int(m.group(1)), int(m.group(2)), int(m.group(3))
    a = float(m.group(4))
    if not (0 <= r <= 255 and 0 <= g <= 255 and 0 <= b <= 255 and 0.0 <= a <= 1.0):
        raise Problem(f"{label} RGBA 分量超出合法范围")
    a_str = f"{a:.2f}".rstrip("0").rstrip(".") or "0"
    return f"rgba({r}, {g}, {b}, {a_str})"


def sanitize_skin_id(raw_id, fallback_prefix="skin"):
    """Return a safe lowercase slug ID (<= 48 chars)."""
    s = str(raw_id or "").strip().lower()
    s = re.sub(r"[^a-z0-9_-]+", "-", s).strip("-_")[:48]
    if _SLUG_RE.match(s):
        return s
    return f"{fallback_prefix}-{uid()[:8]}"


def _clean_short_text(val, max_len):
    s = re.sub(r"[\x00-\x1f\x7f<>`]", "", str(val or "")).strip()
    return s[:max_len]


def validate_skin_palette(raw):
    """Strictly validate an optional skin palette override dict."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise Problem("皮肤调色板格式无效")
    out = {}
    for k in PALETTE_HEX_KEYS:
        if k in raw and raw[k] not in (None, ""):
            out[k] = validate_hex_color(raw[k], f"调色板 {k}")
    if "plinthBg" in raw and raw["plinthBg"] not in (None, ""):
        out["plinthBg"] = validate_safe_rgba(raw["plinthBg"], "调色板 plinthBg")
    if "wallPattern" in raw and raw["wallPattern"] not in (None, ""):
        wp = str(raw["wallPattern"]).strip()
        if wp not in WALL_PATTERNS:
            raise Problem("不支持的墙面纹理样式")
        out["wallPattern"] = wp
    if "floorPattern" in raw and raw["floorPattern"] not in (None, ""):
        fp = str(raw["floorPattern"]).strip()
        if fp not in FLOOR_PATTERNS:
            raise Problem("不支持的地板纹理样式")
        out["floorPattern"] = fp
    if "signText" in raw and raw["signText"] is not None:
        out["signText"] = _clean_short_text(raw["signText"], 20)
    if "neonText" in raw and raw["neonText"] is not None:
        out["neonText"] = _clean_short_text(raw["neonText"], 14)
    for bkey in ("isDark", "atc"):
        if bkey in raw and raw[bkey] is not None:
            if not isinstance(raw[bkey], bool):
                raise Problem(f"调色板 {bkey} 须为布尔值")
            out[bkey] = raw[bkey]
    return out or None


def sanitize_skin_palette_loose(raw):
    """Best-effort sanitizer for persisted meta reads without raising."""
    if not isinstance(raw, dict):
        return None
    try:
        return validate_skin_palette(raw)
    except Problem:
        return None


def validate_custom_element(raw, idx=0):
    """Validate one 16x16 CSP-safe community pixel element definition."""
    if not isinstance(raw, dict):
        raise Problem("自定义像素元素格式无效")
    raw_id = str(raw.get("id") or f"el-{idx + 1}").strip().lower()
    raw_id = re.sub(r"[^a-z0-9_-]+", "-", raw_id).strip("-_")[:32]
    if not _ELEM_ID_RE.match(raw_id):
        raw_id = f"el-{idx + 1}-{uid()[:4]}"
    label = _clean_short_text(raw.get("label"), 16)
    if not label:
        raise Problem("自定义元素名称不能为空（1–16 字）")
    zone = str(raw.get("zone") or "floor").strip()
    if zone not in ELEMENT_ZONES:
        raise Problem("自定义元素区域须为 floor / wall / rug")
    grid = raw.get("grid", MAX_ELEMENT_SIZE)
    if isinstance(grid, bool) or grid != MAX_ELEMENT_SIZE:
        raise Problem("自定义像素元素仅支持 16×16 网格")

    pal_raw = raw.get("palette")
    if not isinstance(pal_raw, dict) or not 1 <= len(pal_raw) <= 16:
        raise Problem(f"元素「{label}」调色板须包含 1–16 种颜色")
    palette = {}
    for ch, col in pal_raw.items():
        if not isinstance(ch, str) or len(ch) != 1 or ch in (".", " "):
            raise Problem(f"元素「{label}」色板键须为非空白单字符")
        if ord(ch) < 33 or ord(ch) > 126:
            raise Problem(f"元素「{label}」色板键须为可见 ASCII 字符")
        palette[ch] = validate_hex_color(col, f"元素「{label}」色板 {ch}")

    rows_raw = raw.get("rows")
    if not isinstance(rows_raw, list) or len(rows_raw) != MAX_ELEMENT_SIZE:
        raise Problem(f"元素「{label}」点阵须恰好为 16 行")
    cleaned_rows = []
    allowed_chars = set(palette.keys()) | {".", " "}
    for r_idx, row in enumerate(rows_raw):
        if not isinstance(row, str) or len(row) != MAX_ELEMENT_SIZE:
            raise Problem(f"元素「{label}」第 {r_idx + 1} 行长度须恰好为 16")
        if any(ch not in allowed_chars for ch in row):
            raise Problem(f"元素「{label}」第 {r_idx + 1} 行包含未在 palette 中定义的像素字符")
        cleaned_rows.append(row)

    return {
        "id": raw_id,
        "label": label,
        "zone": zone,
        "grid": MAX_ELEMENT_SIZE,
        "palette": palette,
        "rows": cleaned_rows,
    }


def validate_custom_elements(raw_list):
    """Validate a list of 0..24 unique 16x16 custom pixel elements."""
    if raw_list is None:
        return []
    if not isinstance(raw_list, list):
        raise Problem("自定义元素列表无效")
    if len(raw_list) > MAX_CUSTOM_ELEMENTS:
        raise Problem(f"最多包含 {MAX_CUSTOM_ELEMENTS} 个自定义像素元素")
    out = []
    seen = set()
    for idx, item in enumerate(raw_list):
        el = validate_custom_element(item, idx)
        if el["id"] in seen:
            base = el["id"][:26]
            el["id"] = f"{base}-{idx + 1}"
        seen.add(el["id"])
        out.append(el)
    return out


def sanitize_custom_elements_loose(raw_list):
    """Best-effort load-time filter for persisted layout custom elements."""
    if not isinstance(raw_list, list):
        return []
    out = []
    seen = set()
    for idx, item in enumerate(raw_list[:MAX_CUSTOM_ELEMENTS]):
        try:
            el = validate_custom_element(item, idx)
            if el["id"] not in seen:
                seen.add(el["id"])
                out.append(el)
        except Problem:
            continue
    return out


def _validate_author(raw):
    if not isinstance(raw, dict):
        return {"name": "工作台创作者", "handle": "@creator", "url": ""}
    name = _clean_short_text(raw.get("name"), 32) or "工作台创作者"
    handle = _clean_short_text(raw.get("handle"), 32)
    if handle and not handle.startswith("@"):
        handle = "@" + handle[:31]
    url = str(raw.get("url") or "").strip()[:160]
    if url and not re.match(r"^https?://[^\s<>'\"]+$", url, re.I):
        url = ""
    return {"name": name, "handle": handle or "@creator", "url": url}


def validate_skin_pack(raw, allow_builtin=False):
    """Validate a full open community skin pack (apliot.skin-pack.v1)."""
    from . import office

    if not isinstance(raw, dict):
        raise Problem("皮肤包格式无效")
    fmt = str(raw.get("format") or SKIN_PACK_FORMAT).strip()
    if fmt != SKIN_PACK_FORMAT:
        raise Problem(f"仅支持 {SKIN_PACK_FORMAT} 皮肤包协议")

    raw_id = str(raw.get("id") or "").strip().lower()
    if raw_id.startswith("builtin-") and not allow_builtin:
        raw_id = "skin-" + raw_id.removeprefix("builtin-")[:36] + "-" + uid()[:4]
    sid = sanitize_skin_id(raw_id)
    if not allow_builtin and sid.startswith("builtin-"):
        sid = "skin-" + uid()[:8]

    name = _clean_short_text(raw.get("name"), 32)
    if not name:
        raise Problem("皮肤名称不能为空（1–32 字）")
    summary = _clean_short_text(raw.get("summary"), 140)
    category = str(raw.get("category") or "light").strip()
    if category not in SKIN_CATEGORIES:
        raise Problem("皮肤分类须为 light / dark / specialty")

    tags_raw = raw.get("tags") or []
    if not isinstance(tags_raw, list):
        raise Problem("皮肤标签格式无效")
    tags = []
    for item in tags_raw[:6]:
        t = _clean_short_text(item, 16)
        if t and t not in tags:
            tags.append(t)

    author = _validate_author(raw.get("author"))
    version = _clean_short_text(raw.get("version") or "1.0.0", 16) or "1.0.0"
    lic = _clean_short_text(raw.get("license") or "CC-BY-4.0", 24) or "CC-BY-4.0"
    forked_from = sanitize_skin_id(raw.get("forked_from"), "src") if raw.get("forked_from") else ""

    base_theme = str(raw.get("base_theme") or "").strip()
    if base_theme and base_theme not in office.THEMES:
        raise Problem("不支持的基础主题预设")

    palette = validate_skin_palette(raw.get("palette"))
    custom_elements = validate_custom_elements(raw.get("custom_elements"))
    include_layout = bool(raw.get("include_layout", True))

    preset_raw = raw.get("preset_layout")
    base_preset = copy.deepcopy(office.DEFAULT_LAYOUT)
    if isinstance(preset_raw, dict):
        for k in ("theme", "floor", "wall", "lighting", "board_open", "zones", "pet", "ceo", "stations", "profiles", "decor"):
            if k in preset_raw:
                base_preset[k] = copy.deepcopy(preset_raw[k])
    if base_theme and (not isinstance(preset_raw, dict) or "theme" not in preset_raw):
        base_preset["theme"] = base_theme
    base_preset["skin_id"] = sid
    base_preset["skin_palette"] = palette
    base_preset["custom_elements"] = custom_elements
    validated_layout = office.validate_layout(base_preset)
    validated_layout.pop("version", None)

    return {
        "format": SKIN_PACK_FORMAT,
        "id": sid,
        "builtin": bool(allow_builtin),
        "source": "builtin" if allow_builtin else str(raw.get("source") or "local"),
        "name": name,
        "summary": summary or f"{name} · 像素办公室自定义皮肤",
        "category": category,
        "tags": tags,
        "author": author,
        "version": version,
        "license": lic,
        "forked_from": forked_from,
        "base_theme": validated_layout["theme"],
        "palette": palette,
        "custom_elements": custom_elements,
        "include_layout": include_layout,
        "preset_layout": validated_layout,
        "created": int(raw.get("created") or now()),
        "updated": int(raw.get("updated") or now()),
    }


# ---------------------------------------------------------------------------
# 6 Built-in Featured Skin Packs (4 Core Presets + 2 Community Showcase Packs)
# ---------------------------------------------------------------------------

_KYOTO_ELEMENTS = [
    {
        "id": "el-matcha-set",
        "label": "抹茶茶具桌",
        "zone": "floor",
        "grid": 16,
        "palette": {
            "O": "#2D241C",
            "W": "#8D633E",
            "w": "#BA8E63",
            "G": "#4D7C0F",
            "g": "#84CC16",
            "C": "#F5F5DC",
            "T": "#D6D3D1",
        },
        "rows": [
            "................",
            "................",
            "................",
            "................",
            ".....OOOOOO.....",
            "....OCGGGGCO....",
            "...OCCCCCCCCO...",
            "..OwwwwwwwwwwO..",
            ".OWWWWWWWWWWWWO.",
            ".OWWWOTTOOOWWWO.",
            ".OWWWOTgTOOWWWO.",
            "..OOOOOOOOOOOO..",
            "..OWO......OWO..",
            "..OWO......OWO..",
            "...OO.......OO..",
            "................",
        ],
    },
    {
        "id": "el-paper-lantern",
        "label": "和风灯笼",
        "zone": "wall",
        "grid": 16,
        "palette": {
            "O": "#292018",
            "K": "#57534E",
            "R": "#FDE68A",
            "Y": "#FEF3C7",
            "A": "#D97706",
            "E": "#DC2626",
        },
        "rows": [
            ".......OO.......",
            "......OKKO......",
            ".....OOOOOO.....",
            "....ORRRRRRO....",
            "...ORRAYYARRO...",
            "...ORYYYYYYRO...",
            "...ORRREERRRO...",
            "...ORYYYYYYRO...",
            "...ORRAYYARRO...",
            "....ORRRRRRO....",
            ".....OOOOOO.....",
            "......OKKO......",
            ".......OO.......",
            ".......OO.......",
            "................",
            "................",
        ],
    },
    {
        "id": "el-bonsai",
        "label": "迷你松盆景",
        "zone": "floor",
        "grid": 16,
        "palette": {
            "O": "#241E1A",
            "G": "#15803D",
            "g": "#4ADE80",
            "D": "#166534",
            "T": "#78350F",
            "P": "#334155",
            "p": "#64748B",
        },
        "rows": [
            "................",
            ".....OOOOOO.....",
            "...OOgGGGGGOO...",
            "..OgGGGGDDDDDO..",
            "...OOOGGDDDDDO..",
            ".......OOTOO....",
            "..OOOO..OTOO....",
            ".OgGGGO.OTOO....",
            ".OGGDDOOOTOO....",
            "..OOOO..OTOO....",
            ".......OOTOO....",
            "...OOOOOOOOOO...",
            "..OPppppppppPO..",
            "..OPPPPPPPPPPO..",
            "...OOOOOOOOOO...",
            "................",
        ],
    },
]

_RETRO_ELEMENTS = [
    {
        "id": "el-neon-cab",
        "label": "赛博机台",
        "zone": "floor",
        "grid": 16,
        "palette": {
            "O": "#0F0A1E",
            "P": "#6D28D9",
            "p": "#A855F7",
            "C": "#22D3EE",
            "M": "#F472B6",
            "Y": "#FACC15",
            "D": "#1E1B4B",
        },
        "rows": [
            "...OOOOOOOOOO...",
            "..OPppppppppPO..",
            "..OPMCCCCCCMPO..",
            "..OPOOOOOOOOOPO.",
            "..OPODDDDDDDOPO.",
            "..OPODCCYMMDOPO.",
            "..OPODCYCMMDOPO.",
            "..OPODDDDDDDOPO.",
            "..OPOOOOOOOOOPO.",
            "..OPMMCCCCMMPO..",
            "..OPPPPPPPPPPO..",
            "..OPDDppppDDPO..",
            "..OPDDDDDDDDPO..",
            "..OPDDDDDDDDPO..",
            "...OOOOOOOOOO...",
            "................",
        ],
    },
    {
        "id": "el-vinyl-rack",
        "label": "黑胶唱片架",
        "zone": "floor",
        "grid": 16,
        "palette": {
            "O": "#0F172A",
            "W": "#475569",
            "w": "#64748B",
            "K": "#18181B",
            "M": "#EC4899",
            "C": "#38BDF8",
            "Y": "#FACC15",
        },
        "rows": [
            "................",
            "................",
            "..OOOOOOOOOOOO..",
            ".OWWWWWWWWWWWWO.",
            ".OWOKMOKCOKYOWO.",
            ".OWOKMOKCOKYOWO.",
            ".OWOOOOOOOOOOWO.",
            ".OWwwwwwwwwwwWO.",
            ".OWOOOOOOOOOOWO.",
            ".OWOCYOKMOKCOWO.",
            ".OWOCYOKMOKCOWO.",
            ".OWWWWWWWWWWWWO.",
            "..OOOOOOOOOOOO..",
            "..OWO......OWO..",
            "...OO.......OO..",
            "................",
        ],
    },
    {
        "id": "el-soda-vend",
        "label": "像素贩卖机",
        "zone": "floor",
        "grid": 16,
        "palette": {
            "O": "#090D16",
            "R": "#E11D48",
            "r": "#FB7185",
            "W": "#F8FAFC",
            "C": "#38BDF8",
            "B": "#1E293B",
            "Y": "#FDE047",
        },
        "rows": [
            "...OOOOOOOOOO...",
            "..ORRRRRRRRRRO..",
            "..ORWWWWWWWWRO..",
            "..OROBBBBBBORO..",
            "..OROBCCYYBORO..",
            "..OROBRRCCBORO..",
            "..OROBYYYYBORO..",
            "..OROBBBBBBORO..",
            "..OROOOOOOOOORO.",
            "..ORRBBBBBBWRO..",
            "..ORRBBBBBBBRO..",
            "..ORRRBBBBBRRO..",
            "..ORRRBBBBBRRO..",
            "..ORRRRRRRRRRO..",
            "...OOOOOOOOOO...",
            "................",
        ],
    },
]

_GHIBLI_ELEMENTS = [
    {
        "id": "el-terrarium",
        "label": "苔藓生态瓶",
        "zone": "floor",
        "grid": 16,
        "palette": {
            "O": "#2F2418",
            "C": "#A16207",
            "G": "#CBD5E1",
            "g": "#E0F2FE",
            "L": "#4D7C0F",
            "l": "#84CC16",
            "S": "#57534E",
        },
        "rows": [
            "................",
            "......OOOO......",
            ".....OCCCCO.....",
            ".....OOOOOO.....",
            "....OGggggGO....",
            "...OGg....gGO...",
            "...OG..ll..GO...",
            "...OG.lLLl.GO...",
            "...OG.LLLL.GO...",
            "...OGlLLLLlGO...",
            "...OGSSSSSSGO...",
            "...OGSSSSSSGO...",
            "....OGGGGGGO....",
            ".....OOOOOO.....",
            "................",
            "................",
        ],
    },
    {
        "id": "el-easel",
        "label": "森林画架",
        "zone": "floor",
        "grid": 16,
        "palette": {
            "O": "#3B2314",
            "W": "#92400E",
            "C": "#FFFBEB",
            "S": "#38BDF8",
            "G": "#65A30D",
            "Y": "#F59E0B",
        },
        "rows": [
            ".......OO.......",
            "......OWWO......",
            "...OOOOOOOOOO...",
            "..OCSSSSSSSSCO..",
            "..OCSSYYYYSSCO..",
            "..OCSSSSSSSSCO..",
            "..OCSGGGGGGSCO..",
            "..OCGGGGGGGGCO..",
            "...OOOOOOOOOO...",
            "...OWWWWWWWWO...",
            "....OW....WO....",
            "....OW.OO.WO....",
            "...OW..OW..WO...",
            "...OO..OO..OO...",
            "................",
            "................",
        ],
    },
    {
        "id": "el-leaf-garland",
        "label": "常春藤挂饰",
        "zone": "wall",
        "grid": 16,
        "palette": {
            "O": "#14532D",
            "V": "#166534",
            "L": "#22C55E",
            "l": "#86EFAC",
            "B": "#FDE047",
        },
        "rows": [
            "................",
            ".OOOOOOOOOOOOOO.",
            ".OVLlVVVVVVlLVO.",
            ".OlLLlOLLOLLlVO.",
            "..OLLLOOOLLLVO..",
            "...OLlO..OLlO...",
            "...OVO....OVO...",
            "...OBO....OBO...",
            "................",
            "................",
            "................",
            "................",
            "................",
            "................",
            "................",
            "................",
        ],
    },
]

_CAFE_ELEMENTS = [
    {
        "id": "el-espresso-bar",
        "label": "意式咖啡机",
        "zone": "floor",
        "grid": 16,
        "palette": {
            "O": "#1C1917",
            "M": "#D6D3D1",
            "m": "#A8A29E",
            "C": "#78350F",
            "W": "#FAFAF9",
            "R": "#DC2626",
            "B": "#44403C",
        },
        "rows": [
            "................",
            "...OOOOOOOOOO...",
            "..OMMMMMMMMMMO..",
            "..OMMRRmmRRMMO..",
            "..OMMMMMMMMMMO..",
            "..OBBBBBBBBBBO..",
            "..OB.OOOOOO.BO..",
            "..OB.OCCCCO.BO..",
            "..OB..O..O..BO..",
            "..OB.OWWWWO.BO..",
            "..OB.OWCCWO.BO..",
            "..OMMMMMMMMMMO..",
            "..OCOOOOOOOOOC..",
            "..OOOOOOOOOOOO..",
            "................",
            "................",
        ],
    },
    {
        "id": "el-pastry-case",
        "label": "甜品展示柜",
        "zone": "floor",
        "grid": 16,
        "palette": {
            "O": "#291810",
            "W": "#78350F",
            "G": "#E0F2FE",
            "C": "#FEF3C7",
            "P": "#F472B6",
            "Y": "#F59E0B",
        },
        "rows": [
            "................",
            "..OOOOOOOOOOOO..",
            ".OGGGGGGGGGGGGO.",
            ".OGCYYCCPPCCYYO.",
            ".OGYYYYPPPPYYYO.",
            ".OGOOOOOOOOOOGO.",
            ".OGCPPYCCCYYPGO.",
            ".OGPPYYYYYPPPGO.",
            ".OWWWWWWWWWWWWO.",
            ".OWWWWWWWWWWWWO.",
            ".OWWWWWWWWWWWWO.",
            "..OOOOOOOOOOOO..",
            "..OWO......OWO..",
            "...OO.......OO..",
            "................",
            "................",
        ],
    },
    {
        "id": "el-menu-board",
        "label": "手写咖啡牌",
        "zone": "wall",
        "grid": 16,
        "palette": {
            "O": "#451A03",
            "D": "#1E293B",
            "W": "#F8FAFC",
            "Y": "#FDE047",
            "A": "#F97316",
        },
        "rows": [
            "................",
            "................",
            "..OOOOOOOOOOOO..",
            "..ODDDDDDDDDDO..",
            "..ODYYWWWWWWDO..",
            "..ODDDDDDDDDDO..",
            "..ODAAWWWWWWD0..".replace("0", "O"),
            "..ODDDDDDDDDDO..",
            "..ODWWWWWWYYDO..",
            "..ODDDDDDDDDDO..",
            "..OOOOOOOOOOOO..",
            "................",
            "................",
            "................",
            "................",
            "................",
        ],
    },
]

_ORBITAL_ELEMENTS = [
    {
        "id": "el-holo-globe",
        "label": "全息星图仪",
        "zone": "floor",
        "grid": 16,
        "palette": {
            "O": "#0F172A",
            "C": "#22D3EE",
            "c": "#A5F3FC",
            "B": "#0284C7",
            "M": "#334155",
            "m": "#64748B",
        },
        "rows": [
            "......CCCC......",
            "....CCccccCC....",
            "...CCcBBBBcCC...",
            "..CCBBBBcBBBCC..",
            "..CCcBBBBBBcCC..",
            "...CCcBBBBcCC...",
            "....CCccccCC....",
            "......CCCC......",
            ".....OOOOOO.....",
            "....OMmCCmMO....",
            "...OMMMMMMMMO...",
            "...OMmMMMMmMO...",
            "....OOOOOOOO....",
            "................",
            "................",
            "................",
        ],
    },
    {
        "id": "el-cryo-pod",
        "label": "能源反应柱",
        "zone": "floor",
        "grid": 16,
        "palette": {
            "O": "#090D16",
            "M": "#475569",
            "C": "#06B6D4",
            "c": "#67E8F9",
            "W": "#ECFEFF",
        },
        "rows": [
            "....OOOOOOOO....",
            "...OMMMMMMMMO...",
            "...OMCCCCCCMO...",
            "...OMCccccCMO...",
            "...OMCcWWcCMO...",
            "...OMCccccCMO...",
            "...OMCcWWcCMO...",
            "...OMCccccCMO...",
            "...OMCCCCCCMO...",
            "...OMMMMMMMMO...",
            "...OMMMCCMMMO...",
            "...OMMMMMMMMO...",
            "....OOOOOOOO....",
            "................",
            "................",
            "................",
        ],
    },
    {
        "id": "el-star-chart",
        "label": "深空星轨屏",
        "zone": "wall",
        "grid": 16,
        "palette": {
            "O": "#1E293B",
            "D": "#020617",
            "C": "#38BDF8",
            "Y": "#FACC15",
            "W": "#F8FAFC",
        },
        "rows": [
            "................",
            "................",
            "..OOOOOOOOOOOO..",
            "..ODDDDDDDDDDO..",
            "..ODW..CC..YDO..",
            "..OD..C..C..DO..",
            "..OD.C.YY.C.DO..",
            "..OD..C..C..DO..",
            "..ODY..CC..WDO..",
            "..ODDDDDDDDDDO..",
            "..OOOOOOOOOOOO..",
            "................",
            "................",
            "................",
            "................",
            "................",
        ],
    },
]

_TRADING_ELEMENTS = [
    {
        "id": "el-ticker-tower",
        "label": "行情终端柱",
        "zone": "floor",
        "grid": 16,
        "palette": {
            "O": "#090D16",
            "M": "#334155",
            "D": "#0F172A",
            "G": "#10B981",
            "R": "#EF4444",
            "Y": "#F59E0B",
        },
        "rows": [
            "...OOOOOOOOOO...",
            "..OMMMMMMMMMMO..",
            "..OMDDDDDDDDMO..",
            "..OMDGGGYRRRMO..",
            "..OMDDDDDDDDMO..",
            "..OMDYYYYGGGMO..",
            "..OMDDDDDDDDMO..",
            "..OMMMMMMMMMMO..",
            ".....OMMMMO.....",
            ".....OMMMMO.....",
            "....OMMMMMMO....",
            "...OMMMMMMMMO...",
            "....OOOOOOOO....",
            "................",
            "................",
            "................",
        ],
    },
    {
        "id": "el-bull-statue",
        "label": "铜牛摆件",
        "zone": "floor",
        "grid": 16,
        "palette": {
            "O": "#1C1917",
            "Y": "#F59E0B",
            "y": "#FDE047",
            "B": "#B45309",
            "S": "#475569",
        },
        "rows": [
            "................",
            "................",
            ".....OO..OO.....",
            "....OyO..OyO....",
            "....OYYOOYYO....",
            "...OYYYYYYYYO...",
            "..OYYYYBBBBYYO..",
            "..OYYBBBBBBBB0..".replace("0", "O"),
            "..OBB..OB..OBO..",
            "...OO..OO..OO...",
            "..OSSSSSSSSSSO..",
            ".OSSSSSSSSSSSSO.",
            "..OOOOOOOOOOOO..",
            "................",
            "................",
            "................",
        ],
    },
    {
        "id": "el-kline-screen",
        "label": "K线趋势挂屏",
        "zone": "wall",
        "grid": 16,
        "palette": {
            "O": "#1E293B",
            "D": "#090D16",
            "G": "#22C55E",
            "R": "#EF4444",
            "S": "#475569",
        },
        "rows": [
            "................",
            "................",
            "..OOOOOOOOOOOO..",
            "..ODDDDDDDDDDO..",
            "..OD.S....GGDO..",
            "..OD.S.RR.GGDO..",
            "..ODGG.RR.GGDO..",
            "..ODGG.SS.GGDO..",
            "..ODGGDDDDGGDO..",
            "..ODDDDDDDDDDO..",
            "..OOOOOOOOOOOO..",
            "................",
            "................",
            "................",
            "................",
            "................",
        ],
    },
]

_RAW_BUILTIN_SKINS = [
    {
        "format": SKIN_PACK_FORMAT,
        "id": "builtin-warm-oak",
        "name": "暖木工作室",
        "summary": "奶油灰泥墙配合暖橡木地板与红木 CEO 专席，默认推荐日间耐看质感。",
        "category": "light",
        "tags": ["默认推荐", "暖木", "明快"],
        "author": {"name": "Veeco 官方", "handle": "@veeco", "url": ""},
        "version": "1.0.0",
        "license": "CC-BY-4.0",
        "base_theme": "warm-oak",
        "include_layout": False,
        "palette": {
            "wallBg": "#F5EFE4",
            "wallTrim": "#DFD2BD",
            "wallPattern": "solid",
            "floorBg": "#EEDEC7",
            "floorAccent": "#E7D3B5",
            "floorPattern": "oak",
            "outerBg": "#EAE4DA",
            "deskTop": "#D99B58",
            "deskFront": "#8F5B2D",
            "deskTrim": "#5C3819",
            "plinthBg": "rgba(255, 251, 245, 0.94)",
            "plinthBorder": "#D6C7B2",
            "plinthText": "#1E293B",
            "plinthSub": "#64748B",
            "rackFill": "#293548",
            "ceoCarpet": "#7F1D1D",
            "ceoDesk": "#78350F",
            "accentGlow": "#2563EB",
            "neonText": "AI · LIVE",
            "isDark": False,
            "atc": False,
        },
        "custom_elements": [],
        "preset_layout": {
            "theme": "warm-oak",
            "floor": "oak",
            "wall": "cream",
            "lighting": "auto",
        },
    },
    {
        "format": SKIN_PACK_FORMAT,
        "id": "builtin-midnight-lab",
        "name": "深夜极客屋",
        "summary": "深岩护墙板与双色暗岩间隔瓷砖，低对比度护眼暗光环境，适合夜间长跑研发。",
        "category": "dark",
        "tags": ["深色护眼", "极客", "间隔瓷砖"],
        "author": {"name": "Veeco 官方", "handle": "@veeco", "url": ""},
        "version": "1.0.0",
        "license": "CC-BY-4.0",
        "base_theme": "midnight-lab",
        "include_layout": False,
        "palette": {
            "wallBg": "#1E293B",
            "wallTrim": "#334155",
            "wallPattern": "panel",
            "floorBg": "#111827",
            "floorAccent": "#192338",
            "floorPattern": "checker",
            "outerBg": "#0B0F19",
            "deskTop": "#334155",
            "deskFront": "#1E293B",
            "deskTrim": "#0F172A",
            "plinthBg": "rgba(15, 23, 42, 0.92)",
            "plinthBorder": "#334155",
            "plinthText": "#F8FAFC",
            "plinthSub": "#94A3B8",
            "rackFill": "#0F172A",
            "ceoCarpet": "#172554",
            "ceoDesk": "#334155",
            "accentGlow": "#38BDF8",
            "neonText": "AI · LAB",
            "isDark": True,
            "atc": False,
        },
        "custom_elements": [],
        "preset_layout": {
            "theme": "midnight-lab",
            "floor": "checker",
            "wall": "slate",
            "lighting": "night",
        },
    },
    {
        "format": SKIN_PACK_FORMAT,
        "id": "builtin-sunlit-loft",
        "name": "阳光绿植阁楼",
        "summary": "浅砖 LOFT 墙面搭配北欧水磨石地砖，通透明亮工作室风格。",
        "category": "light",
        "tags": ["通透", "水磨石", "绿植"],
        "author": {"name": "Veeco 官方", "handle": "@veeco", "url": ""},
        "version": "1.0.0",
        "license": "CC-BY-4.0",
        "base_theme": "sunlit-loft",
        "include_layout": False,
        "palette": {
            "wallBg": "#F6EDE4",
            "wallTrim": "#D6B8A6",
            "wallPattern": "brick",
            "floorBg": "#F3F1EC",
            "floorAccent": "#E5E2DC",
            "floorPattern": "terrazzo",
            "outerBg": "#ECE7DF",
            "deskTop": "#E7C9A9",
            "deskFront": "#A47148",
            "deskTrim": "#6F4E37",
            "plinthBg": "rgba(255, 255, 255, 0.95)",
            "plinthBorder": "#CBD5E1",
            "plinthText": "#0F172A",
            "plinthSub": "#475569",
            "rackFill": "#334155",
            "ceoCarpet": "#0F766E",
            "ceoDesk": "#8B5A2B",
            "accentGlow": "#10B981",
            "neonText": "LOFT · AI",
            "isDark": False,
            "atc": False,
        },
        "custom_elements": [],
        "preset_layout": {
            "theme": "sunlit-loft",
            "floor": "terrazzo",
            "wall": "brick",
            "lighting": "day",
        },
    },
    {
        "format": SKIN_PACK_FORMAT,
        "id": "builtin-atc-deck",
        "name": "航空调度塔台",
        "summary": "深蓝舱壁、雷达扫描扇区与双色停机坪瓷砖甲板，硬核指挥官驾驶舱体验。",
        "category": "specialty",
        "tags": ["雷达扫描", "航空塔台", "指挥"],
        "author": {"name": "Veeco 官方", "handle": "@veeco", "url": ""},
        "version": "1.0.0",
        "license": "CC-BY-4.0",
        "base_theme": "atc-deck",
        "include_layout": False,
        "palette": {
            "wallBg": "#0F1B30",
            "wallTrim": "#1E3A5F",
            "wallPattern": "panel",
            "floorBg": "#0B1120",
            "floorAccent": "#13203A",
            "floorPattern": "checker",
            "outerBg": "#070D1A",
            "deskTop": "#16243D",
            "deskFront": "#0F1A2E",
            "deskTrim": "#1E3A5F",
            "plinthBg": "rgba(10, 18, 34, 0.94)",
            "plinthBorder": "#1E3A5F",
            "plinthText": "#E2E8F0",
            "plinthSub": "#93C5FD",
            "rackFill": "#091120",
            "ceoCarpet": "#1E3A5F",
            "ceoDesk": "#16243D",
            "accentGlow": "#38BDF8",
            "neonText": "ATC · OPS",
            "isDark": True,
            "atc": True,
        },
        "custom_elements": [],
        "preset_layout": {
            "theme": "atc-deck",
            "floor": "checker",
            "wall": "navy",
            "lighting": "night",
        },
    },
    {
        "format": SKIN_PACK_FORMAT,
        "id": "builtin-kyoto-matcha",
        "name": "京都抹茶茶室",
        "summary": "和纸壁面与榻榻米青绿地垫，内置手绘 16×16 抹茶茶具桌、和风灯笼与松盆景。",
        "category": "light",
        "tags": ["和风", "护眼", "含自定义元素"],
        "author": {"name": "Veeco 社区工坊", "handle": "@matcha_studio", "url": ""},
        "version": "1.0.0",
        "license": "CC-BY-4.0",
        "base_theme": "warm-oak",
        "include_layout": True,
        "palette": {
            "wallBg": "#F2EFE4",
            "wallTrim": "#8E846C",
            "wallPattern": "wainscot",
            "floorBg": "#D8E0C8",
            "floorAccent": "#CBD5B7",
            "floorPattern": "checker",
            "outerBg": "#E6E4D8",
            "deskTop": "#9E734B",
            "deskFront": "#6B4729",
            "deskTrim": "#3F2A17",
            "plinthBg": "rgba(249, 248, 241, 0.95)",
            "plinthBorder": "#B8C4A3",
            "plinthText": "#1F2937",
            "plinthSub": "#4B5563",
            "rackFill": "#28362B",
            "ceoCarpet": "#2D5A3D",
            "ceoDesk": "#6B4729",
            "accentGlow": "#65A30D",
            "neonText": "ZEN · AI",
            "isDark": False,
            "atc": False,
        },
        "custom_elements": _KYOTO_ELEMENTS,
        "preset_layout": {
            "theme": "warm-oak",
            "floor": "checker",
            "wall": "cream",
            "lighting": "day",
            "pet": {"enabled": True, "kind": "calico-cat", "name": "茶茶"},
            "decor": [
                {"id": "dk-lantern-1", "kind": "custom:el-paper-lantern", "gx": 16, "gy": 1},
                {"id": "dk-matcha-1", "kind": "custom:el-matcha-set", "gx": 11, "gy": 5},
                {"id": "dk-bonsai-1", "kind": "custom:el-bonsai", "gx": 17, "gy": 2},
                {"id": "dk-bonsai-2", "kind": "custom:el-bonsai", "gx": 22, "gy": 6},
                {"id": "dk-bed-1", "kind": "cat-bed", "gx": 6, "gy": 11},
            ],
        },
    },
    {
        "format": SKIN_PACK_FORMAT,
        "id": "builtin-retro-arcade",
        "name": "复古像素街机厅",
        "summary": "暗紫霓虹护墙搭配复古电玩棋盘地砖，内置 16×16 赛博机台、黑胶架与贩卖机。",
        "category": "dark",
        "tags": ["赛博", "像素街机", "含自定义元素"],
        "author": {"name": "Veeco 社区工坊", "handle": "@pixel_arcade", "url": ""},
        "version": "1.0.0",
        "license": "CC-BY-4.0",
        "base_theme": "midnight-lab",
        "include_layout": True,
        "palette": {
            "wallBg": "#1E1633",
            "wallTrim": "#43326B",
            "wallPattern": "brick",
            "floorBg": "#241B3B",
            "floorAccent": "#1B1330",
            "floorPattern": "checker",
            "outerBg": "#120C22",
            "deskTop": "#43326B",
            "deskFront": "#2A1E47",
            "deskTrim": "#160F29",
            "plinthBg": "rgba(24, 17, 46, 0.94)",
            "plinthBorder": "#6D28D9",
            "plinthText": "#F5F3FF",
            "plinthSub": "#C4B5FD",
            "rackFill": "#130D24",
            "ceoCarpet": "#581C87",
            "ceoDesk": "#3B0764",
            "accentGlow": "#F472B6",
            "neonText": "ARCADE",
            "isDark": True,
            "atc": False,
        },
        "custom_elements": _RETRO_ELEMENTS,
        "preset_layout": {
            "theme": "midnight-lab",
            "floor": "checker",
            "wall": "slate",
            "lighting": "night",
            "pet": {"enabled": True, "kind": "robot-dog", "name": "比特"},
            "decor": [
                {"id": "dr-neon-1", "kind": "neon-sign", "gx": 11, "gy": 1},
                {"id": "dr-cab-1", "kind": "custom:el-neon-cab", "gx": 11, "gy": 5},
                {"id": "dr-vinyl-1", "kind": "custom:el-vinyl-rack", "gx": 17, "gy": 2},
                {"id": "dr-vend-1", "kind": "custom:el-soda-vend", "gx": 22, "gy": 6},
                {"id": "dr-bed-1", "kind": "cat-bed", "gx": 6, "gy": 11},
            ],
        },
    },
    {
        "format": SKIN_PACK_FORMAT,
        "id": "builtin-ghibli-cabin",
        "name": "森系木屋画室",
        "summary": "浅橡木护墙配合自然森林地板，内置 16×16 苔藓生态瓶、森林画架与常春藤挂饰。",
        "category": "light",
        "tags": ["森系", "清新", "含自定义元素"],
        "author": {"name": "Veeco 社区工坊", "handle": "@mori_studio", "url": ""},
        "version": "1.0.0",
        "license": "CC-BY-4.0",
        "base_theme": "warm-oak",
        "include_layout": True,
        "palette": {
            "wallBg": "#EFE5D1",
            "wallTrim": "#B59C7A",
            "wallPattern": "wainscot",
            "floorBg": "#DFC8A2",
            "floorAccent": "#D3B88C",
            "floorPattern": "oak",
            "outerBg": "#E4DDD0",
            "deskTop": "#B6824C",
            "deskFront": "#7C5229",
            "deskTrim": "#4A2E14",
            "plinthBg": "rgba(253, 250, 243, 0.94)",
            "plinthBorder": "#C9B79C",
            "plinthText": "#1F2937",
            "plinthSub": "#57534E",
            "rackFill": "#2B3A2E",
            "ceoCarpet": "#3F6212",
            "ceoDesk": "#7C5229",
            "accentGlow": "#65A30D",
            "neonText": "MORI · AI",
            "isDark": False,
            "atc": False,
        },
        "custom_elements": _GHIBLI_ELEMENTS,
        "preset_layout": {
            "theme": "warm-oak",
            "floor": "oak",
            "wall": "cream",
            "lighting": "day",
            "pet": {"enabled": True, "kind": "orange-cat", "name": "橘子"},
            "decor": [
                {"id": "dg-garland-1", "kind": "custom:el-leaf-garland", "gx": 16, "gy": 1},
                {"id": "dg-terra-1", "kind": "custom:el-terrarium", "gx": 11, "gy": 5},
                {"id": "dg-easel-1", "kind": "custom:el-easel", "gx": 17, "gy": 2},
                {"id": "dg-bed-1", "kind": "cat-bed", "gx": 6, "gy": 11},
            ],
        },
    },
    {
        "format": SKIN_PACK_FORMAT,
        "id": "builtin-roastery-cafe",
        "name": "手冲咖啡馆",
        "summary": "烘焙暖砖墙面搭焦糖棋盘格地板，内置 16×16 意式咖啡机、甜品展示柜与手写菜单。",
        "category": "light",
        "tags": ["咖啡馆", "温暖", "含自定义元素"],
        "author": {"name": "Veeco 社区工坊", "handle": "@roastery_lab", "url": ""},
        "version": "1.0.0",
        "license": "CC-BY-4.0",
        "base_theme": "sunlit-loft",
        "include_layout": True,
        "palette": {
            "wallBg": "#F3E8DC",
            "wallTrim": "#C6A68D",
            "wallPattern": "brick",
            "floorBg": "#E6D5C3",
            "floorAccent": "#D6C0A9",
            "floorPattern": "checker",
            "outerBg": "#E5DCD2",
            "deskTop": "#9C6644",
            "deskFront": "#6F4529",
            "deskTrim": "#3E2414",
            "plinthBg": "rgba(255, 250, 245, 0.95)",
            "plinthBorder": "#D1B59C",
            "plinthText": "#291810",
            "plinthSub": "#785846",
            "rackFill": "#2E2119",
            "ceoCarpet": "#7C2D12",
            "ceoDesk": "#6F4529",
            "accentGlow": "#D97706",
            "neonText": "CAFE · AI",
            "isDark": False,
            "atc": False,
        },
        "custom_elements": _CAFE_ELEMENTS,
        "preset_layout": {
            "theme": "sunlit-loft",
            "floor": "checker",
            "wall": "brick",
            "lighting": "day",
            "pet": {"enabled": True, "kind": "calico-cat", "name": "拿铁"},
            "decor": [
                {"id": "dc-menu-1", "kind": "custom:el-menu-board", "gx": 16, "gy": 1},
                {"id": "dc-bar-1", "kind": "custom:el-espresso-bar", "gx": 11, "gy": 5},
                {"id": "dc-case-1", "kind": "custom:el-pastry-case", "gx": 17, "gy": 2},
                {"id": "dc-bed-1", "kind": "cat-bed", "gx": 6, "gy": 11},
            ],
        },
    },
    {
        "format": SKIN_PACK_FORMAT,
        "id": "builtin-orbital-station",
        "name": "近地轨道空间站",
        "summary": "深空钛蓝舱壁搭双色金属间隔瓷砖甲板，内置 16×16 全息星图仪、能源反应柱与深空星轨屏。",
        "category": "dark",
        "tags": ["科幻", "深空舱", "含自定义元素"],
        "author": {"name": "Veeco 社区工坊", "handle": "@orbital_ops", "url": ""},
        "version": "1.0.0",
        "license": "CC-BY-4.0",
        "base_theme": "midnight-lab",
        "include_layout": True,
        "palette": {
            "wallBg": "#162033",
            "wallTrim": "#2C3E5E",
            "wallPattern": "panel",
            "floorBg": "#0D1526",
            "floorAccent": "#162440",
            "floorPattern": "checker",
            "outerBg": "#070C17",
            "deskTop": "#2A3F5F",
            "deskFront": "#1B2A44",
            "deskTrim": "#0D1626",
            "plinthBg": "rgba(13, 21, 38, 0.94)",
            "plinthBorder": "#2C4A70",
            "plinthText": "#F0F9FF",
            "plinthSub": "#7DD3FC",
            "rackFill": "#09101E",
            "ceoCarpet": "#164E63",
            "ceoDesk": "#1E3A5F",
            "accentGlow": "#22D3EE",
            "neonText": "ORBIT · 01",
            "isDark": True,
            "atc": False,
        },
        "custom_elements": _ORBITAL_ELEMENTS,
        "preset_layout": {
            "theme": "midnight-lab",
            "floor": "checker",
            "wall": "navy",
            "lighting": "night",
            "pet": {"enabled": True, "kind": "robot-dog", "name": "星尘"},
            "decor": [
                {"id": "do-neon-1", "kind": "neon-sign", "gx": 11, "gy": 1},
                {"id": "do-chart-1", "kind": "custom:el-star-chart", "gx": 16, "gy": 1},
                {"id": "do-holo-1", "kind": "custom:el-holo-globe", "gx": 11, "gy": 5},
                {"id": "do-cryo-1", "kind": "custom:el-cryo-pod", "gx": 17, "gy": 2},
                {"id": "do-bed-1", "kind": "cat-bed", "gx": 6, "gy": 11},
            ],
        },
    },
    {
        "format": SKIN_PACK_FORMAT,
        "id": "builtin-trading-floor",
        "name": "量化交易大厅",
        "summary": "暗夜石墨盘房配间隔瓷砖与翡翠绿行情荧光，内置 16×16 行情终端柱、铜牛摆件与 K 线挂屏。",
        "category": "dark",
        "tags": ["金融量化", "暗色专业", "含自定义元素"],
        "author": {"name": "Veeco 社区工坊", "handle": "@alpha_desk", "url": ""},
        "version": "1.0.0",
        "license": "CC-BY-4.0",
        "base_theme": "midnight-lab",
        "include_layout": True,
        "palette": {
            "wallBg": "#14181F",
            "wallTrim": "#2A3241",
            "wallPattern": "panel",
            "floorBg": "#0E1218",
            "floorAccent": "#171E2A",
            "floorPattern": "checker",
            "outerBg": "#080A0F",
            "deskTop": "#27303F",
            "deskFront": "#19202B",
            "deskTrim": "#0C1017",
            "plinthBg": "rgba(15, 19, 27, 0.94)",
            "plinthBorder": "#2A3547",
            "plinthText": "#F8FAFC",
            "plinthSub": "#94A3B8",
            "rackFill": "#0A0E14",
            "ceoCarpet": "#064E3B",
            "ceoDesk": "#1E293B",
            "accentGlow": "#10B981",
            "neonText": "ALPHA · 24H",
            "isDark": True,
            "atc": False,
        },
        "custom_elements": _TRADING_ELEMENTS,
        "preset_layout": {
            "theme": "midnight-lab",
            "floor": "checker",
            "wall": "slate",
            "lighting": "night",
            "pet": {"enabled": True, "kind": "shiba", "name": "牛牛"},
            "decor": [
                {"id": "dt-neon-1", "kind": "neon-sign", "gx": 11, "gy": 1},
                {"id": "dt-kline-1", "kind": "custom:el-kline-screen", "gx": 16, "gy": 1},
                {"id": "dt-ticker-1", "kind": "custom:el-ticker-tower", "gx": 11, "gy": 5},
                {"id": "dt-bull-1", "kind": "custom:el-bull-statue", "gx": 17, "gy": 2},
                {"id": "dt-bed-1", "kind": "cat-bed", "gx": 6, "gy": 11},
            ],
        },
    },
]

_BUILTIN_CACHE = None


def builtin_skins():
    global _BUILTIN_CACHE
    if _BUILTIN_CACHE is None:
        _BUILTIN_CACHE = [
            validate_skin_pack(s, allow_builtin=True)
            for s in (_RAW_BUILTIN_SKINS + EXTRA_BUILTIN_SKINS)
        ]
    return copy.deepcopy(_BUILTIN_CACHE)


def _load_custom_skins(db):
    row = db.execute("SELECT value FROM meta WHERE key=?", (_CUSTOM_SKINS_META_KEY,)).fetchone()
    if not row:
        return []
    try:
        parsed = json.loads(row["value"])
    except (ValueError, TypeError):
        return []
    if not isinstance(parsed, list):
        return []
    out = []
    for item in parsed[:MAX_CUSTOM_SKINS]:
        try:
            out.append(validate_skin_pack(item, allow_builtin=False))
        except Problem:
            continue
    return out


def _save_custom_skins(db, skins):
    db.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
        (_CUSTOM_SKINS_META_KEY, json.dumps(skins[:MAX_CUSTOM_SKINS], ensure_ascii=False, separators=(",", ":"))),
    )


def _load_stats(db):
    row = db.execute("SELECT value FROM meta WHERE key=?", (_SKIN_STATS_META_KEY,)).fetchone()
    if not row:
        return {}
    try:
        parsed = json.loads(row["value"])
        return parsed if isinstance(parsed, dict) else {}
    except (ValueError, TypeError):
        return {}


def _bump_apply_stat(db, skin_id):
    stats = _load_stats(db)
    cur = stats.get(skin_id) if isinstance(stats.get(skin_id), dict) else {}
    cur["applies"] = int(cur.get("applies") or 0) + 1
    cur["last_applied"] = now()
    stats[skin_id] = cur
    db.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
        (_SKIN_STATS_META_KEY, json.dumps(stats, ensure_ascii=False, separators=(",", ":"))),
    )


def list_skins(db):
    """Return built-in featured skins + custom/community skins enriched with apply stats."""
    stats = _load_stats(db)
    customs = _load_custom_skins(db)
    customs.sort(key=lambda s: s.get("updated", 0), reverse=True)
    combined = builtin_skins() + customs
    for skin in combined:
        st = stats.get(skin["id"], {})
        skin["applies"] = int(st.get("applies") or 0)
    return combined


def publish_skin(db, data):
    """Create or update a local skin pack from Studio and persist in SQLite meta."""
    if not isinstance(data, dict):
        raise Problem("发布参数无效")
    payload = copy.deepcopy(data.get("skin") if isinstance(data.get("skin"), dict) else data)
    payload.setdefault("format", SKIN_PACK_FORMAT)
    payload["source"] = "local"
    pack = validate_skin_pack(payload, allow_builtin=False)

    customs = _load_custom_skins(db)
    idx = next((i for i, item in enumerate(customs) if item["id"] == pack["id"]), -1)
    if idx >= 0:
        pack["created"] = customs[idx].get("created", pack["created"])
        pack["updated"] = now()
        customs[idx] = pack
    else:
        if len(customs) >= MAX_CUSTOM_SKINS:
            raise Problem(f"自定义皮肤已达上限（{MAX_CUSTOM_SKINS} 个），请先删除旧皮肤")
        pack["updated"] = now()
        customs.insert(0, pack)

    _save_custom_skins(db, customs)
    return {"skin": pack, "office_skins": list_skins(db)}


def import_skin(db, data):
    """Validate and install an exported community skin pack JSON cleanly."""
    if not isinstance(data, dict):
        raise Problem("导入参数无效")
    raw_pack = data.get("pack") if isinstance(data.get("pack"), dict) else data
    payload = copy.deepcopy(raw_pack)
    payload["source"] = "imported"
    pack = validate_skin_pack(payload, allow_builtin=False)

    customs = _load_custom_skins(db)
    idx = next((i for i, item in enumerate(customs) if item["id"] == pack["id"]), -1)
    if idx >= 0:
        pack["id"] = sanitize_skin_id(f"{pack['id'][:36]}-{uid()[:4]}")
    if len(customs) >= MAX_CUSTOM_SKINS:
        raise Problem(f"皮肤库已达上限（{MAX_CUSTOM_SKINS} 个），请先清理部分皮肤")
    pack["created"] = now()
    pack["updated"] = now()
    customs.insert(0, pack)
    _save_custom_skins(db, customs)
    return {"skin": pack, "office_skins": list_skins(db)}


def delete_skin(db, data):
    """Delete a non-builtin skin from SQLite meta."""
    if not isinstance(data, dict):
        raise Problem("参数无效")
    sid = str(data.get("id") or "").strip()
    if not sid:
        raise Problem("缺少皮肤标识")
    if sid.startswith("builtin-") or any(b["id"] == sid for b in builtin_skins()):
        raise Problem("官方内置皮肤不可删除")
    customs = _load_custom_skins(db)
    kept = [s for s in customs if s["id"] != sid]
    if len(kept) == len(customs):
        raise Problem("皮肤不存在", 404)
    _save_custom_skins(db, kept)
    return {"deleted": sid, "office_skins": list_skins(db)}


def _decor_collides(item, stations, solid_cells, rug_cells, zone):
    gx, gy = item["gx"], item["gy"]
    if zone == "wall":
        return gy != 1 or (gx, gy) in solid_cells
    if not (2 <= gy <= 11 and 0 <= gx <= 23):
        return True
    if zone == "rug":
        return (gx, gy) in rug_cells
    if (gx, gy) in solid_cells:
        return True
    if gx <= 4 and gy >= 2:
        return True
    return any(s["gx"] <= gx < s["gx"] + 4 and s["gy"] <= gy < s["gy"] + 3 for s in stations)


def _find_free_decor_cell(zone, stations, solid_cells, rug_cells):
    if zone == "wall":
        for gx in (16, 10, 12, 11, 13, 15, 7, 17, 19, 5):
            if (gx, 1) not in solid_cells:
                return gx, 1
        return None
    for gy in (2, 11, 5, 6, 10, 3, 4, 7, 8, 9):
        for gx in range(5, 24):
            cand = {"gx": gx, "gy": gy}
            if not _decor_collides(cand, stations, solid_cells, rug_cells, zone):
                return gx, gy
    return None


def apply_skin(db, data):
    """Apply a community/builtin skin pack onto scope's office layout safely with optimistic locking."""
    from . import office

    if not isinstance(data, dict):
        raise Problem("应用参数无效")
    scope = office.normalize_scope(db, data.get("scope", "all"))
    existing = office.load_layout(db, scope)
    prev = data.get("previous_version", -1)
    if isinstance(prev, bool) or not isinstance(prev, int) or prev != existing["version"]:
        raise Problem("办公室布局已在其他设备更新，请刷新", 409)

    skin_id = str(data.get("skin_id") or "").strip()
    target = next((s for s in list_skins(db) if s["id"] == skin_id), None)
    if not target:
        raise Problem("皮肤不存在", 404)

    mode = str(data.get("mode") or "visual").strip()
    if mode not in ("visual", "full"):
        raise Problem("应用模式须为 visual 或 full")

    preset = copy.deepcopy(target.get("preset_layout") or office.DEFAULT_LAYOUT)
    if mode == "full":
        next_layout = preset
    else:
        next_layout = copy.deepcopy(existing)
        next_layout["theme"] = preset.get("theme", existing["theme"])
        next_layout["floor"] = preset.get("floor", existing["floor"])
        next_layout["wall"] = preset.get("wall", existing["wall"])
        next_layout["lighting"] = preset.get("lighting", existing["lighting"])

        skin_els = copy.deepcopy(target.get("custom_elements") or [])
        el_map = {el["id"]: el for el in skin_els}
        next_layout["custom_elements"] = skin_els[:MAX_CUSTOM_ELEMENTS]

        # Preserve existing built-in decor & still-valid custom decor, then showcase new skin's custom props
        stations = next_layout.get("stations") or []
        kept_decor = []
        solid_cells = set()
        rug_cells = set()
        for d in next_layout.get("decor") or []:
            kind = str(d.get("kind") or "")
            if kind.startswith("custom:"):
                eid = kind.removeprefix("custom:")
                if eid not in el_map:
                    continue
                z = el_map[eid]["zone"]
            else:
                if kind not in office.DECOR_CATALOG:
                    continue
                z = office.DECOR_CATALOG[kind]["zone"]
            kept_decor.append(d)
            if z == "rug":
                rug_cells.add((d["gx"], d["gy"]))
            else:
                solid_cells.add((d["gx"], d["gy"]))

        for pd in preset.get("decor") or []:
            if len(kept_decor) >= 24:
                break
            pkind = str(pd.get("kind") or "")
            if not pkind.startswith("custom:"):
                continue
            eid = pkind.removeprefix("custom:")
            if eid not in el_map:
                continue
            z = el_map[eid]["zone"]
            gx, gy = pd["gx"], pd["gy"]
            if _decor_collides({"gx": gx, "gy": gy}, stations, solid_cells, rug_cells, z):
                spot = _find_free_decor_cell(z, stations, solid_cells, rug_cells)
                if not spot:
                    continue
                gx, gy = spot
            new_d = {"id": f"ds-{len(kept_decor) + 1}-{eid[:12]}", "kind": pkind, "gx": gx, "gy": gy}
            kept_decor.append(new_d)
            if z == "rug":
                rug_cells.add((gx, gy))
            else:
                solid_cells.add((gx, gy))
        next_layout["decor"] = kept_decor

    next_layout["skin_id"] = target["id"]
    next_layout["skin_palette"] = copy.deepcopy(target.get("palette"))
    next_layout["custom_elements"] = copy.deepcopy(target.get("custom_elements") or [])

    saved = office.save_layout(
        db,
        {"scope": scope, "previous_version": existing["version"], "layout": next_layout},
    )
    _bump_apply_stat(db, target["id"])
    return {
        "scope": scope,
        "layout": saved["layout"],
        "office_layouts": saved["office_layouts"],
        "office_skins": list_skins(db),
    }
