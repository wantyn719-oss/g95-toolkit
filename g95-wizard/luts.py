#!/usr/bin/env python3
"""24-slot G95 LUT pack (`G95LUTS.BIN`) read/write/backup helpers.

Camera facts:
  * pack is `G95L` v1, exactly 24 slots, 2916 B per packed table
  * the camera reads only header flags + payload; CRC/manifest are PC-side
  * menu names are fixed in the plugin; replacing a table does not rename it
  * after writing, the camera must be power-cycled to load the new pack
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import struct
import time
import zlib

import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import core

MAGIC = b"G95L"
VERSION = 1
SLOTS = 24
HEADER_BYTES = 64
TABLE_BYTES = 2916
PAYLOAD_BYTES = SLOTS * TABLE_BYTES
PAYLOAD_OFF = HEADER_BYTES
MANIFEST_OFF = HEADER_BYTES + PAYLOAD_BYTES

# v13.16 name+description sidecar (A:\G95NAMES.BIN)
NAMES_MAGIC = b"G95N"
NAMES_VERSION = 2
NAME_STRIDE = 48
NAMES_HEADER = 16
NAMES_BYTES = SLOTS * NAME_STRIDE
DESC_LINES = 3
DESC_STRIDE = 32
DESC_BYTES = SLOTS * DESC_LINES * DESC_STRIDE
NAMES_FILE_BYTES = NAMES_HEADER + NAMES_BYTES + DESC_BYTES
NAMES_V1_BYTES = NAMES_HEADER + NAMES_BYTES

FIXED_NAMES = [
    "富士 Velvia 50", "富士 Provia 100F", "经典正片 Cl.Chrome", "经典负片 Cl.Neg",
    "黑白 Acros 100", "电影 Eterna", "柔和 Astia 100F", "富士 Pro 400H",
    "富士 Pro 160C", "富士 Pro 800Z", "富士 Reala 100", "Superia 100",
    "Superia 200", "Superia 400", "Superia 800", "Superia 1600",
    "X-TRA 800", "富士 Velvia 100", "Provia 400F", "Provia 400X",
    "Sensia 100", "黑白 Neopan 1600", "电影 Fuji 3513", "负冲 X-Pro 200S",
]

# 与 Film-Luts 仓库目录一一对应的分类（桌面端筛选/显示用）
CATEGORIES = [
    ("fuji", "富士相机风格"),
    ("instant_consumer", "拍立得·消费"),
    ("instant_pro", "拍立得·专业"),
    ("bw", "黑白"),
    ("slide", "反转片"),
    ("neg_new", "彩色负片·新"),
    ("neg_old", "彩色负片·老"),
    ("neg_color", "彩色负片·其他"),
    ("print", "电影印片"),
    ("uncategorized", "未分类"),
]
CATEGORY_LABELS = dict(CATEGORIES)
CATEGORY_IDS = [k for k, _ in CATEGORIES]
FIXED_CATEGORIES = [
    "slide", "slide", "fuji", "fuji", "bw", "print", "slide", "neg_new",
    "neg_new", "neg_new", "neg_new", "neg_old", "neg_old", "neg_old",
    "neg_old", "neg_old", "neg_old", "slide", "slide", "slide", "slide",
    "bw", "print", "neg_old",
]

# 风格模板：相机帮助卡和桌面详情共用；字符必须已在字库中。
STYLE_DESCRIPTIONS = {
    "portrait":  ("肤色柔和自然", "低反差人像", "适合日常与人像"),
    "landscape": ("高饱和高反差", "色彩浓", "适合风光与自然"),
    "street":    ("高反差冷调", "色彩浓", "适合街拍与日常"),
    "night":     ("暗部偏青", "高反差", "适合夜景与街拍"),
    "bw":        ("黑白对比", "高反差层次", "适合街拍与人像"),
    "cinema":    ("电影胶片感", "高光柔和", "适合人像与电影"),
    "vintage":   ("暖调复古", "低反差柔和", "适合日常与街拍"),
    "instant":   ("复古低反差", "暖调柔和", "适合人像与日常"),
    "neutral":   ("色彩自然柔和", "低反差柔和", "适合日常与人像"),
}
STYLE_LABELS = {
    "portrait": "人像", "landscape": "风光", "street": "街拍",
    "night": "夜景", "bw": "黑白", "cinema": "电影",
    "vintage": "复古", "instant": "拍立得", "neutral": "自然",
}

# 每个内置槽的风格/家族（供桌面详情与相机帮助卡）
BUILTIN_META = [
    {"style": "landscape", "family": "Velvia 50", "variant": "base"},
    {"style": "neutral", "family": "Provia 100F", "variant": "base"},
    {"style": "street", "family": "Classic Chrome", "variant": "base"},
    {"style": "vintage", "family": "Classic Neg", "variant": "base"},
    {"style": "bw", "family": "Acros 100", "variant": "base"},
    {"style": "cinema", "family": "Eterna", "variant": "base"},
    {"style": "portrait", "family": "Astia 100F", "variant": "base"},
    {"style": "portrait", "family": "Pro 400H", "variant": "base"},
    {"style": "portrait", "family": "Pro 160C", "variant": "base"},
    {"style": "night", "family": "Pro 800Z", "variant": "base"},
    {"style": "neutral", "family": "Reala 100", "variant": "base"},
    {"style": "street", "family": "Superia 100", "variant": "base"},
    {"style": "street", "family": "Superia 200", "variant": "base"},
    {"style": "street", "family": "Superia 400", "variant": "base"},
    {"style": "night", "family": "Superia 800", "variant": "base"},
    {"style": "night", "family": "Superia 1600", "variant": "base"},
    {"style": "night", "family": "X-TRA 800", "variant": "base"},
    {"style": "landscape", "family": "Velvia 100", "variant": "base"},
    {"style": "neutral", "family": "Provia 400F", "variant": "base"},
    {"style": "neutral", "family": "Provia 400X", "variant": "base"},
    {"style": "neutral", "family": "Sensia 100", "variant": "base"},
    {"style": "bw", "family": "Neopan 1600", "variant": "base"},
    {"style": "cinema", "family": "Fuji 3513", "variant": "base"},
    {"style": "street", "family": "X-Pro 200S", "variant": "base"},
]
BUILTIN_DESCRIPTIONS = [
    ("高饱和风光", "红绿浓", "适合风光与自然"),
    ("自然中性色", "反差适中", "适合日常与风光"),
    ("低饱和冷调", "街拍感强", "适合街拍与日常"),
    ("复古低反差", "暖调胶片感", "适合日常与街拍"),
    ("细腻黑白", "高反差层次", "适合街拍与人像"),
    ("电影低反差", "高光柔和", "适合人像与电影"),
    ("柔和肤色", "低反差人像", "适合日常与人像"),
    ("人像肤色", "柔和自然", "适合日常与人像"),
    ("低感细腻", "色彩自然", "适合自然光人像"),
    ("高感负片", "偏绿肤色", "适合夜景人像"),
    ("自然通用", "色彩柔和", "适合日常与风光"),
    ("日常负片", "色彩鲜明", "适合街拍与日常"),
    ("日常负片", "绿色鲜明", "适合街拍与日常"),
    ("高感日常", "质感明显", "适合街拍与暗光"),
    ("高感暖调", "偏绿", "适合夜景与街拍"),
    ("高感夜景", "高质感", "适合暗光与夜景"),
    ("高感暖调", "质感明显", "适合暗光与夜景"),
    ("高饱和", "红绿浓", "适合风光与自然"),
    ("中感正片", "自然色彩", "适合日常与风光"),
    ("高感正片", "色彩清", "适合日常与风光"),
    ("柔和正片", "低反差", "适合日常与人像"),
    ("高感黑白", "高质感", "适合夜景与街拍"),
    ("电影胶片", "高反差暖调", "适合人像与电影"),
    ("负冲风格", "偏青绿", "适合街拍与日常"),
]

# 桌面端「适合大部分人」的 24 个推荐槽位。不是按测试分数排名，而是按
# 常见场景/胶片知名度挑的一组覆盖：日常、人像、风光、街拍、电影、黑白、
# 低光、复古/拍立得。Nova 项优先用内置中文条目，缺失时回退到导入的 Nova 记录。
RECOMMENDED_24 = [
    {"slot": 0,  "source": "novaluts[122]"},   # Velvia 50
    {"slot": 1,  "source": "novaluts[116]"},   # Provia 100F
    {"slot": 2,  "source": "novaluts[276]"},   # Classic Chrome
    {"slot": 3,  "source": "novaluts[313]"},   # Classic Neg
    {"slot": 4,  "source": "novaluts[289]"},   # Acros 100
    {"slot": 5,  "source": "novaluts[318]"},   # Eterna
    {"slot": 6,  "source": "novaluts[113]"},   # Astia 100F
    {"slot": 7,  "source": "novaluts[32]"},    # Pro 400H
    {"slot": 8,  "source": "novaluts[28]"},    # Pro 160C
    {"slot": 9,  "source": "novaluts[36]"},    # Pro 800Z
    {"slot": 10, "source": "novaluts[19]"},    # Reala 100
    {"slot": 13, "source": "novaluts[79]"},    # Superia 400
    {"family": "Kodak Portra 400", "name": "Kodak Portra 400"},
    {"family": "Kodak Portra 800", "name": "Kodak Portra 800"},
    {"family": "Kodak Ektar 100", "name": "Kodak Ektar 100"},
    {"family": "Kodak Tri-X 400", "name": "Kodak Tri-X 400"},
    {"family": "Kodak 2383", "name": "Kodak 2383"},
    {"family": "Agfa Ultra Color 100", "name": "Agfa Ultra Color 100"},
    {"family": "Fuji 3513", "name": "Fuji 3513"},
    {"family": "Ilford Hp 5 Plus 400", "name": "Ilford HP5 400"},
    {"family": "Ilford Delta 3200", "name": "Ilford Delta 3200"},
    {"family": "Polaroid 669", "name": "Polaroid 669"},
    {"family": "Kodak Kodachrome 64", "name": "Kodak Kodachrome 64"},
    {"family": "Agfa Vista 200", "name": "Agfa Vista 200"},
]


def _norm_key(text) -> str:
    return "".join(ch for ch in str(text or "").lower() if ch.isalnum())


def recommended_entries(entries: list[dict]) -> list[dict]:
    """Resolve the curated 24 in order from the user's current library.

    Built-in Nova entries are preferred because they carry the nicer Chinese
    names/descriptions; imported Nova records and current-card copies are
    fallbacks. Film-Luts entries are matched by family so renamed files still
    work.
    """
    pool = [e for e in entries if e]
    out: list[dict] = []
    seen: set[str] = set()
    for spec in RECOMMENDED_24:
        e = None
        if "slot" in spec:
            e = next((x for x in pool if x.get("kind") == "builtin"
                      and int(x.get("slot", -1)) == int(spec["slot"])), None)
            if e is None:
                src = spec.get("source")
                e = next((x for x in pool if x.get("kind") == "nova"
                          and x.get("source") == src), None)
        else:
            key = _norm_key(spec.get("family"))
            e = next((x for x in pool if x.get("kind") == "cube"
                      and _norm_key(x.get("family")) == key), None)
            if e is None:
                e = next((x for x in pool if x.get("kind") == "card"
                          and _norm_key(x.get("family")) == key), None)
        if e is not None and e.get("id") not in seen:
            if spec.get("name"):
                e = {**e, "name": spec["name"]}
            out.append(e)
            seen.add(e.get("id"))
    return out

FAMILY_DESCRIPTIONS = {
    # 电影印片
    "kodak 2383": ("电影胶片", "高光柔和", "适合人像与电影"),
    "kodak 2393": ("电影胶片", "冷调高反差", "适合夜景与街拍"),
    "fuji 3510": ("电影胶片", "暖调肤色", "适合人像与日常"),
    "fuji 3513": ("电影胶片", "暖调高反差", "适合日常与电影"),
    # 彩色负片
    "kodak portra 160": ("低感细腻", "肤色柔和", "适合自然光人像"),
    "kodak portra 400": ("中感通用", "自然肤色", "适合日常与人像"),
    "kodak portra 800": ("高感暖调", "质感明显", "适合暗光人像"),
    "kodak ektar 100": ("高饱和", "红绿浓", "适合风光与自然"),
    "agfa vista 200": ("暖调负片", "红色鲜明", "适合日常与街拍"),
    "agfa ultra color 100": ("高饱和负片", "红橙浓", "适合风光与日常"),
    "kodak elite color 200": ("日常负片", "色彩鲜明", "适合日常与街拍"),
    "lomography redscale 100": ("红调风格", "高反差", "适合街拍与日常"),
    # 反转片
    "kodak kodachrome 25": ("低感正片", "细腻色彩", "适合风光与人像"),
    "kodak kodachrome 64": ("经典正片", "暖调肤色", "适合人像与风光"),
    "kodak kodachrome 200": ("高感正片", "暖调肤色", "适合日常与人像"),
    "agfa precisa 100": ("经典正片", "自然色彩", "适合日常与风光"),
    "kodak ektachrome 100 vs": ("鲜明正片", "青绿鲜明", "适合风光与自然"),
    "kodak elite chrome 200": ("中感正片", "色彩鲜明", "适合日常与风光"),
    # 黑白
    "ilford hp 5 plus 400": ("黑白对比", "质感自然", "适合街拍与人像"),
    "ilford delta 3200": ("高感黑白", "暗部层次", "适合夜景与街拍"),
    "kodak t-max 100": ("低感黑白", "细腻层次", "适合风光与人像"),
    "kodak tri-x 400": ("黑白高反差", "质感明显", "适合街拍与人像"),
    # 拍立得
    "polaroid 669": ("拍立风格", "低反差", "适合人像与日常"),
    "polaroid 690": ("拍立风格", "暖调柔和", "适合日常与人像"),
}
STYLE_BY_CATEGORY = {
    "print": "cinema", "bw": "bw", "instant_consumer": "instant",
    "instant_pro": "instant", "slide": "landscape", "neg_new": "portrait",
    "neg_old": "street", "neg_color": "landscape", "fuji": "neutral",
    "uncategorized": "neutral",
}
_VARIANT_RE = None


def _base_family(name: str) -> tuple[str, str]:
    """Return (family, variant) from a Film-Luts filename/title."""
    import re
    n = os.path.splitext(os.path.basename(name or ""))[0].lower()
    n = re.sub(r"^(print|bw|colorslide|fujixtransiii|instant_consumer|instant_pro|negative_color|negative_new|negative_old)_", "", n)
    variant = "base"
    for suf in ("constlclip", "constlmap", "cuspclip", "+++", "++", "+", "---", "--", "-",
                "cold_warm", "cold", "warm", "alt", "hc", "early", "negative", "tonal", "80s", "generic"):
        if n.endswith("_" + suf):
            variant = suf
            n = n[: -(len(suf) + 1)]
            break
    n = n.replace("_", " ")
    return n.upper() if len(n) <= 4 else n.title(), variant


def infer_style(category: str, name: str = "") -> str:
    return STYLE_BY_CATEGORY.get(category, "neutral")


def _family_description(family: str) -> tuple[str, str, str] | None:
    """Match a family name against the catalog, tolerating prefixes/plus signs."""
    import re
    key = (family or "").strip().lower()
    if not key:
        return None
    norm = re.sub(r"[^a-z0-9]", "", key).replace("plus", "")
    for k, desc in FAMILY_DESCRIPTIONS.items():
        kn = re.sub(r"[^a-z0-9]", "", k).replace("plus", "")
        if not kn:
            continue
        if key == k or norm == kn or kn in norm or norm in kn:
            return desc
    return None


def _glyph_safe(text, glyphs: dict) -> bool:
    return all(ch in glyphs for ch in str(text or ""))


def _fallback_description(family: str, style: str, glyphs: dict) -> tuple[str, str, str]:
    """Unique description for families outside the catalog: family name first line."""
    fam = (family or "").strip()
    label = STYLE_LABELS.get(style, "自然")
    if "得" not in glyphs:
        label = label.replace("拍立得", "拍立")
    line1 = None
    if fam:
        cand = fam[:18].strip()
        if _glyph_safe(cand, glyphs):
            line1 = cand
    if not line1:
        line1 = f"{label}胶片"
    return (line1, f"{label}风格", "适合日常与街拍")


def _safe_desc(desc, style: str, family: str, glyphs: dict) -> list[str]:
    lines = [str(x) for x in (desc or [])][:3]
    if len(lines) == 3 and all(_glyph_safe(x, glyphs) for x in lines):
        return lines
    fb = list(_fallback_description(family or "", style, glyphs))
    if all(_glyph_safe(x, glyphs) for x in fb):
        return fb
    return list(STYLE_DESCRIPTIONS.get(style, STYLE_DESCRIPTIONS["neutral"]))


def camera_name(entry: dict, glyphs: dict | None = None) -> str:
    """Return a name the camera font can actually encode.

    Film-Luts imported from filenames may contain `_`, and some Nova names may
    contain `&`; when the original cannot be encoded, prefer the human family
    name, then a cleaned-up version of the original.
    """
    glyphs = glyphs or load_glyph_map()
    for cand in (entry.get("name"), entry.get("family")):
        text = " ".join(str(cand or "").split())
        if text and _glyph_safe(text, glyphs):
            return text
    raw = " ".join(str(entry.get("name") or entry.get("family") or "LUT").split())
    cleaned = "".join(ch if ch in glyphs else " " for ch in raw)
    cleaned = " ".join(cleaned.split())
    return cleaned or "LUT"



def meta_for_entry(entry: dict) -> dict:
    """Fill category/style/family/variant/desc for a library or slot entry."""
    cat = entry.get("category") or "uncategorized"
    glyphs = load_glyph_map()
    if entry.get("kind") == "builtin":
        try:
            slot = int(entry.get("slot", -1))
            if 0 <= slot < 24:
                m = BUILTIN_META[slot]
                desc = _safe_desc(BUILTIN_DESCRIPTIONS[slot], m["style"],
                                  m["family"], glyphs)
                return {"category": FIXED_CATEGORIES[slot], "style": m["style"],
                        "family": m["family"], "variant": m["variant"],
                        "desc": desc}
        except Exception:
            pass
    style = entry.get("style") or infer_style(cat, entry.get("name", ""))
    family = entry.get("family")
    variant = entry.get("variant", "base")
    if not family:
        family, variant = _base_family(entry.get("source") or entry.get("name") or "")
    desc = _family_description(family)
    if not desc and entry.get("desc"):
        desc = entry.get("desc")
    if not desc:
        desc = STYLE_DESCRIPTIONS.get(style, STYLE_DESCRIPTIONS["neutral"])
        if family:
            desc = _fallback_description(family, style, glyphs)
    return {"category": cat, "style": style, "family": family, "variant": variant,
            "desc": _safe_desc(desc, style, family, glyphs)}
_FOLDER_CATEGORY = {
    "bw": "bw",
    "colorslide": "slide",
    "fujixtransiii": "fuji",
    "instant_consumer": "instant_consumer",
    "instant_pro": "instant_pro",
    "negative_color": "neg_color",
    "negative_new": "neg_new",
    "negative_old": "neg_old",
    "print": "print",
}


def infer_category(path: str) -> str:
    """Infer a UI category from a .cube path/name (Film-Luts folder layout)."""
    p = (path or "").replace("\\", "/").lower()
    for part in reversed(p.split("/")):
        if part in _FOLDER_CATEGORY:
            return _FOLDER_CATEGORY[part]
    name = os.path.basename(p)
    if any(x in name for x in ("2383", "2393", "3510", "3513")):
        return "print"
    if any(x in name for x in ("kodachrome", "ektachrome", "velvia", "provia", "astia", "sensia", "elite_chrome")):
        return "slide"
    if any(x in name for x in ("acros", "tri-x", "trix", "hp5", "hp_5", "delta", "tmax", "t-max", "neopan", "apx", "pan_f")):
        return "bw"
    if any(x in name for x in ("polaroid", "fp-100", "fp100", "fp-3000", "instant")):
        return "instant_pro"
    if any(x in name for x in ("portra", "superia", "vista", "ektar", "ultra", "reala", "pro_400h", "400h", "160c", "800z")):
        return "neg_new"
    if any(x in name for x in ("redscale", "xpro", "x-pro", "cross")):
        return "neg_old"
    return "uncategorized"


def default_pack() -> str:
    """Bundled NOVA table store (24 built-in Fuji tables); also the pack the
    v13.11 rollback writes.  This is NOT the software's default: every path
    that writes a "default" 24-slot pack must use recommended_slots()."""
    return core.asset("G95LUTS.BIN")


def read_pack(path: str) -> dict:
    data = open(path, "rb").read()
    if len(data) < MANIFEST_OFF:
        raise ValueError("pack too short")
    if data[:4] != MAGIC:
        raise ValueError("pack magic mismatch")
    ver, count = struct.unpack_from("<II", data, 4)
    if ver != VERSION or count != SLOTS:
        raise ValueError(f"pack version/count mismatch: {ver}/{count}")
    crc = struct.unpack_from("<I", data, 0x0C)[0]
    payload = data[PAYLOAD_OFF:MANIFEST_OFF]
    if (zlib.crc32(payload) & 0xFFFFFFFF) != crc:
        raise ValueError("pack CRC mismatch")
    flags = list(data[0x10:0x10 + SLOTS])
    tables = [payload[i * TABLE_BYTES:(i + 1) * TABLE_BYTES] for i in range(SLOTS)]
    manifest = {}
    tail = data[MANIFEST_OFF:]
    if tail.startswith(b"{"):
        try:
            manifest = json.loads(tail.decode("utf-8"))
        except Exception:
            manifest = {}
    mslots = {int(s.get("slot", i)): s for i, s in enumerate(manifest.get("slots", []))}
    slots = []
    for i in range(SLOTS):
        m = mslots.get(i, {})
        src = m.get("source", "pack")
        kind = m.get("kind")
        if not kind and str(src).startswith("novaluts["):
            kind = "builtin"
        base = {
            "slot": i,
            "kind": kind,
            "name": m.get("name") or FIXED_NAMES[i],
            "category": m.get("category") or FIXED_CATEGORIES[i],
            "style": m.get("style"),
            "family": m.get("family"),
            "variant": m.get("variant", "base"),
            "desc": m.get("desc"),
            "flags": flags[i],
            "source": src,
            "origin": m.get("origin", ""),
            "origin_project": m.get("origin_project", ""),
            "packed": tables[i],
        }
        slots.append({**base, **meta_for_entry(base)})
    return {"path": path, "crc32": f"{crc:08x}", "slots": slots,
            "manifest": manifest, "tables": tables}


def _pack_one(slot: dict) -> bytes:
    if slot.get("packed") is not None:
        b = bytes(slot["packed"])
        if len(b) != TABLE_BYTES:
            raise ValueError(f"slot {slot['slot']} packed size {len(b)}")
        return b
    logical = slot.get("logical")
    if logical is None:
        raise ValueError(f"slot {slot['slot']} has no packed/logical table")
    if len(logical) != 2187:
        raise ValueError(f"slot {slot['slot']} logical size {len(logical)}")
    import g95_lut_select as LSEL
    return LSEL.pack_logical(bytes(logical))


_NEUTRAL_PACKED: bytes | None = None


def unpack_packed(table: bytes) -> bytes:
    """Inverse of NOVA lut3d_pack: 2916-byte packed -> 2187-byte logical."""
    if len(table) != TABLE_BYTES:
        raise ValueError(f"packed table size {len(table)} != {TABLE_BYTES}")
    out = bytearray(2187)
    grp_order = (0, 4, 1, 2, 5, 6, 3, 7)
    n = 0
    for d in range(8):
        pb, pc, pa = d & 1, (d >> 1) & 1, (d >> 2) & 1
        for g in range(8):
            want = grp_order[g]
            for i in range(pa, 9, 2):
                for k in range(pc, 9, 2):
                    for j in range(pb, 9, 2):
                        m = ((i == 8) << 2) | ((j == 8) << 1) | (k == 8)
                        if m != want:
                            continue
                        a, bc = struct.unpack_from("<HH", table, 4 * n)
                        off = ((i * 9 + k) * 9 + j) * 3
                        out[off] = a & 63
                        out[off + 1] = (bc >> 6) & 63
                        out[off + 2] = bc & 63
                        n += 1
    assert n == 729, n
    return bytes(out)


def neutral_logical() -> bytes:
    """9x9x9 identity table in the 6-bit logical layout used by NOVA."""
    lut = bytearray(2187)
    for iy in range(9):
        y = (iy * 63 + 4) // 8
        for icb in range(9):
            cb = (icb * 63 + 4) // 8
            for icr in range(9):
                cr = (icr * 63 + 4) // 8
                off = ((iy * 9 + icb) * 9 + icr) * 3
                lut[off], lut[off + 1], lut[off + 2] = y, cb, cr
    return bytes(lut)


def neutral_packed() -> bytes:
    """Packed identity table used by unused slots (flags=0 = disabled)."""
    global _NEUTRAL_PACKED
    if _NEUTRAL_PACKED is None:
        import g95_lut_select as LSEL
        _NEUTRAL_PACKED = LSEL.pack_logical(neutral_logical())
    return _NEUTRAL_PACKED


def unused_slot(slot: int) -> dict:
    """A disabled placeholder slot: identity table, flags=0, name 未启用."""
    return {
        "slot": int(slot),
        "kind": "unused",
        "name": "未启用",
        "category": "uncategorized",
        "style": "neutral",
        "family": "未启用",
        "variant": "base",
        "desc": ["未启用", "关闭", "可不用"],
        "flags": 0,
        "source": "未启用",
        "origin_project": "未启用",
        "packed": neutral_packed(),
        "logical": None,
    }


def batch_rebuild(slots: list[dict], entries: list[dict]) -> list[dict]:
    """Fill slots 0..N-1 from entries (in order), then mark the rest unused."""
    if not 1 <= len(entries) <= SLOTS:
        raise ValueError(f"需要选择 1..{SLOTS} 个 LUT，当前 {len(entries)} 个")
    for i, entry in enumerate(entries):
        assign_to_slot(slots, i, entry)
    for i in range(len(entries), SLOTS):
        slots[i] = unused_slot(i)
    return slots


def batch_replace(slots: list[dict], entries: list[dict], target_slots: list[int]) -> list[dict]:
    """Replace exactly the selected slots with the selected LUTs, in order."""
    targets = sorted({int(s) for s in target_slots})
    if not entries:
        raise ValueError("请选择至少一个 LUT")
    if len(entries) != len(targets):
        raise ValueError(f"选中的 LUT 有 {len(entries)} 个，槽有 {len(targets)} 个；数量必须相同")
    if any(not 0 <= s < SLOTS for s in targets):
        raise ValueError("槽号超出 0..23")
    for slot, entry in zip(targets, entries):
        assign_to_slot(slots, slot, entry)
    return slots


def load_glyph_map() -> dict:
    """char -> glyph id for the v13.15 names font."""
    data = json.load(open(core.asset("GLYPH_MAP.json"), encoding="utf-8"))
    return data["glyphs"]


def encode_text(text: str, max_bytes: int, glyphs: dict | None = None) -> bytes:
    """Encode text into NUL-terminated variable-length glyph IDs."""
    glyphs = glyphs or load_glyph_map()
    out = bytearray()
    for ch in (text or "").strip():
        gid = glyphs.get(ch)
        if gid is None:
            raise ValueError(f"字库缺字：{ch!r}（{text}）")
        if 1 <= gid <= 127:
            out.append(gid)
        elif 128 <= gid <= 16511:
            u = gid - 128
            out.append(0x80 | (u >> 7))
            out.append(0x80 | (u & 0x7F))
        else:
            raise ValueError(f"字形编号超出范围：{ch!r} -> {gid}")
    out.append(0)
    if len(out) > max_bytes:
        raise ValueError(f"文字太长：{len(out)} 字节，最多 {max_bytes - 1} 字节")
    return bytes(out)


def encode_name(name: str, glyphs: dict | None = None) -> bytes:
    return encode_text(name, NAME_STRIDE, glyphs)


def names_blob(slots: list[dict], glyphs: dict | None = None) -> bytes:
    """Build header + 24 names + 24*3 short description lines (v2)."""
    if len(slots) != SLOTS:
        raise ValueError(f"need exactly {SLOTS} slots, got {len(slots)}")
    glyphs = glyphs or load_glyph_map()
    out = bytearray(struct.pack("<4sIII", NAMES_MAGIC, NAMES_VERSION, SLOTS, NAME_STRIDE))
    for i, s in enumerate(sorted(slots, key=lambda x: x["slot"])):
        if s["slot"] != i:
            raise ValueError(f"slot order mismatch at {i}")
        name = s.get("name") or FIXED_NAMES[int(s["slot"])]
        enc = encode_name(name, glyphs)
        out.extend(enc)
        out.extend(b"\x00" * (NAME_STRIDE - len(enc)))
    for i, s in enumerate(sorted(slots, key=lambda x: x["slot"])):
        meta = meta_for_entry({**s, "slot": i})
        desc = list(meta.get("desc") or STYLE_DESCRIPTIONS["neutral"])
        for line in range(DESC_LINES):
            text = desc[line] if line < len(desc) else ""
            enc = encode_text(text, DESC_STRIDE, glyphs) if text else b"\x00"
            out.extend(enc)
            out.extend(b"\x00" * (DESC_STRIDE - len(enc)))
    assert len(out) == NAMES_FILE_BYTES, len(out)
    return bytes(out)


def write_names(path: str, slots: list[dict]) -> dict:
    data = names_blob(slots)
    tmp = path + ".NEW"
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    return {"path": path, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def read_names(path: str) -> list[str]:
    data = open(path, "rb").read()
    if data[:4] != NAMES_MAGIC:
        raise ValueError("names file magic mismatch")
    ver, count, stride = struct.unpack_from("<III", data, 4)
    if (count, stride) != (SLOTS, NAME_STRIDE) or ver not in (1, 2):
        raise ValueError("names file version/count/stride mismatch")
    expected = NAMES_V1_BYTES if ver == 1 else NAMES_FILE_BYTES
    if len(data) != expected:
        raise ValueError(f"names file size mismatch: {len(data)} != {expected}")
    # Use the glyph map to decode variable-length IDs (for diagnostics only).
    glyphs = load_glyph_map()
    inv = {int(v): k for k, v in glyphs.items()}
    out = []
    for i in range(SLOTS):
        raw = data[NAMES_HEADER + i * NAME_STRIDE:NAMES_HEADER + (i + 1) * NAME_STRIDE]
        ids, j = [], 0
        while j < len(raw) and raw[j] != 0:
            b0 = raw[j]
            if b0 < 0x80:
                ids.append(b0); j += 1
            elif j + 1 < len(raw) and raw[j + 1] >= 0x80:
                ids.append(128 + ((b0 & 0x7F) << 7) + (raw[j + 1] & 0x7F)); j += 2
            else:
                break
        out.append("".join(inv.get(g, "?") for g in ids))
    return out


def write_pack(path: str, slots: list[dict]) -> dict:
    if len(slots) != SLOTS:
        raise ValueError(f"need exactly {SLOTS} slots, got {len(slots)}")
    payload = bytearray()
    flags = bytearray()
    mslots = []
    for i, s in enumerate(sorted(slots, key=lambda x: x["slot"])):
        if s["slot"] != i:
            raise ValueError(f"slot order mismatch at {i}")
        packed = _pack_one(s)
        if len(packed) != TABLE_BYTES:
            raise ValueError(f"slot {i} packed size {len(packed)}")
        payload += packed
        flags.append(int(s.get("flags", 7)) & 0xFF)
        meta = meta_for_entry({**s, "slot": i})
        mslots.append({"slot": i, "name": s.get("name") or FIXED_NAMES[i],
                       "category": meta["category"], "style": meta["style"],
                       "family": meta["family"], "variant": meta["variant"],
                       "desc": meta["desc"],
                       "flags": int(s.get("flags", 7)) & 0xFF,
                       "source": s.get("source", "wizard"),
                       "origin": s.get("origin", ""),
                       "origin_project": s.get("origin_project") or source_project(s)})
    crc = zlib.crc32(payload) & 0xFFFFFFFF
    manifest = {"version": 1, "slots": mslots,
                "converter": {"tool": "g95-wizard"}}
    hdr = struct.pack("<4sIII24s24s", MAGIC, VERSION, SLOTS, crc,
                      bytes(flags), b"\x00" * 24)
    out = hdr + bytes(payload) + json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
    tmp = path + ".NEW"
    with open(tmp, "wb") as f:
        f.write(out)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    return {"path": path, "size": len(out), "crc32": f"{crc:08x}",
            "slots": len(mslots)}


def read_card_pack(root: str) -> tuple[dict, str]:
    """Return (pack, source). Falls back to the bundled default pack."""
    p = os.path.join(root.rstrip("\\/") + "\\", "G95LUTS.BIN")
    if os.path.isfile(p):
        return read_pack(p), "card"
    return read_pack(default_pack()), "default"


def import_cube(slot: int, cube_path: str, name: str = "", flags: int = 7) -> dict:
    if not 0 <= slot < SLOTS:
        raise ValueError("slot must be 0..23")
    import cube as CB
    title, cube_arr, dmin, dmax = CB.parse_cube(cube_path)
    logical = CB.cube_to_logical(cube_arr, dmin, dmax, mode="fit", interp="tetra",
                                 matrix="bt601")
    return {"slot": slot, "name": name or title or os.path.basename(cube_path),
            "flags": flags, "logical": logical, "source": os.path.basename(cube_path)}


def backup_dir() -> str:
    p = os.path.join(core.user_data_dir(), "backups")
    os.makedirs(p, exist_ok=True)
    return p


def backup_pack(root: str) -> dict:
    pack, source = read_card_pack(root)
    ts = time.strftime("%Y%m%d_%H%M%S")
    src = pack["path"]
    dst = os.path.join(backup_dir(), f"G95LUTS_{ts}.bin")
    shutil.copy2(src, dst)
    out = {"path": dst, "sha256": core.sha256_file(dst), "source": source}
    names_src = os.path.join(root.rstrip("\\/") + "\\", "G95NAMES.BIN")
    if os.path.isfile(names_src):
        names_dst = os.path.join(backup_dir(), f"G95NAMES_{ts}.bin")
        shutil.copy2(names_src, names_dst)
        out["names_path"] = names_dst
        out["names_sha256"] = core.sha256_file(names_dst)
    return out


def list_backups() -> list[dict]:
    """List G95LUTS_*.bin backups with their matching names sidecar."""
    d = backup_dir()
    out = []
    for n in sorted(os.listdir(d), reverse=True):
        if not (n.startswith("G95LUTS_") and n.endswith(".bin")):
            continue
        p = os.path.join(d, n)
        ts = n[len("G95LUTS_"):-4]
        np = os.path.join(d, f"G95NAMES_{ts}.bin")
        try:
            mtime = time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(p)))
        except OSError:
            mtime = ""
        out.append({"pack": p, "names": np if os.path.isfile(np) else "",
                    "time": mtime, "name": n})
    return out


def restore_backup(root: str, pack_path: str, names_path: str | None = None,
                   log=print) -> dict:
    """Write a previously backed-up LUT pack (and names) back to the card."""
    root = root.rstrip("\\/") + "\\"
    if not core.is_removable(root):
        raise RuntimeError("不是可移动 SD 卡，拒绝写入")
    pack = read_pack(pack_path)
    if names_path:
        read_names(names_path)
    sha = core.write_file_verified(root, pack_path, "G95LUTS.BIN")
    if names_path:
        nsha = core.write_file_verified(root, names_path, core.NAMES_FILE)
    else:
        # Old backup without a names sidecar: regenerate names from the pack so
        # the camera does not keep stale names from the previous card content.
        tmp = os.path.join(core.user_data_dir(), "G95NAMES_RESTORE.NEW.bin")
        write_names(tmp, pack["slots"])
        nsha = core.write_file_verified(root, tmp, core.NAMES_FILE)
    back = read_pack(os.path.join(root, "G95LUTS.BIN"))
    if back["crc32"] != pack["crc32"]:
        raise RuntimeError("恢复后 CRC 不一致")
    log(f"已恢复 LUT 备份：{os.path.basename(pack_path)}  CRC {pack['crc32']}")
    return {"sha256": sha, "names_sha256": nsha, "crc32": pack["crc32"]}


def write_card_pack(root: str, slots: list[dict], log=print) -> dict:
    tmp = os.path.join(core.user_data_dir(), "G95LUTS.NEW.bin")
    names_tmp = os.path.join(core.user_data_dir(), "G95NAMES.NEW.bin")
    rep = write_pack(tmp, slots)
    nrep = write_names(names_tmp, slots)
    # local readback before touching the card
    chk = read_pack(tmp)
    if chk["crc32"] != rep["crc32"]:
        raise RuntimeError("local pack CRC readback mismatch")
    read_names(names_tmp)  # validates magic/version/stride and round-trip decode
    sha = core.write_file_verified(root, tmp, "G95LUTS.BIN")
    nsha = core.write_file_verified(root, names_tmp, core.NAMES_FILE)
    back = read_pack(os.path.join(root.rstrip("\\/") + "\\", "G95LUTS.BIN"))
    if back["crc32"] != rep["crc32"]:
        raise RuntimeError("card pack CRC readback mismatch")
    log(f"LUT 包已写入 SD 卡：{rep['size']} B，CRC {rep['crc32']}，SHA {sha[:16]}…")
    log(f"名字表已写入 SD 卡：{nrep['size']} B，SHA {nsha[:16]}…")
    log("请把卡插回相机，拔电池 10 秒再开机（冷启动）后生效。")
    return {"sha256": sha, "names_sha256": nsha, "crc32": rep["crc32"],
            "size": rep["size"], "names_size": nrep["size"]}


def selftest() -> None:
    p = read_pack(default_pack())
    assert len(p["slots"]) == SLOTS
    assert p["crc32"] == "4a625c2f"
    # round-trip: replace slot 0 with slot 1's table, write, read back
    slots = [dict(s) for s in p["slots"]]
    slots[0]["packed"] = p["tables"][1]
    tmp = os.path.join(core.user_data_dir(), "pack_selftest.bin")
    rep = write_pack(tmp, slots)
    q = read_pack(tmp)
    assert q["crc32"] == rep["crc32"]
    assert q["tables"][0] == p["tables"][1]
    # names sidecar round-trip (default Chinese names + an English custom name)
    p["slots"][0]["name"] = "Kodak 2383"
    np = os.path.join(core.user_data_dir(), "names_selftest.bin")
    nrep = write_names(np, p["slots"])
    assert nrep["size"] == NAMES_FILE_BYTES
    assert read_names(np)[0] == "Kodak 2383"

    # batch rebuild: 5 LUTs -> slots 0..4, rest unused (flags=0, identity table)
    lib = [e for e in load_library() if e.get("kind") == "builtin"][:5]
    assert len(lib) == 5
    batch = [dict(s) for s in p["slots"]]
    batch_rebuild(batch, lib)
    assert [s["name"] for s in batch[:5]] == [e["name"] for e in lib]
    assert all(s["name"] == "未启用" and s["flags"] == 0 for s in batch[5:])
    assert all(len(s["packed"]) == TABLE_BYTES for s in batch)
    bp = os.path.join(core.user_data_dir(), "batch_selftest.bin")
    bn = os.path.join(core.user_data_dir(), "batch_selftest_names.bin")
    write_pack(bp, batch)
    write_names(bn, batch)
    assert read_names(bn)[5] == "未启用"

    # one-to-one batch replace leaves the other slots untouched
    rep_slots = [dict(s) for s in p["slots"]]
    batch_replace(rep_slots, lib[:2], [3, 7])
    assert rep_slots[3]["name"] == lib[0]["name"]
    assert rep_slots[7]["name"] == lib[1]["name"]
    assert rep_slots[4]["name"] == p["slots"][4]["name"]

    # card-slot library entries: save packed tables and re-assign them
    import tempfile
    old_dir = library_dir
    tmp_lib = tempfile.mkdtemp()
    try:
        globals()["library_dir"] = lambda: tmp_lib
        card_lib = sync_card_library("F:/", p, [])
        assert len(card_lib) == SLOTS and all(e["kind"] == "card" for e in card_lib)
        assert os.path.getsize(card_lib[0]["path"]) == TABLE_BYTES
        target = [dict(s) for s in p["slots"]]
        assign_to_slot(target, 0, card_lib[7])
        assert target[0]["name"] == card_lib[7]["name"]
        assert target[0]["packed"] == p["tables"][7]
    finally:
        globals()["library_dir"] = old_dir
        shutil.rmtree(tmp_lib, ignore_errors=True)
    print("LUT pack + names selftest PASS")


# ---------------------------------------------------------------------------
# Local LUT library (PC-side, unlimited) + assignment to the camera's 24 slots
# ---------------------------------------------------------------------------
def library_dir() -> str:
    p = os.path.join(core.user_data_dir(), "lut_library")
    os.makedirs(p, exist_ok=True)
    return p


def library_index() -> str:
    return os.path.join(library_dir(), "index.json")


def source_project(entry: dict) -> str:
    """Human-readable source project for a library/slot entry."""
    kind = entry.get("kind")
    origin = str(entry.get("origin") or entry.get("source") or "")
    if kind == "builtin":
        return "Nova / G85"
    if kind == "nova":
        return "Nova / G85"
    if kind == "unused":
        return "—"
    if origin in ("未启用", "unused"):
        return "未启用"
    if origin.startswith("novaluts["):
        return "Nova / G85"
    if origin.lower().endswith(".cube"):
        base = os.path.basename(origin).lower()
        known = any(base.startswith(p) for p in (
            "print_", "negative_", "colorslide_", "bw_",
            "fujixtransiii_", "instant_consumer_", "instant_pro_"))
        if known:
            return "Film-Luts"
        return "导入" if kind == "cube" else "外部 .cube"
    proj = entry.get("origin_project")
    if proj and proj != "—":
        return proj
    if kind == "cube":
        return "导入"
    if kind == "card":
        return "卡上"
    return "—"


def _builtin_entries() -> list[dict]:
    pack = read_pack(default_pack())
    out = []
    for s in pack["slots"]:
        e = {"id": f"builtin-{s['slot']}", "name": s["name"], "kind": "builtin",
             "slot": s["slot"], "category": s.get("category") or FIXED_CATEGORIES[s["slot"]],
             "flags": s["flags"]}
        out.append({**e, **meta_for_entry(e)})
    return out


_RECOMMENDED_CACHE: list[dict] | None = None


def recommended_slots() -> list[dict]:
    """The curated recommended 24 slots — the ONE default the software writes.

    The first install and every other "write default LUT" path use this, so
    all of them put the same 24 looks on the card (Kodak 2383 + Agfa in,
    Kodak 2393 out).  Built once per process; callers get their own copy."""
    global _RECOMMENDED_CACHE
    if _RECOMMENDED_CACHE is None:
        _RECOMMENDED_CACHE = _build_recommended_slots()
    return [dict(s) for s in _RECOMMENDED_CACHE]


def _build_recommended_slots() -> list[dict]:
    import cube as CB
    entries = _builtin_entries()
    d = core.asset("film_luts")
    if os.path.isdir(d):
        for i, fn in enumerate(sorted(f for f in os.listdir(d)
                                      if f.lower().endswith(".cube"))):
            p = os.path.join(d, fn)
            try:
                title, _c, _dmin, _dmax = CB.parse_cube(p)
            except Exception:
                title = ""
            e = {"id": f"filmrec-{i}", "name": title or os.path.splitext(fn)[0],
                 "kind": "cube", "path": p, "category": infer_category(p),
                 "flags": 7, "source": fn, "origin_project": "Film-Luts"}
            entries.append({**e, **meta_for_entry(e)})
    recs = recommended_entries(entries)
    if len(recs) < SLOTS:
        raise RuntimeError(f"推荐库不完整：只找到 {len(recs)} / {SLOTS} 个")
    slots = [unused_slot(i) for i in range(SLOTS)]
    batch_rebuild(slots, recs)
    return slots


def load_library() -> list[dict]:
    p = library_index()
    if os.path.isfile(p):
        try:
            data = json.load(open(p, encoding="utf-8"))
            entries = data.get("entries", [])
            if entries:
                changed = False
                for e in entries:
                    if e.get("category"):
                        continue
                    if e.get("kind") == "builtin":
                        e["category"] = FIXED_CATEGORIES[int(e.get("slot", 0)) % SLOTS]
                    elif e.get("kind") == "cube":
                        e["category"] = infer_category(e.get("path", ""))
                    else:
                        e["category"] = "uncategorized"
                    changed = True
                if changed:
                    save_library(entries)
                return entries
        except Exception:
            pass
    entries = _builtin_entries()
    save_library(entries)
    return entries


def save_library(entries: list[dict]) -> None:
    p = library_index()
    tmp = p + ".NEW"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"version": 1, "entries": entries}, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)


def import_cubes(paths: list[str], flags: int = 7) -> tuple[list[dict], list[str]]:
    """Copy .cube files into the local library. Returns (entries, errors)."""
    import cube as CB
    entries = load_library()
    errors = []
    for p in paths:
        try:
            title, _c, _dmin, _dmax = CB.parse_cube(p)
            raw = open(p, "rb").read()
            h = hashlib.sha256(raw).hexdigest()[:12]
            eid = "cube-" + h
            if any(e.get("id") == eid for e in entries):
                continue
            ext = os.path.splitext(p)[1] or ".cube"
            dst = os.path.join(library_dir(), h + ext)
            if os.path.abspath(p) != os.path.abspath(dst):
                shutil.copy2(p, dst)
            e = {"id": eid, "name": title or os.path.basename(p),
                 "kind": "cube", "path": dst, "category": infer_category(p),
                 "source": os.path.basename(p), "origin_project": "导入",
                 "flags": flags}
            entries.append({**e, **meta_for_entry(e)})
        except Exception as e:
            errors.append(f"{os.path.basename(p)}: {e}")
    save_library(entries)
    return entries, errors


def import_novaluts(path: str, flags: int = 7) -> tuple[list[dict], int]:
    """Import all records from a NOVALUTS.BIN pack into the local library."""
    data = open(path, "rb").read()
    if len(data) < 8 or data[:4] != b"NLUT":
        raise ValueError("不是 Nova 的 NOVALUTS.BIN（magic 不是 NLUT）")
    n, rs = struct.unpack_from("<HH", data, 4)
    if rs < 2211 or len(data) < 8 + n * rs:
        raise ValueError("NOVALUTS.BIN 记录表不完整")
    entries = load_library()
    have = {e.get("id") for e in entries}
    added = 0
    d = library_dir()
    os.makedirs(d, exist_ok=True)
    for i in range(n):
        off = 8 + i * rs
        name = data[off:off + 20].split(b"\x00", 1)[0].decode("ascii", "replace").strip()
        table = data[off + 24:off + 24 + 2187]
        if len(table) != 2187:
            continue
        h = hashlib.sha256(table).hexdigest()[:12]
        eid = f"nova-{i}-{h}"
        if eid in have:
            continue
        dst = os.path.join(d, f"nova_{h}.bin")
        if not os.path.isfile(dst) or os.path.getsize(dst) != 2187:
            tmp = dst + ".NEW"
            with open(tmp, "wb") as f:
                f.write(table)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, dst)
        e = {"id": eid, "name": name or f"Nova {i}", "kind": "nova",
             "path": dst, "category": infer_category(name),
             "source": f"novaluts[{i}]", "origin_project": "Nova / G85",
             "flags": flags}
        entries.append({**e, **meta_for_entry(e)})
        have.add(eid)
        added += 1
    if added:
        save_library(entries)
    return entries, added


def import_builtin_library() -> tuple[list[dict], int, int, list[str]]:
    """Import the bundled Nova 326 and Film-Luts 24 into the local library."""
    entries, nova_added = import_novaluts(core.asset("NOVALUTS.BIN"))
    d = core.asset("film_luts")
    cubes = []
    if os.path.isdir(d):
        cubes = [os.path.join(d, f) for f in sorted(os.listdir(d)) if f.lower().endswith(".cube")]
    entries, errors = import_cubes(cubes)
    return entries, nova_added, len(cubes) - len(errors), errors


def remove_library_item(entries: list[dict], entry_id: str) -> list[dict]:
    keep = [e for e in entries if e.get("id") != entry_id]
    for e in entries:
        if e.get("id") == entry_id and e.get("kind") in ("cube", "nova"):
            try:
                os.remove(e["path"])
            except Exception:
                pass
    save_library(keep)
    return keep


def assign_to_slot(slots: list[dict], slot: int, entry: dict) -> list[dict]:
    """Put a library LUT into one camera slot; the fixed camera name stays."""
    if not 0 <= slot < SLOTS:
        raise ValueError("slot must be 0..23")
    cname = camera_name(entry)
    if entry.get("kind") == "builtin":
        base = read_pack(default_pack())["slots"][int(entry["slot"])]
        slots[slot].update({"kind": None, "packed": base["packed"], "logical": None,
                            "name": cname, "source": entry["name"],
                            "origin": "novaluts[builtin]", "origin_project": "Nova / G85",
                            "category": entry.get("category") or base.get("category") or "uncategorized",
                            "flags": base["flags"]})
    elif entry.get("kind") == "cube":
        s = import_cube(slot, entry["path"], name=cname,
                        flags=int(entry.get("flags", 7)))
        slots[slot].update({"kind": None, "packed": None, "logical": s["logical"],
                            "name": cname, "source": entry["name"],
                            "origin": entry.get("source", entry["name"]),
                            "origin_project": entry.get("origin_project") or "导入",
                            "category": entry.get("category") or infer_category(entry.get("path", "")),
                            "flags": s["flags"]})
    elif entry.get("kind") == "nova":
        path = entry.get("path", "")
        data = open(path, "rb").read() if path and os.path.isfile(path) else b""
        if len(data) != 2187:
            raise ValueError(f"Nova LUT 文件缺失或大小不对：{entry.get('name', '')}")
        slots[slot].update({"kind": None, "packed": None, "logical": data,
                            "name": cname, "source": entry.get("source", "Nova"),
                            "origin": entry.get("source", "Nova"),
                            "origin_project": "Nova / G85",
                            "category": entry.get("category") or "uncategorized",
                            "flags": int(entry.get("flags", 7))})
    elif entry.get("kind") == "card":
        path = entry.get("path", "")
        data = open(path, "rb").read() if path and os.path.isfile(path) else b""
        if len(data) != TABLE_BYTES:
            raise ValueError(f"卡上 LUT 文件缺失或大小不对：{entry.get('name', '')}")
        slots[slot].update({"kind": None, "packed": data, "logical": None,
                            "name": cname, "source": entry.get("source", "卡上"),
                            "origin": entry.get("origin", ""),
                            "origin_project": entry.get("origin_project") or source_project(entry),
                            "category": entry.get("category") or "uncategorized",
                            "flags": int(entry.get("flags", 7))})
    else:
        raise ValueError("unknown library entry kind")
    m = meta_for_entry({**entry, "category": slots[slot].get("category", "uncategorized")})
    slots[slot].update({"style": m["style"], "family": m["family"],
                        "variant": m["variant"], "desc": m["desc"]})
    return slots


def sync_card_library(root: str, pack: dict, entries: list[dict],
                      source_label: str = "卡上") -> list[dict]:
    """Make the 'current 24 slots' library entries mirror the given slots.

    The packed tables are copied into the local library as small .bin files so
    the entries keep working after the card is removed. Existing non-current
    entries (builtins, imported .cube) are preserved.
    """
    out = [e for e in entries if e.get("kind") != "card"]
    d = library_dir()
    os.makedirs(d, exist_ok=True)
    for s in pack.get("slots", []):
        packed = s.get("packed")
        if packed is None:
            try:
                packed = _pack_one(s)
            except Exception:
                continue
        if packed is None or len(packed) != TABLE_BYTES:
            continue
        h = hashlib.sha256(bytes(packed)).hexdigest()[:12]
        dst = os.path.join(d, f"card_{h}.bin")
        if not os.path.isfile(dst) or os.path.getsize(dst) != TABLE_BYTES:
            tmp = dst + ".NEW"
            with open(tmp, "wb") as f:
                f.write(bytes(packed))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, dst)
        slot = int(s.get("slot", 0))
        origin = s.get("source", "")
        proj = s.get("origin_project")
        if not proj or proj == "—":
            proj = source_project({"kind": "card", "origin": origin, "source": source_label})
        e = {
            "id": f"card-{slot}-{h}",
            "name": s.get("name") or FIXED_NAMES[slot],
            "kind": "card",
            "slot": slot,
            "path": dst,
            "packed_sha": h,
            "category": s.get("category") or FIXED_CATEGORIES[slot],
            "style": s.get("style"),
            "family": s.get("family"),
            "variant": s.get("variant", "base"),
            "desc": s.get("desc"),
            "flags": int(s.get("flags", 7)),
            "source": source_label,
            "origin": origin,
            "origin_project": proj,
        }
        out.append({**e, **meta_for_entry(e)})
    save_library(out)
    return out

