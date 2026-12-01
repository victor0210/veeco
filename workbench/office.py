"""Workspace spatial office themes, shared hot-desk stations, team profiles, and optimistic layout persistence."""
import copy
import json
import re

from .office_skins import (
    sanitize_custom_elements_loose,
    sanitize_skin_palette_loose,
    validate_custom_elements,
    validate_skin_palette,
)
from .store import Problem, rows

OFFICE_SCHEMA = 2

THEMES = ("warm-oak", "midnight-lab", "sunlit-loft", "atc-deck")
FLOORS = ("oak", "checker", "terrazzo", "tech-grid")
WALLS = ("cream", "slate", "brick", "navy")
LIGHTINGS = ("auto", "day", "sunset", "night")
PET_KINDS = ("orange-cat", "calico-cat", "shiba", "robot-dog", "none")
ACCESSORIES = ("headset", "visor", "antenna", "glasses", "cap", "crown", "none")
IDLE_ACTIONS = ("auto", "coffee", "dumbbell", "treadmill", "stretch", "chat", "read", "relax", "petwatch", "brainstorm", "tinker", "nap")
ENGINE_PROFILES = ("codex", "claude", "deepseek", "antigravity", "grokbot", "local")
ZONE_SLOTS = ("west", "east", "south")
ZONE_KINDS = ("garden", "cafe", "gym", "lounge", "meeting", "lab", "archive")
ZONE_DEFAULT_LABELS = {"west": "街角咖啡厅", "east": "活力健身房", "south": "南侧花园草坪"}
ZONE_DEFAULT_KINDS = {"west": "cafe", "east": "gym", "south": "garden"}
DEFAULT_ZONES = [
    {"id": "west", "label": "街角咖啡厅", "kind": "cafe"},
    {"id": "east", "label": "活力健身房", "kind": "gym"},
    {"id": "south", "label": "南侧花园草坪", "kind": "garden"},
]
SHIRT_COLORS = (
    "#2563EB",
    "#0891B2",
    "#D97706",
    "#7C3AED",
    "#059669",
    "#E11D48",
    "#EA580C",
    "#475569",
)

DECOR_CATALOG = {
    "plant-monstera": {"zone": "floor", "label": "龟背竹绿植"},
    "plant-cactus": {"zone": "floor", "label": "仙人掌盆栽"},
    "floor-lamp": {"zone": "floor", "label": "暖光落地灯"},
    "bookshelf-mini": {"zone": "floor", "label": "矮柜书架"},
    "coffee-table": {"zone": "floor", "label": "原木矮桌"},
    "beanbag": {"zone": "floor", "label": "懒人沙发"},
    "arcade": {"zone": "floor", "label": "复古街机"},
    "whiteboard-mini": {"zone": "floor", "label": "灵感白板"},
    "cat-bed": {"zone": "floor", "label": "软垫宠物窝"},
    "neon-sign": {"zone": "wall", "label": "墙面霓虹灯"},
    "water-cooler": {"zone": "floor", "label": "直饮水机"},
    "trophy-stand": {"zone": "floor", "label": "成果奖杯架"},
    "rug-warm": {"zone": "rug", "label": "暖米编织毯"},
    "rug-blue": {"zone": "rug", "label": "海蓝地垫"},
}

_HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")

DEFAULT_STATIONS = [
    {"id": "ws-1", "label": "工位 A1", "gx": 6, "gy": 2},
    {"id": "ws-2", "label": "工位 A2", "gx": 12, "gy": 2},
    {"id": "ws-3", "label": "工位 A3", "gx": 18, "gy": 2},
    {"id": "ws-4", "label": "工位 B1", "gx": 6, "gy": 8},
    {"id": "ws-5", "label": "工位 B2", "gx": 12, "gy": 8},
    {"id": "ws-6", "label": "工位 B3", "gx": 18, "gy": 8},
]

DEFAULT_PROFILES = {
    "codex": {"alias": "Codex", "shirt": "#2563EB", "accessory": "headset", "style_idx": 0, "action": "auto"},
    "claude": {"alias": "Claude Code", "shirt": "#D97757", "accessory": "glasses", "style_idx": 0, "action": "auto"},
    "deepseek": {"alias": "DeepSeek", "shirt": "#0891B2", "accessory": "glasses", "style_idx": 0, "action": "auto"},
    "antigravity": {"alias": "Antigravity", "shirt": "#D97706", "accessory": "visor", "style_idx": 0, "action": "auto"},
    "grokbot": {"alias": "Grok Bot", "shirt": "#7C3AED", "accessory": "antenna", "style_idx": 0, "action": "auto"},
    "local": {"alias": "Local 本机", "shirt": "#059669", "accessory": "cap", "style_idx": 0, "action": "auto"},
}

