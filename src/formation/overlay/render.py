"""Pixels for the overlay: cursors, name pills, window halos, the status island.

Everything is drawn with Pillow into RGBA images (shapes supersampled for
smooth edges, text with FreeType) and handed to layered windows. Sizes are in
device pixels: pass the display scale (1.25 at 125%).
"""

from __future__ import annotations

import math
import os
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

FONTS = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
SS = 4  # supersampling for shapes

INK = (10, 26, 63)  # the brand's ink: dark navy
GLASS = (9, 24, 76)  # the island and name tags: deep sky
WHITE = (255, 255, 255)
MUTED = (170, 184, 222)
BRAND = [(255, 75, 31), (255, 196, 37), (255, 124, 198), (255, 255, 255)]  # jumpers A to D
AMBER = (255, 184, 48)
RED = (255, 84, 104)
GREEN = (61, 220, 151)

STATE_ICON = {"done": "check", "fail": "x", "failed": "x", "stopped": "x", "ask": "pause", "wait": "wait", "memory": "bolt"}

# The arrow, tip at (0, 0), in 1x units.
ARROW = [(0.0, 0.0), (0.0, 21.0), (5.4, 16.2), (9.1, 24.6), (12.7, 23.0), (9.1, 14.9), (16.0, 14.9)]


# ----------------------------------------------------------------- basics
def rgb(color: str | tuple[int, int, int]) -> tuple[int, int, int]:
    if isinstance(color, tuple):
        return color[:3]
    c = color.lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def luminance(color: tuple[int, int, int]) -> float:
    def ch(v: int) -> float:
        v = v / 255
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4

    r, g, b = color
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def on_color(color: tuple[int, int, int]) -> tuple[int, int, int]:
    """Text color that reads on a fill: white, or near-black on light fills."""
    return INK if luminance(color) > 0.45 else WHITE


