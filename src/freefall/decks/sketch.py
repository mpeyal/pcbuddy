"""A slide taken apart for the live page: its design as one picture (SVG), and its
texts with their place and look, so that they can be typed one by one.

Only a view for the seconds the finished file is not there yet: charts are drawn
simply, and what cannot be drawn is left out."""

from __future__ import annotations

import colorsys
import math
from html import escape

from lxml import etree
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml.ns import qn

A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
C = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"
POINT = 12700
MOST_TEXTS = 24  # more would take longer to type than the slide is new
_ALIGN = {"ctr": "c", "r": "r"}
_ANCHOR = {"ctr": "m", "b": "b"}


class Sketch:
    def __init__(self, prs, slide, number: int = 1):
        self.number = number
        self.w, self.h = prs.slide_width / POINT, prs.slide_height / POINT
        master = slide.slide_layout.slide_master
        theme = etree.fromstring(master.part.part_related_by(RT.THEME).blob)
        self.scheme = {c.tag[len(A) :]: c[0].get("val") or c[0].get("lastClr") for c in theme.find(f".//{A}clrScheme")}
        self.map = dict(master._element.find(qn("p:clrMap")).attrib)
        self.head, self.plain = (theme.find(f".//{A}{k}/{A}latin").get("typeface") for k in ("majorFont", "minorFont"))
        self.rows: list[str] = []
        self.items: list[dict] = []
        self.layout, self.part = slide.slide_layout, slide.part
        self._background(slide)
        if slide._element.get("showMasterSp") != "0":
            for sp in self.layout._element.cSld.spTree:
                if sp.find(".//" + qn("p:ph")) is None:
                    self._draw(sp, still=True)
        for sp in slide.shapes._spTree:
            name = sp.find(".//" + qn("p:cNvPr"))
            self._draw(sp, still=name is not None and (name.get("name") or "").startswith("Number "))
        for item in self.items[MOST_TEXTS:]:
            self._write(item)
        self.items = self.items[:MOST_TEXTS]

    @property
    def svg(self) -> str:
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w * 2:g}" height="{self.h * 2:g}" viewBox="0 0 {self.w:g} {self.h:g}">'
            + "".join(self.rows)
            + "</svg>"
        )

    # Colours.

    def color(self, fill) -> tuple[str, float] | None:
        """(RRGGBB, opacity) of a solidFill."""
        if fill is None or not len(fill):
            return None
        c, value = fill[0], fill[0].get("val")
        if c.tag == A + "schemeClr":
            value = self.scheme.get(self.map.get(value, value), "000000")
        h, l, s = colorsys.rgb_to_hls(*(int(value[i : i + 2], 16) / 255 for i in (0, 2, 4)))  # noqa: E741
        see = 1.0
        for m in c:
            x = int(m.get("val")) / 1e5
            if m.tag == A + "lumMod":
                l *= x  # noqa: E741
            elif m.tag == A + "lumOff":
                l += x  # noqa: E741
            elif m.tag == A + "alpha":
                see = x
        return "".join(f"{round(v * 255):02X}" for v in colorsys.hls_to_rgb(h, min(1.0, max(0.0, l)), s)), see

    def _background(self, slide) -> None:
        for part in (slide, self.layout, self.layout.slide_master):
            fill = part._element.cSld.find(f"{qn('p:bg')}/{qn('p:bgPr')}/{qn('a:solidFill')}")
            if fill is not None:
                break
        rgb = self.color(fill)[0] if fill is not None else self.scheme[self.map["bg1"]]
        self.rows.append(f'<rect width="{self.w:g}" height="{self.h:g}" fill="#{rgb}"/>')

    # Shapes.

    def _draw(self, el, still: bool = False) -> None:
        if el.tag == qn("p:grpSp"):
            for child in el:
                self._draw(child, still)
        elif el.tag in (qn("p:sp"), qn("p:cxnSp")):
            self._shape(el, still)
        elif el.tag == qn("p:graphicFrame"):
            place = self._place(el.find(qn("p:xfrm")))
            if (table := el.find(".//" + qn("a:tbl"))) is not None:
                self._table(table, *place)
            elif (chart := el.find(f".//{C}chart")) is not None:
                self._chart(chart.get(qn("r:id")), *place)

    @staticmethod
    def _place(xfrm) -> tuple[float, float, float, float]:
        off, ext = xfrm.find(qn("a:off")), xfrm.find(qn("a:ext"))
        if off is None:
            off, ext = xfrm[0], xfrm[1]
        return tuple(int(e.get(k)) / POINT for e, k in ((off, "x"), (off, "y"), (ext, "cx"), (ext, "cy")))

    def _holder(self, el):
        """The layout's placeholder that this one follows."""
        ph = el.find(".//" + qn("p:ph"))
        if ph is None:
            return None
        return next((p._element for p in self.layout.placeholders if str(p.placeholder_format.idx) == ph.get("idx", "0")), None)

    def _shape(self, el, still: bool) -> None:
        props, holder = el.find(qn("p:spPr")), self._holder(el)
        xfrm = props.find(qn("a:xfrm"))
        if xfrm is None and holder is not None:
            xfrm = holder.find(qn("p:spPr")).find(qn("a:xfrm"))
        if xfrm is None:
            return
        x, y, w, h = self._place(xfrm)
        fill, line = self.color(props.find(qn("a:solidFill"))), props.find(qn("a:ln"))
        stroke = self.color(line.find(qn("a:solidFill"))) if line is not None else None
        if fill or stroke:
            look = f'fill="#{fill[0]}"' + (f' fill-opacity="{fill[1]:.2f}"' if fill[1] < 1 else "") if fill else 'fill="none"'
            if stroke:
                look += f' stroke="#{stroke[0]}" stroke-width="{int(line.get("w", 9525)) / POINT:.2f}" stroke-linecap="round" stroke-linejoin="round"'
                look += f' stroke-opacity="{stroke[1]:.2f}"' if stroke[1] < 1 else ""
            if turn := int(xfrm.get("rot", 0)) / 60000:
                look += f' transform="rotate({turn:g} {x + w / 2:.2f} {y + h / 2:.2f})"'
            self.rows.append(self._outline(el, props, x, y, w, h) + look + "/>")
        body = el.find(qn("p:txBody"))
        if body is not None and "".join(body.itertext()).strip():
            self._text(body, x, y, w, h, holder, still)

    def _outline(self, el, props, x, y, w, h) -> str:
        """The start of the SVG element for this shape."""
        own, preset = props.find(qn("a:custGeom")), props.find(qn("a:prstGeom"))
        if own is not None:
            d = []
            for path in own.iter(qn("a:path")):
                kx, ky = w / int(path.get("w")), h / int(path.get("h"))
                for step in path:
                    k = {"moveTo": "M", "lnTo": "L", "cubicBezTo": "C", "close": "Z"}.get(step.tag[len(A) :])
                    if k:
                        d.append(k + " ".join(f"{x + int(p.get('x')) * kx:.2f} {y + int(p.get('y')) * ky:.2f}" for p in step))
            return f'<path d="{"".join(d)}" '
        kind = preset.get("prst") if preset is not None else "rect"
        guide = preset.find(f".//{A}gd") if preset is not None else None
        side, given = min(w, h), int(guide.get("fmla").split()[1]) / 1e5 if guide is not None else None
        if el.tag == qn("p:cxnSp") or kind == "line":
            return f'<path d="M{x:.2f} {y:.2f}L{x + w:.2f} {y + h:.2f}" '
        if kind == "ellipse":
            return f'<ellipse cx="{x + w / 2:.2f}" cy="{y + h / 2:.2f}" rx="{w / 2:.2f}" ry="{h / 2:.2f}" '
        if kind == "teardrop":
            r = f"A{w / 2:.2f} {h / 2:.2f} 0 0 1 "
            return f'<path d="M{x:.2f} {y + h / 2:.2f}{r}{x + w / 2:.2f} {y:.2f}H{x + w:.2f}V{y + h / 2:.2f}{r}{x + w / 2:.2f} {y + h:.2f}{r}{x:.2f} {y + h / 2:.2f}Z" '
        q = side * (given if given is not None else 0.5)
        points = {
            "diamond": ((w / 2, 0), (w, h / 2), (w / 2, h), (0, h / 2)),
            "hexagon": ((side * 0.25, 0), (w - side * 0.25, 0), (w, h / 2), (w - side * 0.25, h), (side * 0.25, h), (0, h / 2)),
            "chevron": ((0, 0), (w - q, 0), (w, h / 2), (w - q, h), (0, h), (q, h / 2)),
            "homePlate": ((0, 0), (w - q, 0), (w, h / 2), (w - q, h), (0, h)),
        }.get(kind)
        if points:
            return '<polygon points="' + " ".join(f"{x + a:.2f},{y + b:.2f}" for a, b in points) + '" '
        round_ = side * (given if given is not None else 0.1667) if kind == "roundRect" else 0
        return f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" rx="{round_:.2f}" '

    # Texts.

    def _text(self, body, x, y, w, h, holder=None, still: bool = False, cell=None) -> None:
        box = cell if cell is not None else body.find(qn("a:bodyPr"))
        names = ("marL", "marT", "marR", "marB") if cell is not None else ("lIns", "tIns", "rIns", "bIns")
        base, rule = None, box
        if holder is not None:
            under = holder.find(qn("p:txBody"))
            base, rule = under.find(".//" + qn("a:defRPr")), under.find(qn("a:bodyPr"))
        inset = [int(box.get(k) or rule.get(k) or z) / POINT for k, z in zip(names, (91440, 45720, 91440, 45720))]
        lines = ["".join(t.text or "" for t in p.iter(qn("a:t"))) for p in body.iter(qn("a:p"))]
        if body.find(".//" + qn("a:fld")) is not None:
            lines = [str(self.number)]
        run = next((r for r in body.iter(qn("a:r"), qn("a:fld")) if r.findtext(qn("a:t"))), None)
        look = run.find(qn("a:rPr")) if run is not None else None
        get = lambda k, z: (look.get(k) if look is not None else None) or (base.get(k) if base is not None else None) or z  # noqa: E731
        color = self.color(look.find(qn("a:solidFill")) if look is not None else None) or self.color(base.find(qn("a:solidFill")) if base is not None else None)
        first = body.find(f"{qn('a:p')}/{qn('a:pPr')}")
        gap = body.find(f".//{A}spcBef/{A}spcPts")
        ph = holder.find(".//" + qn("p:ph")) if holder is not None else None
        head = (look is not None and look.find(qn("a:latin")) is not None) or (ph is not None and ph.get("type") in ("title", "ctrTitle"))
        item = {
            "x": round(x + inset[0], 2),
            "y": round(y + inset[1], 2),
            "w": round(w - inset[0] - inset[2], 2),
            "h": round(h - inset[1] - inset[3], 2),
            "text": "\n".join(lines).strip("\n"),
            "size": int(get("sz", "1800")) / 100,
            "color": color[0] if color else self.scheme[self.map["tx1"]],
            "bold": get("b", "0") == "1",
            "italic": get("i", "0") == "1",
            "font": self.head if head and self.head != self.plain else "",
            "align": _ALIGN.get(first.get("algn") if first is not None else None, ""),
            "anchor": _ANCHOR.get(box.get("anchor") or rule.get("anchor"), ""),
            "space": int(get("spc", "0")) / 100,
            "gap": int(gap.get("val")) / 100 if gap is not None else 0,
        }
        item = {k: v for k, v in item.items() if v or k in ("x", "y", "w", "h")}
        if still or run is None or run.tag == qn("a:fld"):
            self._write(item)
        else:
            self.items.append(item)

    def _write(self, t: dict) -> None:
        """A short text as part of the design."""
        size = t["size"]
        if "\n" in t["text"] or len(t["text"]) * size * 0.45 > t["w"]:
            return
        x = {"c": t["x"] + t["w"] / 2, "r": t["x"] + t["w"]}.get(t.get("align"), t["x"])
        y = {"m": t["y"] + t["h"] / 2 + size * 0.35, "b": t["y"] + t["h"] - size * 0.25}.get(t.get("anchor"), t["y"] + size * 0.95)
        self._label(x, y, t["text"], size, t["color"], t.get("align", ""), t.get("bold", False))

    def _label(self, x, y, text, size, color, align="", bold=False) -> None:
        at = {"c": "middle", "r": "end"}.get(align, "start")
        self.rows.append(
            f'<text x="{x:.2f}" y="{y:.2f}" font-family="{escape(self.plain)}, Helvetica, sans-serif" font-size="{size:g}" fill="#{color}" text-anchor="{at}"'
            f'{" font-weight=" + chr(34) + "bold" + chr(34) if bold else ""}>{escape(text)}</text>'
        )

    def _table(self, table, x, y, w, h) -> None:
        widths = [int(c.get("w")) / POINT for c in table.iter(qn("a:gridCol"))]
        top = y
        for row in table.iter(qn("a:tr")):
            tall, left = int(row.get("h")) / POINT, x
            for wide, cell in zip(widths, row.iter(qn("a:tc"))):
                props, body = cell.find(qn("a:tcPr")), cell.find(qn("a:txBody"))
                if fill := self.color(props.find(qn("a:solidFill")) if props is not None else None):
                    self.rows.append(f'<rect x="{left:.2f}" y="{top:.2f}" width="{wide + 0.3:.2f}" height="{tall + 0.3:.2f}" fill="#{fill[0]}"/>')
                if props is not None and "".join(body.itertext()).strip():
                    self._text(body, left, top, wide, tall, cell=props)
                left += wide
            top += tall

    # Charts: the same numbers and colours, in a simple drawing.

    def _chart(self, rel: str, x, y, w, h) -> None:
        part = self.part.related_part(rel)
        plot = next((p for p in part._element.iter(*(C + k + "Chart" for k in ("bar", "line", "area", "pie", "doughnut")))), None)
        if plot is None:
            return
        kind, ink = plot.tag[len(C) : -5], self.scheme[self.map["tx1"]]
        rows, labels = [], []
        for n, ser in enumerate(plot.iter(C + "ser")):
            points = {int(p.get("idx")): float(p.findtext(C + "v")) for p in ser.iterfind(f"{C}val//{C}pt")}
            labels = labels or [p.findtext(C + "v") for p in ser.iterfind(f"{C}cat//{C}pt")]
            own = {int(d.find(C + "idx").get("val")): self._ink(d) for d in ser.iterfind(C + "dPt")}
            rows.append((points, self._ink(ser) or self.scheme[f"accent{1 + n % 6}"], own))
        count = len(labels)
        if not count or not rows:
            return
        if kind in ("pie", "doughnut"):
            points, _, own = rows[0]
            whole, at = sum(max(0, v) for v in points.values()) or 1, -math.pi / 2
            r, cx, cy = min(w, h) * 0.38, x + w / 2, y + h * 0.45
            for i in range(count):
                step = 2 * math.pi * max(0, points.get(i, 0)) / whole
                a, b, at = at, at + min(step, 2 * math.pi - 0.001), at + step
                (ax, ay), (bx, by) = ((cx + r * math.cos(t), cy + r * math.sin(t)) for t in (a, b))
                self.rows.append(f'<path d="M{cx:.2f} {cy:.2f}L{ax:.2f} {ay:.2f}A{r:.2f} {r:.2f} 0 {int(step > math.pi)} 1 {bx:.2f} {by:.2f}Z" fill="#{own.get(i) or self.scheme[f"accent{1 + i % 6}"]}"/>')
            return
        values = [v for points, _, _ in rows for v in points.values()]
        low, high = min(0, *values), max(0, *values)
        span = (high - low) or 1
        across = kind == "bar" and plot.find(C + "barDir").get("val") == "bar"
        x, y, w, h = (x + w * 0.24, y + 6, w * 0.68, h - 12) if across else (x + 14, y + 22, w - 28, h - 48)
        step = (h if across else w) / count
        for i, label in enumerate(labels):
            if across:
                self._label(x - 8, y + step * (i + 0.5) + 4, label[:28], 12, ink, "r")
            else:
                self._label(x + step * (i + 0.5), y + h + 17, label[: max(4, int(step / 6))], 12, ink, "c")
        for n, (points, color, own) in enumerate(rows):
            if kind in ("line", "area"):
                spots = [(x + step * (i + 0.5), y + h * (high - points[i]) / span) for i in sorted(points)]
                d = "L".join(f"{a:.2f} {b:.2f}" for a, b in spots)
                if kind == "area":
                    self.rows.append(f'<path d="M{spots[0][0]:.2f} {y + h:.2f}L{d}L{spots[-1][0]:.2f} {y + h:.2f}Z" fill="#{color}"/>')
                else:
                    self.rows.append(f'<path d="M{d}" fill="none" stroke="#{color}" stroke-width="3.25" stroke-linejoin="round"/>')
                    self.rows += [f'<circle cx="{a:.2f}" cy="{b:.2f}" r="4.5" fill="#{color}"/>' for a, b in spots]
                continue
            thick = step * 0.62 / len(rows)
            for i, v in points.items():
                at, size, zero = step * (i + 0.19) + n * thick, abs(v) / span, (0 - low) / span
                if across:
                    self.rows.append(f'<rect x="{x + w * (zero - (size if v < 0 else 0)):.2f}" y="{y + at:.2f}" width="{w * size:.2f}" height="{thick:.2f}" fill="#{own.get(i) or color}"/>')
                else:
                    self.rows.append(f'<rect x="{x + at:.2f}" y="{y + h * (1 - zero - (size if v > 0 else 0)):.2f}" width="{thick:.2f}" height="{h * size:.2f}" fill="#{own.get(i) or color}"/>')

    def _ink(self, el) -> str | None:
        props = el.find(C + "spPr")
        if props is None:
            return None
        fill = props.find(qn("a:solidFill"))
        if fill is None and (line := props.find(qn("a:ln"))) is not None:
            fill = line.find(qn("a:solidFill"))
        return (self.color(fill) or (None,))[0]


def hands(items: list[dict], count: int) -> None:
    """Share the texts: the first cursor has the heading, the others a part of the slide each."""
    if not items:
        return
    top = max(items[:2], key=lambda t: t.get("size", 0))
    mine = [t for t in items if t is top or t["y"] + t["h"] <= top["y"] + 1]
    rest = sorted((t for t in items if not any(t is m for m in mine)), key=lambda t: (round((t["x"] + t["w"] / 2) / 60), t["y"]))
    if len({round((t["x"] + t["w"] / 2) / 60) for t in rest}) < 2:
        rest.sort(key=lambda t: t["y"])
    for t in mine:
        t["helper"] = 0
    for k, t in enumerate(rest):
        t["helper"] = 1 + k * (count - 1) // len(rest)
    items.sort(key=lambda t: (t["helper"], t["y"]))