DEFAULT_CEO = {"alias": "CEO", "shirt": "#1E293B", "accessory": "crown", "style_idx": 0, "action": "auto"}

DEFAULT_LAYOUT = {
    "schema": OFFICE_SCHEMA,
    "version": 0,
    "theme": "warm-oak",
    "floor": "oak",
    "wall": "cream",
    "lighting": "auto",
    "skin_id": "",
    "skin_palette": None,
    "custom_elements": [],
    "zones": copy.deepcopy(DEFAULT_ZONES),
    "board_open": False,
    "pet": {
        "enabled": True,
        "kind": "orange-cat",
        "name": "团子",
    },
    "ceo": copy.deepcopy(DEFAULT_CEO),
    "stations": copy.deepcopy(DEFAULT_STATIONS),
    "profiles": copy.deepcopy(DEFAULT_PROFILES),
    "decor": [
        {"id": "d-plant-1", "kind": "plant-monstera", "gx": 22, "gy": 2},
        {"id": "d-book-1", "kind": "bookshelf-mini", "gx": 10, "gy": 2},
        {"id": "d-lamp-1", "kind": "floor-lamp", "gx": 16, "gy": 2},
        {"id": "d-bed-1", "kind": "cat-bed", "gx": 6, "gy": 11},
        {"id": "d-neon-1", "kind": "neon-sign", "gx": 11, "gy": 1},
    ],
}


def _meta_key(scope):
    return "office_layout:" + scope


def normalize_scope(db, scope):
    clean = str(scope or "").strip()
    if not clean or clean == "all":
        return "all"
    hit = db.execute("SELECT id FROM lines WHERE id=?", (clean,)).fetchone()
    if not hit:
        raise Problem("组织线不存在", 404)
    return clean


def _stations_overlap(a, b):
    return abs(a["gx"] - b["gx"]) < 4 and abs(a["gy"] - b["gy"]) < 3


def _merge_profile(dst, item):
    """Apply valid user-customized character profile fields onto dst."""
    if not isinstance(item, dict):
        return
    if isinstance(item.get("alias"), str) and item["alias"].strip():
        dst["alias"] = item["alias"].strip()[:24]
    if isinstance(item.get("shirt"), str) and _HEX_COLOR_RE.match(item["shirt"]):
        dst["shirt"] = item["shirt"]
    if item.get("accessory") in ACCESSORIES:
        dst["accessory"] = item["accessory"]
    if item.get("action") in IDLE_ACTIONS:
        dst["action"] = item["action"]
    st_idx = item.get("style_idx")
    if isinstance(st_idx, int) and not isinstance(st_idx, bool) and 0 <= st_idx <= 2:
        dst["style_idx"] = st_idx


def _validate_zones(raw_zones, strict=True):
    if raw_zones is None:
        return []
    if not isinstance(raw_zones, list):
        if strict:
            raise Problem("扩展分区列表无效")
        return []
    if len(raw_zones) > len(ZONE_SLOTS):
        if strict:
            raise Problem("最多扩展 3 个周边分区")
        raw_zones = raw_zones[:len(ZONE_SLOTS)]
    out = []
    seen = set()
    for item in raw_zones:
        if not isinstance(item, dict):
            if strict:
                raise Problem("扩展分区配置无效")
            continue
        zid = str(item.get("id") or "").strip()
        if zid not in ZONE_SLOTS:
            if strict:
                raise Problem("扩展分区槽位须为 west / east / south")
            continue
        if zid in seen:
            if strict:
                raise Problem(f"扩展分区 {zid} 重复")
            continue
        seen.add(zid)
        kind = str(item.get("kind") or ZONE_DEFAULT_KINDS[zid]).strip()
        if kind not in ZONE_KINDS:
            if strict:
                raise Problem("扩展分区类型须为 garden / cafe / gym / lounge / meeting / lab / archive")
            continue
        raw_lbl = item.get("label")
        lbl = re.sub(r"[\x00-\x1f\x7f<>`]", "", str(ZONE_DEFAULT_LABELS[zid] if raw_lbl is None else raw_lbl)).strip()
        if not lbl or len(lbl) > 16:
            if strict:
                raise Problem("分区名称须为 1–16 字")
            lbl = ZONE_DEFAULT_LABELS[zid]
        out.append({"id": zid, "label": lbl, "kind": kind})
    return out