def mix(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(int(round(x + (y - x) * t)) for x, y in zip(a, b))  # type: ignore[return-value]


@lru_cache(maxsize=64)
def font(size: int, weight: str = "Semibold") -> ImageFont.FreeTypeFont:
    size = max(6, int(round(size)))
    optical = "Display" if size >= 20 else "Text"
    try:
        f = ImageFont.truetype(str(FONTS / "SegUIVar.ttf"), size)
        names = [n.decode() if isinstance(n, bytes) else n for n in f.get_variation_names()]
        for want in (f"{weight} {optical}", weight, f"{weight} Text", "Regular"):
            if want in names:
                f.set_variation_by_name(want)
                break
        return f
    except (OSError, ValueError):
        pass
    files = {"Regular": "segoeui.ttf", "Semibold": "seguisb.ttf", "Bold": "segoeuib.ttf"}
    for name in (files.get(weight, "segoeui.ttf"), "segoeui.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(str(FONTS / name), size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size)
    except TypeError:  # Pillow < 10.1
        return ImageFont.load_default()


def text_width(text: str, f: ImageFont.FreeTypeFont) -> float:
    return f.getlength(text) if text else 0.0


def ellipsize(text: str, f: ImageFont.FreeTypeFont, max_w: float) -> str:
    text = " ".join(str(text).split())
    if text_width(text, f) <= max_w:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if text_width(text[:mid].rstrip() + "…", f) <= max_w:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + "…" if lo else "…"


def _ss_canvas(w: float, h: float) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGBA", (max(1, int(math.ceil(w * SS))), max(1, int(math.ceil(h * SS)))), (0, 0, 0, 0))
    return img, ImageDraw.Draw(img)


def _down(img: Image.Image, w: int, h: int) -> Image.Image:
    return img.resize((max(1, w), max(1, h)), Image.LANCZOS)


def shadow_of(img: Image.Image, blur: float, opacity: float, dy: float = 0.0, color=(0, 0, 0)) -> Image.Image:
    """A soft shadow from an image's alpha, same size, shifted down by dy."""
    alpha = img.getchannel("A")
    if dy:
        alpha = ImageChops.offset(alpha, 0, int(round(dy)))
    alpha = alpha.filter(ImageFilter.GaussianBlur(blur)).point(lambda v: int(v * opacity))
    shade = Image.new("RGBA", img.size, color + (0,))
    shade.putalpha(alpha)
    return shade


def glyph(draw: ImageDraw.ImageDraw, name: str, x: float, cy: float, size: float, fill, k: float = SS) -> float:  # noqa: ANN001
    """Draw a small vector icon (check, x, pause, wait, bolt) with its left edge
    at x, centered on cy, on a canvas supersampled by k. Returns its width."""
    u = size
    y = cy - u / 2

    def P(px: float, py: float) -> tuple[float, float]:
        return ((x + px * u) * k, (y + py * u) * k)

    stroke = max(1, int(round(0.15 * u * k)))
    if name == "check":
        draw.line([P(0.12, 0.54), P(0.4, 0.8), P(0.9, 0.24)], fill=fill, width=stroke, joint="curve")
    elif name == "x":
        draw.line([P(0.2, 0.2), P(0.8, 0.8)], fill=fill, width=stroke)
        draw.line([P(0.8, 0.2), P(0.2, 0.8)], fill=fill, width=stroke)
    elif name == "pause":
        r = 0.08 * u * k
        draw.rounded_rectangle([*P(0.2, 0.14), *P(0.42, 0.86)], radius=r, fill=fill)
        draw.rounded_rectangle([*P(0.58, 0.14), *P(0.8, 0.86)], radius=r, fill=fill)
    elif name == "wait":
        draw.ellipse([*P(0.08, 0.08), *P(0.92, 0.92)], outline=fill, width=max(1, int(round(0.12 * u * k))))
        draw.line([P(0.5, 0.25), P(0.5, 0.52), P(0.68, 0.62)], fill=fill, width=max(1, int(round(0.12 * u * k))), joint="curve")
    elif name == "bolt":
        draw.polygon([P(0.6, 0.02), P(0.16, 0.58), P(0.46, 0.58), P(0.38, 0.98), P(0.84, 0.4), P(0.54, 0.4), P(0.64, 0.02)], fill=fill)
    else:
        return 0.0
    return u


# ----------------------------------------------------------------- cursor
def tidy_label(label: str, after_name: bool) -> str:
    """Curly quotes, and lower-case the verb when it follows the name: Scout typing “Tokyo”."""
    text = " ".join(str(label).split())
    out, open_q = [], True
    for ch in text:
        if ch == '"':
            out.append("“" if open_q else "”")
            open_q = not open_q
        else:
            out.append(ch)
    text = "".join(out)
    if after_name and len(text) > 1 and text[0].isupper() and text[1].islower():
        text = text[0].lower() + text[1:]
    elif not after_name and text[:1].islower():
        text = text[0].upper() + text[1:]
    return text


def cursor(color: str, scale: float, name: str = "", label: str = "", state: str = "act", phase: float = 0.0) -> tuple[Image.Image, tuple[int, int]]:
    """The agent's pointer with its name pill (multiplayer-cursor style).

    state: act, think, wait, ask, done, fail. Returns (image, hotspot)."""
    s = scale
    c = rgb(color)
    fill = {"ask": AMBER, "fail": RED}.get(state, c)
    ink = on_color(fill)
    edge = INK if luminance(fill) > 0.55 else WHITE
    soft = ink + ((215,) if ink == WHITE else (185,))
    pad = int(12 * s)
    name_f = font(13 * s, "Semibold")
    label_f = font(13 * s, "Regular")
    icon = STATE_ICON.get(state)
    ph = 27 * s
    gap = 6 * s
    name_txt = ellipsize(name, name_f, 150 * s) if name else ""
    label_txt = tidy_label(label, bool(name_txt)) if label else ""
    dots_w = 24 * s if state == "think" else 0.0
    label_txt = ellipsize(label_txt, label_f, 300 * s - dots_w) if label_txt else ""
    icon_w = 17 * s if icon else 0.0
    parts_w = icon_w + text_width(name_txt, name_f) + text_width(label_txt, label_f) + dots_w
    if name_txt and (label_txt or dots_w):
        parts_w += gap
    pw = parts_w + 2 * 11 * s if (name_txt or label_txt or icon or dots_w) else 0.0

    arrow_w, arrow_h = 16 * s, 25 * s
    px, py = pad + 13 * s, pad + 22 * s  # pill sits under and right of the tip
    w = int(math.ceil(max(pad + arrow_w + pad, px + pw + pad)))
    h = int(math.ceil(max(pad + arrow_h + pad, py + ph + pad)))
    cy = py + ph / 2
    x_icon = px + 10 * s
    x_name = x_icon + icon_w
    x_label = x_name + text_width(name_txt, name_f) + (gap if name_txt else 0)
    x_dots = x_label + text_width(label_txt, label_f) + (5 * s if label_txt else 0)

    big, d = _ss_canvas(w, h)
    k = SS
    if pw:
        d.rounded_rectangle([px * k, py * k, (px + pw) * k, (py + ph) * k], radius=ph * k / 2, fill=fill + (255,), outline=edge + (240,), width=max(1, int(1.5 * s * k)))
        if icon:
            glyph(d, icon, x_icon, cy, 11.5 * s, ink + (255,))
        if dots_w:
            for i in range(3):
                a = 0.3 + 0.7 * max(0.0, math.sin(phase * 2 * math.pi - i * 0.95))
                r = 2.2 * s
                ox = x_dots + 3 * s + i * 7 * s
                d.ellipse([(ox - r) * k, (cy - r) * k, (ox + r) * k, (cy + r) * k], fill=ink + (int(255 * a),))
    pts = [((pad + x * s) * k, (pad + y * s) * k) for x, y in ARROW]
    d.polygon(pts, fill=fill + (255,), outline=edge + (255,), width=max(1, int(round(2.0 * s * k))))
    img = _down(big, w, h)
    dt = ImageDraw.Draw(img)
    if name_txt:
        dt.text((x_name, cy), name_txt, font=name_f, fill=ink + (255,), anchor="lm")
    if label_txt:
        dt.text((x_label, cy), label_txt, font=label_f, fill=soft, anchor="lm")
    out = Image.new("RGBA", img.size, (0, 0, 0, 0))
    out.alpha_composite(shadow_of(img, 3.4 * s, 0.4, dy=1.6 * s))
    out.alpha_composite(img)
    return out, (pad, pad)


def trail_dot(color: str, scale: float) -> Image.Image:
    s = scale
    size = int(math.ceil(12 * s))
    big, d = _ss_canvas(size, size)
    k = SS
    r = 3.0 * s
    c = size / 2
    d.ellipse([(c - r) * k, (c - r) * k, (c + r) * k, (c + r) * k], fill=rgb(color) + (255,), outline=WHITE + (210,), width=max(1, int(0.9 * s * k)))
    return _down(big, size, size)


def ripple_frames(color: str, scale: float, n: int = 14) -> list[Image.Image]:
    s = scale
    size = int(math.ceil(80 * s))
    c = size / 2
    col = rgb(color)
    frames = []
    for i in range(n):
        t = i / (n - 1)
        e = 1 - (1 - t) ** 3
        big, d = _ss_canvas(size, size)
        k = SS
        r = (5 + 30 * e) * s
        width = max(1.0, (3.4 - 2.2 * e) * s)
        a = int(245 * (1 - t) ** 1.3)
        d.ellipse([(c - r) * k, (c - r) * k, (c + r) * k, (c + r) * k], outline=col + (a,), width=max(1, int(width * k)))
        if t < 0.5:
            r2 = (10 - 9 * t) * s
            a2 = int(120 * (1 - t * 2))
            d.ellipse([(c - r2) * k, (c - r2) * k, (c + r2) * k, (c + r2) * k], fill=col + (a2,))
        frames.append(_down(big, size, size))
    return frames


# ------------------------------------------------------------------- halo
def halo(width: int, height: int, color: str, scale: float, strength: float = 1.0) -> tuple[Image.Image, int]:
    """A glowing rounded frame around a width x height window, the glow only
    outside it so the app stays clean. Returns (image, margin)."""
    s = scale
    m = int(round(20 * s))
    w, h = width + 2 * m, height + 2 * m
    col = rgb(color)
    radius = 9 * s
    k = 2
    line_big = Image.new("L", (w * k, h * k), 0)
    ImageDraw.Draw(line_big).rounded_rectangle(
        [(m - 1.2 * s) * k, (m - 1.2 * s) * k, (w - m + 1.2 * s) * k, (h - m + 1.2 * s) * k],
        radius=(radius + 1.2 * s) * k,
        outline=255,
        width=max(2, int(round(2.4 * s * k))),
    )
    line = line_big.resize((w, h), Image.LANCZOS)
    glow_src = Image.new("L", (w, h), 0)
    ImageDraw.Draw(glow_src).rounded_rectangle([m - 3 * s, m - 3 * s, w - m + 3 * s, h - m + 3 * s], radius=radius + 3 * s, outline=255, width=max(2, int(6 * s)))
    glow = glow_src.filter(ImageFilter.GaussianBlur(9 * s)).point(lambda v: int(min(255, v * 1.7 * strength)))
    inside = Image.new("L", (w, h), 255)
    ImageDraw.Draw(inside).rounded_rectangle([m + 1, m + 1, w - m - 1, h - m - 1], radius=radius, fill=0)
    glow = ImageChops.multiply(glow, inside)  # keep the haze off the app itself
    alpha = ImageChops.lighter(glow.point(lambda v: int(v * 0.8)), line)
    img = Image.new("RGBA", (w, h), col + (0,))
    img.putalpha(alpha)
    if luminance(col) > 0.55:
        # A white or sun frame would vanish against white apps: give it a dark hairline outside.
        edge_big = Image.new("L", (w * k, h * k), 0)
        ImageDraw.Draw(edge_big).rounded_rectangle(
            [(m - 3.3 * s) * k, (m - 3.3 * s) * k, (w - m + 3.3 * s) * k, (h - m + 3.3 * s) * k],
            radius=(radius + 3.3 * s) * k,
            outline=255,
            width=max(1, int(round(1.1 * s * k))),
        )
        edge = edge_big.resize((w, h), Image.LANCZOS).point(lambda v: int(v * 0.7))
        dark = Image.new("RGBA", (w, h), INK + (0,))
        dark.putalpha(edge)
        img = Image.alpha_composite(img, dark)
    return img, m


# ------------------------------------------------------------------ badge
def badge(color: str, scale: float, title: str, status: str, state: str = "act") -> Image.Image:
    """The tag on an agent's window: who is flying it and what it is doing."""
    s = scale
    col = rgb(color)
    title_f = font(12.5 * s, "Semibold")
    status_f = font(12.5 * s, "Regular")
    title_txt = ellipsize(title, title_f, 220 * s)
    status_txt = ellipsize(status, status_f, 160 * s)
    icon = STATE_ICON.get(state)
    accent = {"ask": AMBER, "fail": RED, "done": GREEN}.get(state, col)
    h = 28 * s
    dot = 8 * s
    icon_w = 15 * s if icon else 0.0
    inner = dot + 7 * s + text_width(title_txt, title_f) + ((9 * s + icon_w + text_width(status_txt, status_f)) if (status_txt or icon) else 0)
    pad = 12 * s
    w = inner + 2 * 12 * s
    W, H = int(math.ceil(w + 2 * pad)), int(math.ceil(h + 2 * pad))
    cy = pad + h / 2
    x_dot = pad + 12 * s
    x_title = x_dot + dot + 7 * s
    x_icon = x_title + text_width(title_txt, title_f) + 9 * s
    x_status = x_icon + icon_w
    big, d = _ss_canvas(W, H)
    k = SS
    d.rounded_rectangle([pad * k, pad * k, (pad + w) * k, (pad + h) * k], radius=h * k / 2, fill=GLASS + (240,), outline=accent + (255,), width=max(1, int(1.4 * s * k)))
    d.ellipse([x_dot * k, (cy - dot / 2) * k, (x_dot + dot) * k, (cy + dot / 2) * k], fill=col + (255,))
    if icon:
        glyph(d, icon, x_icon, cy, 11 * s, accent + (255,))
    img = _down(big, W, H)
    dt = ImageDraw.Draw(img)
    dt.text((x_title, cy), title_txt, font=title_f, fill=WHITE + (255,), anchor="lm")
    if status_txt:
        dt.text((x_status, cy), status_txt, font=status_f, fill=(accent if state in {"ask", "fail", "done"} else MUTED) + (255,), anchor="lm")
    out = Image.new("RGBA", img.size, (0, 0, 0, 0))
    out.alpha_composite(shadow_of(img, 6 * s, 0.5, dy=2.5 * s))
    out.alpha_composite(img)
    return out


# -------------------------------------------------------------------- HUD
def formation_mark(draw: ImageDraw.ImageDraw, x: float, y: float, size: float, colors: list[tuple[int, int, int]], k: float = 1, phase: float | None = None) -> None:
    """Four dots in a ring on a cobalt disc: the Formation mark (a 4-way star seen from
    below). The dots take the jumpers' colors; with phase, they pulse in turn."""
    cx, cy, R = x + size / 2, y + size / 2, size / 2
    draw.ellipse([(cx - R) * k, (cy - R) * k, (cx + R) * k, (cy + R) * k], fill=(22, 64, 196, 255))
    ring = R * 0.44
    draw.ellipse([(cx - ring) * k, (cy - ring) * k, (cx + ring) * k, (cy + ring) * k], outline=(143, 176, 255, 255), width=max(1, int(R * 0.09 * k)))
    palette = colors[:4] if len(colors) >= 2 else BRAND
    for i, (dx, dy) in enumerate([(0, -1), (1, 0), (0, 1), (-1, 0)]):
        c = palette[i % len(palette)]
        r = R * 0.21
        a = 255
        if phase is not None:
            pulse = max(0.0, math.sin(phase * 2 * math.pi - i * 1.2))
            r *= 0.85 + 0.3 * pulse
            a = int(150 + 105 * pulse)
        px, py = cx + dx * ring, cy + dy * ring
        draw.ellipse([(px - r) * k, (py - r) * k, (px + r) * k, (py + r) * k], fill=c + (a,))


def hud(scale: float, request: str, agents: list[dict], status: str, state: str = "flying", seconds: float | None = None, hint: str = "Esc Esc stops", phase: float | None = None) -> Image.Image:
    """The island at the bottom of the screen: what you asked, who is flying, how long.

    agents: [{"name", "color", "state"}]. state: planning, flying, ask, done, failed, stopped."""
    s = scale
    req_f = font(14.5 * s, "Semibold")
    small = font(12.5 * s, "Regular")
    chip_f = font(12.5 * s, "Semibold")
    width = 600 * s
    pad = 18 * s
    req = ellipsize(f"“{request}”" if request else "Formation", req_f, width - 2 * 18 * s - 30 * s)
    rows_h = 72 * s
    W, H = int(math.ceil(width + 2 * pad)), int(math.ceil(rows_h + 2 * pad))
    accent = {"ask": AMBER, "failed": RED, "stopped": RED, "done": GREEN}.get(state)
    colors = [rgb(a["color"]) for a in agents] or list(BRAND)
    y1, y2 = pad + 25 * s, pad + 51 * s
    x0 = pad + 18 * s

    right = []
    if seconds is not None:
        right.append(f"{seconds:.1f} s")
    if hint and state in {"flying", "planning", "ask"}:
        right.append(hint)
    right_txt = "   ".join(right)
    right_w = text_width(right_txt, small)
    limit = pad + width - 18 * s - right_w - 14 * s

    # layout row 2
    items: list[tuple] = []  # (kind, x, payload)
    x = x0
    if status and (state != "flying" or not agents):
        col = accent or MUTED
        icon = STATE_ICON.get(state)
        if icon:
            items.append(("glyph", x, (icon, col)))
            x += 18 * s
        f = small if state == "planning" else chip_f
        items.append(("text", x, (ellipsize(status, f, limit - x), f, col)))
    else:
        for a in agents:
            name = ellipsize(a.get("name", ""), chip_f, 130 * s)
            st = a.get("state", "act")
            icon = STATE_ICON.get(st)
            need = 14 * s + text_width(name, chip_f) + (17 * s if icon else 0) + 16 * s
            if x + need > limit:
                items.append(("text", x, ("…", chip_f, MUTED)))
                break
            items.append(("dot", x, rgb(a.get("color", "#ffffff"))))
            x += 14 * s
            items.append(("text", x, (name, chip_f, MUTED if st == "wait" else WHITE)))
            x += text_width(name, chip_f) + 5 * s
            if icon:
                items.append(("glyph", x, (icon, {"done": GREEN, "fail": RED, "ask": AMBER}.get(st, MUTED))))
                x += 15 * s
            x += 16 * s

    big, d = _ss_canvas(W, H)
    k = SS
    d.rounded_rectangle([pad * k, pad * k, (pad + width) * k, (pad + rows_h) * k], radius=24 * s * k, fill=GLASS + (246,), outline=(accent + (210,)) if accent else (143, 176, 255, 70), width=max(1, int(1.2 * s * k)))
    formation_mark(d, x0 - 2 * s, y1 - 9 * s, 18 * s, colors, k, phase if state == "planning" else None)
    for kind, ix, payload in items:
        if kind == "dot":
            r = 4 * s
            d.ellipse([ix * k, (y2 - r) * k, (ix + 2 * r) * k, (y2 + r) * k], fill=payload + (255,))
        elif kind == "glyph":
            glyph(d, payload[0], ix, y2, 11.5 * s, payload[1] + (255,))
    img = _down(big, W, H)
    dt = ImageDraw.Draw(img)
    dt.text((x0 + 26 * s, y1), req, font=req_f, fill=WHITE + (255,), anchor="lm")
    for kind, ix, payload in items:
        if kind == "text":
            dt.text((ix, y2), payload[0], font=payload[1], fill=payload[2] + (255,), anchor="lm")
    if right_txt:
        dt.text((pad + width - 18 * s, y2), right_txt, font=small, fill=MUTED + (255,), anchor="rm")
    out = Image.new("RGBA", img.size, (0, 0, 0, 0))
    out.alpha_composite(shadow_of(img, 10 * s, 0.55, dy=4 * s))
    out.alpha_composite(img)
    return out
