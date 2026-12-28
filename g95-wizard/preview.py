"""Built-in LUT preview images + apply helpers for the desktop LUT browser."""
from __future__ import annotations

import hashlib
import os
import threading
from collections import OrderedDict

import numpy as np
from PIL import Image, ImageFilter

import core
import cube as CB
import luts

IMAGES = [
    ("portrait_beach", "人像", "portrait_beach.jpg"),
    ("landscape_snow", "风光", "landscape_snow.jpg"),
    ("city_street", "城市", "city_street.jpg"),
    ("architecture_temple", "建筑", "architecture_temple.jpg"),
]
IMAGE_LABELS = {k: label for k, label, _f in IMAGES}
IMAGE_FILES = {k: f for k, _label, f in IMAGES}

_CACHE: "OrderedDict[tuple, Image.Image]" = OrderedDict()
_CACHE_MAX = 18
_LOCK = threading.Lock()
_CUBE_CACHE: dict[str, tuple] = {}
_TABLE_CACHE: dict[str, bytes] = {}
_LUT_CACHE: "OrderedDict[tuple, ImageFilter.Color3DLUT]" = OrderedDict()
_LUT_CACHE_MAX = 32
_HAS_COLOR3D = hasattr(ImageFilter, "Color3DLUT")


def _image_path(key: str) -> str:
    return core.asset(os.path.join("preview", IMAGE_FILES[key]))


def load_source(key: str, max_w: int = 760) -> Image.Image:
    im = Image.open(_image_path(key)).convert("RGB")
    if im.width > max_w:
        h = round(im.height * max_w / im.width)
        im = im.resize((max_w, h), Image.LANCZOS)
    return im


def _logical_to_table(logical: bytes) -> np.ndarray:
    return np.frombuffer(logical, dtype=np.uint8).reshape(9, 9, 9, 3)


def _entry_table(entry: dict) -> np.ndarray | None:
    """Return a 9x9x9 (6-bit Y/Cb/Cr) table for Nova/card/builtin entries."""
    kind = entry.get("kind")
    packed = entry.get("packed")
    if packed is None and kind == "card":
        p = entry.get("path", "")
        if p and os.path.isfile(p):
            packed = open(p, "rb").read()
    if packed is None and kind == "builtin":
        i = int(entry.get("slot", 0))
        try:
            packed = luts.read_pack(luts.default_pack())["slots"][i]["packed"]
        except Exception:
            packed = None
    if packed is not None:
        h = f"{len(packed)}:{hash(bytes(packed))}"
        with _LOCK:
            if h in _TABLE_CACHE:
                return _logical_to_table(_TABLE_CACHE[h])
        logical = luts.unpack_packed(bytes(packed))
        with _LOCK:
            _TABLE_CACHE[h] = logical
        return _logical_to_table(logical)
    if entry.get("logical") is not None:
        return _logical_to_table(bytes(entry["logical"]))
    if kind == "nova":
        p = entry.get("path", "")
        if p and os.path.isfile(p):
            logical = open(p, "rb").read()
            if len(logical) == 2187:
                return _logical_to_table(logical)
    return None


def _cached_lut(key: tuple, build) -> ImageFilter.Color3DLUT:
    with _LOCK:
        hit = _LUT_CACHE.get(key)
        if hit is not None:
            _LUT_CACHE.move_to_end(key)
            return hit
    lut = build()
    with _LOCK:
        _LUT_CACHE[key] = lut
        while len(_LUT_CACHE) > _LUT_CACHE_MAX:
            _LUT_CACHE.popitem(last=False)
    return lut