def _merge_default(raw):
    base = copy.deepcopy(DEFAULT_LAYOUT)
    if not isinstance(raw, dict):
        return base
    for k, allowed in (
        ("theme", THEMES),
        ("floor", FLOORS),
        ("wall", WALLS),
        ("lighting", LIGHTINGS),
    ):
        if raw.get(k) in allowed:
            base[k] = raw[k]
    if isinstance(raw.get("board_open"), bool):
        base["board_open"] = raw["board_open"]
    if isinstance(raw.get("version"), int) and not isinstance(raw.get("version"), bool) and raw["version"] >= 0:
        base["version"] = raw["version"]
    pet = raw.get("pet")
    if isinstance(pet, dict):
        if isinstance(pet.get("enabled"), bool):
            base["pet"]["enabled"] = pet["enabled"]
        if pet.get("kind") in PET_KINDS:
            base["pet"]["kind"] = pet["kind"]
        if isinstance(pet.get("name"), str) and pet["name"].strip():
            base["pet"]["name"] = pet["name"].strip()[:16]

    _merge_profile(base["ceo"], raw.get("ceo"))

    # Support migrating v1 legacy "desks" appearances cleanly into v2 "profiles"
    src_profiles = raw.get("profiles") if isinstance(raw.get("profiles"), dict) else raw.get("desks")
    if isinstance(src_profiles, dict):
        for agent in ENGINE_PROFILES:
            _merge_profile(base["profiles"][agent], src_profiles.get(agent))

    raw_stations = raw.get("stations")
    if isinstance(raw_stations, list) and 2 <= len(raw_stations) <= 9:
        cleaned_st = []
        seen_ids = set()
        for idx, s in enumerate(raw_stations):
            if not isinstance(s, dict):
                continue
            gx, gy = s.get("gx"), s.get("gy")
            if (
                isinstance(gx, int)
                and not isinstance(gx, bool)
                and 5 <= gx <= 19
                and isinstance(gy, int)
                and not isinstance(gy, bool)
                and 2 <= gy <= 9
            ):
                sid = str(s.get("id") or f"ws-{idx+1}").strip()[:24] or f"ws-{idx+1}"
                if sid in seen_ids:
                    sid = f"ws-{idx+1}"
                seen_ids.add(sid)
                lbl = str(s.get("label") or f"工位 {idx+1}").strip()[:16] or f"工位 {idx+1}"
                cand = {"id": sid, "label": lbl, "gx": gx, "gy": gy}
                if not any(_stations_overlap(cand, prev) for prev in cleaned_st):
                    cleaned_st.append(cand)
        if 2 <= len(cleaned_st) <= 9:
            legacy_coords = [(5, 2), (10, 2), (15, 2), (5, 8), (10, 8), (15, 8)]
            wide_coords = [(6, 2), (12, 2), (18, 2), (6, 8), (12, 8), (18, 8)]
            if [(s["gx"], s["gy"]) for s in cleaned_st] == legacy_coords:
                for st, (nx, ny) in zip(cleaned_st, wide_coords):
                    st["gx"], st["gy"] = nx, ny
            base["stations"] = cleaned_st

    base["skin_id"] = str(raw.get("skin_id") or "").strip()[:64]
    base["skin_palette"] = sanitize_skin_palette_loose(raw.get("skin_palette"))
    base["custom_elements"] = sanitize_custom_elements_loose(raw.get("custom_elements"))
    if "zones" in raw:
        base["zones"] = _validate_zones(raw.get("zones"), strict=False)
    el_map = {el["id"]: el for el in base["custom_elements"]}

    if isinstance(raw.get("decor"), list):
        cleaned = []
        decor_remap = {
            ("d-book-1", 9, 2): (10, 2),
            ("d-lamp-1", 14, 2): (16, 2),
            ("d-plant-1", 19, 2): (22, 2),
        }
        for idx, d in enumerate(raw["decor"][:24]):
            if not isinstance(d, dict):
                continue
            kind = str(d.get("kind") or "")
            gx, gy = d.get("gx"), d.get("gy")
            if kind in DECOR_CATALOG:
                zone = DECOR_CATALOG[kind]["zone"]
            elif kind.startswith("custom:") and kind.removeprefix("custom:") in el_map:
                zone = el_map[kind.removeprefix("custom:")]["zone"]
            else:
                continue
            if isinstance(gx, int) and not isinstance(gx, bool) and 0 <= gx <= 23:
                if isinstance(gy, int) and not isinstance(gy, bool):
                    if (zone == "wall" and gy == 1) or (zone != "wall" and 2 <= gy <= 11):
                        did = str(d.get("id") or f"d-{idx+1}")[:24]
                        if (did, gx, gy) in decor_remap:
                            gx, gy = decor_remap[(did, gx, gy)]
                        cleaned.append({"id": did, "kind": kind, "gx": gx, "gy": gy})
        base["decor"] = cleaned
    return base


