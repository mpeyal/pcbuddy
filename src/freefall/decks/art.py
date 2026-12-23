"""Small pictures the model draws: a safe part of SVG, as shapes PowerPoint can edit.

A drawing is a few SVG elements on a 100 x 100 sheet. Each becomes one freeform.
Everything is reduced to moves, lines and curves with bounded, finite numbers;
text, links, images, styles and scripts are never read."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from lxml import etree

SHEET = 100.0
EDGE = 8.0  # how far a drawing may reach over its sheet
MOST_TEXT, MOST_SHAPES, MOST_STEPS = 6000, 40, 400
_NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_TOKEN = re.compile(rf"([MmLlHhVvCcSsQqTtAaZz])|({_NUM})")
_ARC = re.compile(rf"\s*,?\s*({_NUM})\s*,?\s*({_NUM})\s*,?\s*({_NUM})\s*,?\s*([01])\s*,?\s*([01])\s*,?\s*({_NUM})\s*,?\s*({_NUM})")
_NAMES = {"white": "FFFFFF", "black": "1F1F1F", "gray": "808080", "grey": "808080", "red": "D9483B", "green": "3F9B5F", "blue": "3A78C9",
          "yellow": "F5C542", "orange": "F28C38", "brown": "7A4B2A", "pink": "F29BB2", "purple": "7E57C2"}  # fmt: skip
_KAPPA = 0.5522847498
Point = tuple[float, float]


@dataclass
class Shape:
    steps: list[tuple[str, list[Point]]]  # M, L, C (three points) and Z
    fill: str | None  # RRGGBB, or a1 to a6 for the deck's colours
    line: str | None
    weight: float  # on the sheet
    opacity: float

    def box(self) -> tuple[float, float, float, float]:
        xs, ys = zip(*[p for _, pts in self.steps for p in pts])
        return min(xs), min(ys), max(xs), max(ys)


def _color(v: str | None) -> str | None:
    v = (v or "").strip().lower()
    if re.fullmatch(r"#[0-9a-f]{6}", v):
        return v[1:].upper()
    if re.fullmatch(r"#[0-9a-f]{3}", v):
        return "".join(c * 2 for c in v[1:]).upper()
    return v if re.fullmatch(r"a[1-6]", v) else _NAMES.get(v)


def _float(v, default: float = 0.0) -> float:
    m = re.match(rf"\s*({_NUM})", v or "")
    n = float(m[1]) if m else default
    return n if math.isfinite(n) and abs(n) < 1e4 else default


def _arc(a: Point, rx, ry, turn, large, sweep, b: Point) -> list[tuple[str, list[Point]]]:
    """An SVG arc as curves (SVG 1.1, appendix F.6)."""
    rx, ry = abs(rx), abs(ry)
    if a == b:
        return []
    if rx < 1e-6 or ry < 1e-6:
        return [("L", [b])]
    t = math.radians(turn)
    c, s = math.cos(t), math.sin(t)
    dx, dy = (a[0] - b[0]) / 2, (a[1] - b[1]) / 2
    x, y = c * dx + s * dy, -s * dx + c * dy
    big = (x / rx) ** 2 + (y / ry) ** 2
    if big > 1:
        rx, ry = rx * math.sqrt(big), ry * math.sqrt(big)
    den = (rx * y) ** 2 + (ry * x) ** 2
    k = math.sqrt(max(0.0, ((rx * ry) ** 2 - den) / den)) * (-1 if large == sweep else 1)
    cx, cy = k * rx * y / ry, -k * ry * x / rx
    mx, my = c * cx - s * cy + (a[0] + b[0]) / 2, s * cx + c * cy + (a[1] + b[1]) / 2
    start = math.atan2((y - cy) / ry, (x - cx) / rx)
    span = math.atan2((-y - cy) / ry, (-x - cx) / rx) - start
    if sweep and span < 0:
        span += 2 * math.pi
    elif not sweep and span > 0:
        span -= 2 * math.pi
    n = max(1, math.ceil(abs(span) / (math.pi / 2) - 1e-9))
    d = span / n
    h = 4 / 3 * math.tan(d / 4)
    put = lambda u, v: (mx + c * rx * u - s * ry * v, my + s * rx * u + c * ry * v)  # noqa: E731
    out = []
    for i in range(n):
        p, q = start + i * d, start + (i + 1) * d
        out.append(("C", [put(math.cos(p) - h * math.sin(p), math.sin(p) + h * math.cos(p)),
                          put(math.cos(q) + h * math.sin(q), math.sin(q) - h * math.cos(q)), put(math.cos(q), math.sin(q))]))  # fmt: skip
    out[-1][1][2] = b
    return out


def _path(d: str) -> list[tuple[str, list[Point]]]:
    """Path data with absolute points. Stops at the first thing it cannot read."""
    out: list[tuple[str, list[Point]]] = []
    at = start = (0.0, 0.0)
    ctrl: tuple[str, Point] | None = None  # for S and T
    i, cmd, closed = 0, "", False
    need = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2}

    def token():
        m = re.compile(r"[\s,]*").match(d, i)
        return _TOKEN.match(d, m.end())

    while len(out) < MOST_STEPS and (m := token()):
        if m[1]:
            cmd, i = m[1], m.end()
            if cmd in "Zz":
                if out and out[-1][0] != "Z":
                    out.append(("Z", []))
                at, ctrl, closed = start, None, True
                continue
        elif not cmd or cmd in "Zz":
            break
        up, rel = cmd.upper(), cmd.islower()
        if up == "A":
            m = _ARC.match(d, i)
            if not m:
                break
            i = m.end()
            v = [float(x) for x in m.groups()]
        else:
            v = []
            while len(v) < need[up] and (m := token()) and m[2]:
                v.append(float(m[2]))
                i = m.end()
            if len(v) < need[up]:
                break
        if not all(math.isfinite(x) and abs(x) < 1e4 for x in v):
            break
        ox, oy = at if rel else (0.0, 0.0)
        if up == "M":
            at = start = (v[0] + ox, v[1] + oy)
            out.append(("M", [at]))
            cmd, ctrl, closed = "l" if rel else "L", None, False
            continue
        if closed or not out:  # PowerPoint draws nothing when a line follows a closed part
            out.append(("M", [at]))
            closed = False
        was, ctrl = ctrl, None
        if up == "A":
            end = (v[5] + ox, v[6] + oy)
            out += _arc(at, v[0], v[1], v[2], v[3] == 1, v[4] == 1, end)
        elif up in "LHV":
            end = {"L": lambda: (v[0] + ox, v[1] + oy), "H": lambda: (v[0] + ox, at[1]), "V": lambda: (at[0], v[0] + oy)}[up]()
            out.append(("L", [end]))
        else:
            pts = [(v[k] + ox, v[k + 1] + oy) for k in range(0, len(v), 2)]
            mirror = (2 * at[0] - was[1][0], 2 * at[1] - was[1][1]) if was and was[0] == ("C" if up in "CS" else "Q") else at
            if up == "S":
                pts.insert(0, mirror)
            if up in "CS":
                ctrl = ("C", pts[1])
            else:
                q = mirror if up == "T" else pts[0]
                end, ctrl = pts[-1], ("Q", q)
                pts = [(p[0] + 2 / 3 * (q[0] - p[0]), p[1] + 2 / 3 * (q[1] - p[1])) for p in (at, end)] + [end]
            end = pts[-1]
            out.append(("C", pts))
        at = end
    return out


def _ellipse(cx, cy, rx, ry) -> list[tuple[str, list[Point]]]:
    if rx <= 0 or ry <= 0:
        return []
    kx, ky = rx * _KAPPA, ry * _KAPPA
    return [("M", [(cx + rx, cy)]), ("C", [(cx + rx, cy + ky), (cx + kx, cy + ry), (cx, cy + ry)]),
            ("C", [(cx - kx, cy + ry), (cx - rx, cy + ky), (cx - rx, cy)]), ("C", [(cx - rx, cy - ky), (cx - kx, cy - ry), (cx, cy - ry)]),
            ("C", [(cx + kx, cy - ry), (cx + rx, cy - ky), (cx + rx, cy)]), ("Z", [])]  # fmt: skip


def _rect(x, y, w, h, r) -> list[tuple[str, list[Point]]]:
    if w <= 0 or h <= 0:
        return []
    r = max(0.0, min(r, w / 2, h / 2))
    if not r:
        return _path(f"M{x} {y}h{w}v{h}h{-w}z")
    return _path(f"M{x + r} {y}h{w - 2 * r}a{r} {r} 0 0 1 {r} {r}v{h - 2 * r}a{r} {r} 0 0 1 {-r} {r}h{2 * r - w}a{r} {r} 0 0 1 {-r} {-r}v{2 * r - h}a{r} {r} 0 0 1 {r} {-r}z")


def _steps(tag: str, a) -> list[tuple[str, list[Point]]]:
    n = lambda k, d=0.0: _float(a.get(k), d)  # noqa: E731
    if tag == "path":
        return _path(a.get("d", ""))
    if tag == "circle":
        return _ellipse(n("cx"), n("cy"), n("r"), n("r"))
    if tag == "ellipse":
        return _ellipse(n("cx"), n("cy"), n("rx"), n("ry"))
    if tag == "rect":
        return _rect(n("x"), n("y"), n("width"), n("height"), n("rx", n("ry")))
    if tag == "line":
        return [("M", [(n("x1"), n("y1"))]), ("L", [(n("x2"), n("y2"))])]
    if tag in ("polygon", "polyline"):
        return _path("M" + a.get("points", "") + ("z" if tag == "polygon" else ""))
    return []


Matrix = tuple[float, float, float, float, float, float]


def _times(m: Matrix, n: Matrix) -> Matrix:
    a, b, c, d, e, f = m
    g, h, i, j, k, l = n
    return (a * g + c * h, b * g + d * h, a * i + c * j, b * i + d * j, a * k + c * l + e, b * k + d * l + f)


def _matrix(text: str | None) -> Matrix:
    m: Matrix = (1, 0, 0, 1, 0, 0)
    for name, args in re.findall(r"(\w+)\s*\(([^)]*)\)", text or "")[:6]:
        v = [float(x) for x in re.findall(_NUM, args)]
        if name == "translate" and v:
            m = _times(m, (1, 0, 0, 1, v[0], v[1] if len(v) > 1 else 0))
        elif name == "scale" and v:
            m = _times(m, (v[0], 0, 0, v[1] if len(v) > 1 else v[0], 0, 0))
        elif name == "rotate" and v:
            c, s = math.cos(math.radians(v[0])), math.sin(math.radians(v[0]))
            x, y = (v[1], v[2]) if len(v) > 2 else (0, 0)
            m = _times(m, (c, s, -s, c, x - c * x + s * y, y - s * x - c * y))
        elif name == "matrix" and len(v) == 6:
            m = _times(m, tuple(v))
    return m


def shapes(text) -> list[Shape]:
    """The drawing's shapes, from back to front; empty when there is nothing to draw."""
    if not isinstance(text, str) or not 10 < len(text) <= MOST_TEXT:
        return []
    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=True, load_dtd=False, huge_tree=False)
    try:
        root = etree.fromstring(f"<g>{text}</g>".encode(), parser)
    except (etree.XMLSyntaxError, ValueError):
        return []
    out: list[Shape] = []

    def walk(node, look: dict, m: Matrix, depth: int) -> None:
        for el in node:
            if not isinstance(el.tag, str) or len(out) >= MOST_SHAPES:
                continue
            tag = el.tag.rsplit("}", 1)[-1]
            own = {**look, **{k: el.get(k) for k in ("fill", "stroke", "stroke-width") if el.get(k)}}
            see = max(0.0, min(1.0, _float(el.get("opacity"), 1.0) * _float(el.get("fill-opacity"), 1.0)))
            own["opacity"] = look["opacity"] * see
            here = _times(m, _matrix(el.get("transform")))
            if tag in ("g", "svg") and depth < 5:
                walk(el, own, here, depth + 1)
                continue
            steps = _steps(tag, el.attrib)
            a, b, c, d, e, f = here
            put = lambda p: tuple(max(-EDGE, min(SHEET + EDGE, v)) for v in (a * p[0] + c * p[1] + e, b * p[0] + d * p[1] + f))  # noqa: E731, B023
            steps = [(k, [put(p) for p in pts]) for k, pts in steps]
            if sum(len(pts) for _, pts in steps) < 2:
                continue
            line = _color(own.get("stroke"))
            fill = _color(own.get("fill"))
            if fill is None and own.get("fill", "").strip().lower() != "none" and not line:
                fill = "a1"  # a colour we do not know: one of the deck's
            if tag in ("line", "polyline") and line:
                fill = None
            if (fill or line) and own["opacity"] > 0.02:
                weight = _float(own.get("stroke-width"), 1.0) * math.sqrt(abs(a * d - b * c))
                out.append(Shape(steps, fill, line, max(0.2, min(20.0, weight)), own["opacity"]))

    walk(root, {"opacity": 1.0}, (1, 0, 0, 1, 0, 0), 0)
    if out:  # nothing but specks is no drawing
        boxes = [s.box() for s in out]
        if max(b[2] for b in boxes) - min(b[0] for b in boxes) < 15 or max(b[3] for b in boxes) - min(b[1] for b in boxes) < 15:
            return []
    return out


def clean(text) -> str:
    """The drawing as kept in the deck's description, or "" when it draws nothing."""
    return " ".join(text.split()) if shapes(text) else ""


def svg(text: str, colors: tuple[str, ...]) -> str:
    """The drawing as a picture file, made from its shapes only. colors: what a1 to a6 are."""
    rows = []
    for s in shapes(text):
        rgb = lambda c: "none" if c is None else "#" + (colors[int(c[1]) - 1] if len(c) == 2 else c)  # noqa: E731
        d = "".join(k + " ".join(f"{x:.2f} {y:.2f}" for x, y in pts) for k, pts in s.steps)
        see = f' opacity="{s.opacity:.2f}"' if s.opacity < 0.98 else ""
        rows.append(f'<path d="{d}" fill="{rgb(s.fill)}" stroke="{rgb(s.line)}" stroke-width="{s.weight:.2f}" stroke-linecap="round" stroke-linejoin="round"{see}/>')
    side = SHEET + 2 * EDGE
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="600" height="600" viewBox="{-EDGE:g} {-EDGE:g} {side:g} {side:g}">{"".join(rows)}</svg>'