def _table_lut(table: np.ndarray) -> ImageFilter.Color3DLUT | None:
    """Convert the camera's 9^3 YCbCr table into one fast RGB 3D LUT.

    Pillow applies a 3D LUT in C; sampling the Nova table once into a 17^3
    RGB lattice turns every later preview switch into a single image.filter().
    """
    if not _HAS_COLOR3D:
        return None
    table = np.ascontiguousarray(table, dtype=np.uint8)
    digest = hashlib.sha256(table.tobytes()).digest()[:12]
    key = ("table", digest, 17)

    def build() -> ImageFilter.Color3DLUT:
        size = 17
        vals = np.linspace(0.0, 1.0, size)
        rr, gg, bb = np.meshgrid(vals, vals, vals, indexing="ij")
        rgb = np.stack((rr, gg, bb), axis=-1).reshape(-1, 3) * 255.0
        out = CB.apply_table_rgb(table, rgb)
        # meshgrid axes are [r][g][b]; Pillow wants [b][g][r].
        out = np.clip(out, 0.0, 255.0).reshape(size, size, size, 3).transpose(2, 1, 0, 3)
        return ImageFilter.Color3DLUT(size, out.astype(np.float32) / 255.0, channels=3)

    return _cached_lut(key, build)


def _cube_lut(path: str) -> ImageFilter.Color3DLUT | None:
    if not _HAS_COLOR3D:
        return None
    st = os.stat(path)
    key = ("cube", os.path.abspath(path), st.st_mtime_ns, st.st_size)

    def build() -> ImageFilter.Color3DLUT:
        _title, cube, dmin, dmax = CB.parse_cube(path)
        n = cube.shape[0]
        standard = bool(np.allclose(dmin, 0.0) and np.allclose(dmax, 1.0))
        if standard:
            table = np.clip(cube, 0.0, 1.0).astype(np.float32)
        else:
            # Pillow assumes a 0..1 input domain.  Re-sample non-standard
            # DOMAIN_MIN/MAX cubes into a regular table first.
            n = min(33, max(2, n))
            vals = np.linspace(0.0, 1.0, n)
            bb, gg, rr = np.meshgrid(vals, vals, vals, indexing="ij")
            pts = np.stack((rr, gg, bb), axis=-1).reshape(-1, 3)
            out = CB.apply_cube_tetrahedral(cube, dmin, dmax, pts)
            table = np.clip(out, 0.0, 1.0).reshape(n, n, n, 3).astype(np.float32)
        return ImageFilter.Color3DLUT(n, table, channels=3)

    return _cached_lut(key, build)


def apply_entry(entry: dict, image: Image.Image) -> Image.Image:
    """Apply one LUT entry to an RGB PIL image. Returns a new image."""
    if entry.get("name") == "未启用" or entry.get("kind") == "unused":
        return image.copy()
    kind = entry.get("kind")
    if kind == "cube":
        p = entry.get("path", "")
        if p and os.path.isfile(p):
            try:
                lut = _cube_lut(p)
                if lut is not None:
                    return image.filter(lut)
            except Exception:
                pass
            with _LOCK:
                cached = _CUBE_CACHE.get(p)
            if cached is None:
                cached = CB.parse_cube(p)
                with _LOCK:
                    _CUBE_CACHE[p] = cached
            _title, cube, dmin, dmax = cached
            rgb = np.asarray(image, dtype=np.float64) / 255.0
            out = CB.apply_cube_tetrahedral(cube, dmin, dmax, rgb)
            return Image.fromarray(np.clip(out * 255.0 + 0.5, 0, 255).astype(np.uint8))
    table = _entry_table(entry)
    if table is not None:
        try:
            lut = _table_lut(table)
            if lut is not None:
                return image.filter(lut)
        except Exception:
            pass
        rgb = np.asarray(image, dtype=np.float64)
        out = CB.apply_table_rgb(table, rgb)
        return Image.fromarray(np.clip(out + 0.5, 0, 255).astype(np.uint8))
    return image.copy()


def render(entry: dict, image_key: str, source: Image.Image | None = None) -> Image.Image:
    """Render with a small LRU cache; safe to call from a worker thread."""
    key = (entry.get("id") or entry.get("path") or entry.get("name"),
           entry.get("kind"), entry.get("source"), image_key)
    with _LOCK:
        hit = _CACHE.get(key)
        if hit is not None:
            _CACHE.move_to_end(key)
            return hit.copy()
    im = source if source is not None else load_source(image_key)
    out = apply_entry(entry, im)
    out.thumbnail((im.width, im.height), Image.LANCZOS)
    with _LOCK:
        _CACHE[key] = out.copy()
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)
    return out