def load_layout(db, scope="all"):
    row = db.execute("SELECT value FROM meta WHERE key=?", (_meta_key(scope),)).fetchone()
    if not row:
        return copy.deepcopy(DEFAULT_LAYOUT)
    try:
        parsed = json.loads(row["value"])
    except (ValueError, TypeError):
        return copy.deepcopy(DEFAULT_LAYOUT)
    return _merge_default(parsed)


def listing(db):
    out = {"all": load_layout(db, "all")}
    for line in rows(db, "SELECT id FROM lines ORDER BY name"):
        out[line["id"]] = load_layout(db, line["id"])
    return out


def _require_int(value, low, high, label):
    if isinstance(value, bool) or not isinstance(value, int) or value < low or value > high:
        raise Problem(f"{label} 须为 {low}–{high} 之间的整数")
    return value


def _validate_profile(agent, p):
    """Validate one executive/engine sprite profile."""
    if p is None and agent == "claude":
        return copy.deepcopy(DEFAULT_PROFILES["claude"])
    if not isinstance(p, dict):
        raise Problem(f"缺少员工配置：{agent}")
    alias = str(p.get("alias") or "").strip()
    if not 1 <= len(alias) <= 24:
        raise Problem(f"员工名称 {agent} 须为 1–24 字")
    shirt = str(p.get("shirt") or "").strip()
    if shirt not in SHIRT_COLORS and not _HEX_COLOR_RE.match(shirt):
        raise Problem(f"员工 {agent} 服饰配色无效")
    accessory = p.get("accessory")
    if accessory not in ACCESSORIES:
        raise Problem(f"员工 {agent} 配饰无效")
    action = p.get("action") or "auto"
    if action not in IDLE_ACTIONS:
        raise Problem(f"员工 {agent} 动作状态无效")
    style_idx = _require_int(p.get("style_idx", 0), 0, 2, f"{agent} 造型款")
    return {
        "alias": alias,
        "shirt": shirt,
        "accessory": accessory,
        "action": action,
        "style_idx": style_idx,
    }


def validate_layout(raw):
    if not isinstance(raw, dict):
        raise Problem("办公室布局格式无效")
    theme = raw.get("theme")
    floor = raw.get("floor")
    wall = raw.get("wall")
    lighting = raw.get("lighting")
    if theme not in THEMES:
        raise Problem("不支持的办公室主题")
    if floor not in FLOORS:
        raise Problem("不支持的地板样式")
    if wall not in WALLS:
        raise Problem("不支持的墙面样式")
    if lighting not in LIGHTINGS:
        raise Problem("不支持的光照模式")
    board_open = raw.get("board_open", True)
    if not isinstance(board_open, bool):
        raise Problem("黑板开关状态无效")

    pet_raw = raw.get("pet")
    if not isinstance(pet_raw, dict):
        raise Problem("宠物配置无效")
    pet_enabled = pet_raw.get("enabled", True)
    if not isinstance(pet_enabled, bool):
        raise Problem("宠物开关状态无效")
    pet_kind = pet_raw.get("kind")
    if pet_kind not in PET_KINDS:
        raise Problem("不支持的宠物种类")
    pet_name = str(pet_raw.get("name") or "").strip() or "团子"
    if len(pet_name) > 16:
        raise Problem("宠物名字不超过 16 字")

    stations_raw = raw.get("stations")
    if not isinstance(stations_raw, list) or not 2 <= len(stations_raw) <= 9:
        raise Problem("公共工位数量须在 2–9 个之间")
    stations = []
    seen_st_ids = set()
    for idx, st in enumerate(stations_raw):
        if not isinstance(st, dict):
            raise Problem("工位配置项无效")
        sid = str(st.get("id") or "").strip()
        if not 1 <= len(sid) <= 24 or sid in seen_st_ids:
            raise Problem("工位标识须唯一且为 1–24 字")
        seen_st_ids.add(sid)
        lbl = str(st.get("label") or f"工位 {idx+1}").strip()
        if not 1 <= len(lbl) <= 16:
            raise Problem("工位名称须为 1–16 字")
        gx = _require_int(st.get("gx"), 5, 19, f"{lbl} 横坐标")
        gy = _require_int(st.get("gy"), 2, 9, f"{lbl} 纵坐标")
        stations.append({"id": sid, "label": lbl, "gx": gx, "gy": gy})

    for i in range(len(stations)):
        for j in range(i + 1, len(stations)):
            if _stations_overlap(stations[i], stations[j]):
                raise Problem("工位位置重叠，请留出走道")

    profiles_raw = raw.get("profiles")
    if not isinstance(profiles_raw, dict):
        raise Problem("员工队服配置无效")
    profiles = {agent: _validate_profile(agent, profiles_raw.get(agent)) for agent in ENGINE_PROFILES}
    ceo_raw = raw.get("ceo")
    ceo_prof = _validate_profile("ceo", ceo_raw) if ceo_raw is not None else copy.deepcopy(DEFAULT_CEO)

    skin_id = str(raw.get("skin_id") or "").strip()[:64]
    skin_palette = validate_skin_palette(raw.get("skin_palette"))
    custom_elements = validate_custom_elements(raw.get("custom_elements"))
    zones = _validate_zones(raw.get("zones"), strict=True)
    el_map = {el["id"]: el for el in custom_elements}

    decor_raw = raw.get("decor", [])
    if not isinstance(decor_raw, list):
        raise Problem("摆件列表无效")
    if len(decor_raw) > 24:
        raise Problem("最多放置 24 件摆件")

    decor = []
    seen_ids = set()
    solid_cells = set()
    rug_cells = set()
    for idx, item in enumerate(decor_raw):
        if not isinstance(item, dict):
            raise Problem("摆件条目格式无效")
        kind = str(item.get("kind") or "")
        if kind in DECOR_CATALOG:
            zone = DECOR_CATALOG[kind]["zone"]
        elif kind.startswith("custom:"):
            eid = kind.removeprefix("custom:")
            if eid not in el_map:
                raise Problem(f"未找到自定义像素元素：{eid}")
            zone = el_map[eid]["zone"]
        else:
            raise Problem(f"不支持的摆件类型：{kind}")
        gx = _require_int(item.get("gx"), 0, 23, "摆件横坐标")
        if zone == "wall":
            gy = _require_int(item.get("gy"), 1, 1, "墙面挂件仅可放在墙面第 1 行")
        else:
            gy = _require_int(item.get("gy"), 2, 11, "摆件纵坐标")
        cell = (gx, gy)
        if zone == "rug":
            if cell in rug_cells:
                raise Problem("同一网格不能重复铺设地毯")
            rug_cells.add(cell)
        else:
            if cell in solid_cells:
                raise Problem("同一网格不能重叠放置摆件")
            solid_cells.add(cell)
        did = str(item.get("id") or f"d-{idx + 1}").strip()[:24] or f"d-{idx + 1}"
        if did in seen_ids:
            did = f"{did[:18]}-{idx + 1}"
        seen_ids.add(did)
        decor.append({"id": did, "kind": kind, "gx": gx, "gy": gy})

    return {
        "schema": OFFICE_SCHEMA,
        "version": 0,
        "theme": theme,
        "floor": floor,
        "wall": wall,
        "lighting": lighting,
        "skin_id": skin_id,
        "skin_palette": skin_palette,
        "custom_elements": custom_elements,
        "zones": zones,
        "board_open": board_open,
        "pet": {"enabled": pet_enabled, "kind": pet_kind, "name": pet_name},
        "ceo": ceo_prof,
        "stations": stations,
        "profiles": profiles,
        "decor": decor,
    }


def save_layout(db, data):
    if not isinstance(data, dict):
        raise Problem("请求参数无效")
    scope = normalize_scope(db, data.get("scope", "all"))
    existing = load_layout(db, scope)
    prev = data.get("previous_version", -1)
    if isinstance(prev, bool) or not isinstance(prev, int) or prev != existing["version"]:
        raise Problem("办公室布局已在其他设备更新，请刷新", 409)

    if data.get("reset"):
        cleaned = copy.deepcopy(DEFAULT_LAYOUT)
    else:
        cleaned = validate_layout(data.get("layout"))
    cleaned["version"] = existing["version"] + 1
    db.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
        (_meta_key(scope), json.dumps(cleaned, ensure_ascii=False, separators=(",", ":"))),
    )
    return {"scope": scope, "layout": cleaned, "office_layouts": listing(db)}
