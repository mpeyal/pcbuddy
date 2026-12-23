"""A deck description to a real .pptx: theme, layouts, editable shapes, charts."""

from __future__ import annotations

import json
import re
from io import BytesIO
from functools import lru_cache
from pathlib import Path

from lxml import etree
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION, XL_TICK_LABEL_POSITION, XL_TICK_MARK
from pptx.enum.dml import MSO_THEME_COLOR as TC
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml import parse_xml
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

from . import art
from .look import FONTS, PALETTES, Look, width

W, H = 13.333, 7.5
LEFT, WIDE = 0.75, 11.83  # the margin, and the width between both margins
TOP, FLOOR = 2.15, 6.5  # where content starts and ends
NS = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
MOTIFS = {
    "circles": MSO_SHAPE.OVAL,
    "tiles": MSO_SHAPE.ROUNDED_RECTANGLE,
    "hexagons": MSO_SHAPE.HEXAGON,
    "leaves": MSO_SHAPE.TEAR,
    "diamonds": MSO_SHAPE.DIAMOND,
}
TITLE, SECTION, PLAIN = 0, 1, 2  # layouts
PASTEL = ("1/0.82", "2/0.72", "3/0.76", "5/0.8", "4/0.8", "6/0.78")  # plates under drawings
MORPH = (
    '<mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" ' + NS + ">"
    '<mc:Choice xmlns:p159="http://schemas.microsoft.com/office/powerpoint/2015/09/main" Requires="p159">'
    '<p:transition spd="slow" xmlns:p14="http://schemas.microsoft.com/office/powerpoint/2010/main" p14:dur="1200">'
    '<p159:morph option="byObject"/></p:transition></mc:Choice>'
    '<mc:Fallback><p:transition spd="med"><p:fade/></p:transition></mc:Fallback></mc:AlternateContent>'
)


@lru_cache(maxsize=1)
def icons() -> dict[str, str]:
    """Lucide icons (ISC licence) as drawing commands on a 2400 x 2400 sheet."""
    return _sheet()["icons"]


@lru_cache(maxsize=1)
def _sheet() -> dict:
    return json.loads(Path(__file__).with_name("icons.json").read_text())


def icon_for(name) -> str:
    """The icon with this name, else the nearest by its search words."""
    name = name.strip().lower().replace(" ", "-") if isinstance(name, str) else ""
    words = _sheet()["words"]
    for key in (name, *reversed(name.split("-"))):
        if key in icons():
            return key
        if key in words:
            return words[key]
    return "sparkles"


class Builder:
    def __init__(self, deck: dict, waiting: bool = False):
        """waiting: leave the place of a picture that is still being drawn empty."""
        self.deck, self.waiting = deck, waiting
        self.spots: list[dict] = []  # where the pictures of posters are, in points
        self.look = Look(deck["palette"], deck["font"], deck.get("google", False))
        self.motif = MOTIFS[deck["motif"]]
        self.prs = Presentation()
        self.prs.slide_width, self.prs.slide_height = Inches(W), Inches(H)
        self._theme()
        self._layouts()
        self.sections = 0  # section slides so far
        self.before = 0  # slides of the deck that are not in this file
        self.slide = None
        props = self.prs.core_properties
        props.title, props.author, props.comments = deck["title"], "", "Made with Freefall"

    # Theme and layouts: change them once in PowerPoint and every slide follows.

    def _theme(self) -> None:
        part = self.prs.slide_master.part.part_related_by(RT.THEME)
        root = etree.fromstring(part.blob)
        a = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
        names = ("dk1", "lt1", "dk2", "lt2", *(f"accent{i}" for i in range(1, 7)))
        colors = dict(zip(names, self.look.colors))
        colors["hlink"] = colors["folHlink"] = colors["accent1"]
        scheme = root.find(".//a:clrScheme", a)
        scheme.set("name", "Freefall " + self.deck["palette"])
        for name, rgb in colors.items():
            el = scheme.find("a:" + name, a)
            for child in list(el):
                el.remove(child)
            etree.SubElement(el, "{%s}srgbClr" % a["a"]).set("val", rgb)
        for kind, font in zip(("majorFont", "minorFont"), self.look.fonts):
            root.find(f".//a:{kind}/a:latin", a).set("typeface", font)
        root.find(".//a:fontScheme", a).set("name", "Freefall " + self.deck["font"])
        root.set("name", "Freefall")
        part._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)

    def _layouts(self) -> None:
        master = self.prs.slide_master
        if self.look.dark:
            clr = master._element.find(qn("p:clrMap"))
            for key, val in (("bg1", "dk1"), ("tx1", "lt1"), ("bg2", "dk2"), ("tx2", "lt2")):
                clr.set(key, val)
        for sp in list(master.placeholders):
            if sp.placeholder_format.type is not None and sp.placeholder_format.idx in (10, 11, 12):
                sp._element.getparent().remove(sp._element)
        for sp in master.placeholders:
            top, height = (0.86, 1.1) if sp.placeholder_format.idx == 0 else (TOP, FLOOR - TOP)
            sp.left, sp.top, sp.width, sp.height = Inches(LEFT), Inches(top), Inches(WIDE), Inches(height)
        style = master._element.find(qn("p:txStyles")).find(qn("p:titleStyle"))
        level = style.find(qn("a:lvl1pPr"))
        level.set("algn", "l")
        level.find(qn("a:defRPr")).set("sz", "3200")
        level.find(qn("a:defRPr")).set("b", "1" if self.deck["font"] != "business" else "0")
        keep = {0: "Freefall Title", 2: "Freefall Section", 5: "Freefall Content"}
        for i, layout in reversed(list(enumerate(self.prs.slide_layouts))):
            if i not in keep:
                self.prs.slide_layouts.remove(layout)
        for i, (layout, name) in enumerate(zip(self.prs.slide_layouts, keep.values())):
            layout.name = name
            for sp in list(layout.placeholders):
                if sp.placeholder_format.idx in (10, 11, 12):
                    sp._element.getparent().remove(sp._element)
            deep = i != PLAIN
            if deep and not self.look.dark:
                bg = parse_xml(f'<p:bg {NS}><p:bgPr><a:solidFill><a:schemeClr val="tx2"/></a:solidFill><a:effectLst/></p:bgPr></p:bg>')
                layout._element.cSld.insert(0, bg)
            for sp in layout.placeholders:
                head = sp.placeholder_format.idx == 0
                if i == PLAIN:
                    box = (LEFT, 0.86, 10.7, 1.1)
                elif i == TITLE:
                    box = (LEFT, 1.7, 6.7, 2.6) if head else (LEFT, 4.5, 6.3, 1.3)
                else:
                    box = (6.6, 2.0, 5.9, 2.0) if head else (6.6, 4.2, 5.7, 1.6)
                sp.left, sp.top, sp.width, sp.height = (Inches(v) for v in box)
                body = sp.text_frame._txBody
                props = body.find(qn("a:bodyPr"))
                for child in list(props):
                    props.remove(child)
                for k, v in (("lIns", "0"), ("rIns", "0"), ("tIns", "0"), ("bIns", "0"), ("wrap", "square")):
                    props.set(k, v)
                props.set("anchor", "b" if head and deep else "t")
                color = "tx1" if self.look.dark or not deep else "bg1"
                size = {TITLE: 4800, SECTION: 4000, PLAIN: 3200}[i] if head else 2000
                bold = "1" if head and self.deck["font"] != "business" else "0"
                old = body.find(qn("a:lstStyle"))
                new = parse_xml(
                    f'<a:lstStyle {NS}><a:lvl1pPr marL="0" indent="0" algn="l"><a:buNone/><a:defRPr sz="{size}" b="{bold}" cap="none">'
                    f'<a:solidFill><a:schemeClr val="{color}"/></a:solidFill></a:defRPr></a:lvl1pPr></a:lstStyle>'
                )
                body.replace(old, new)
            if i == PLAIN:
                self._footer(layout)

    def _footer(self, layout) -> None:
        """The deck's name and the slide number, once, on the layout."""
        color = '<a:solidFill><a:schemeClr val="tx1"><a:lumMod val="65000"/><a:lumOff val="35000"/></a:schemeClr></a:solidFill>'
        if self.look.dark:
            color = '<a:solidFill><a:schemeClr val="tx1"><a:lumMod val="65000"/></a:schemeClr></a:solidFill>'
        title = self.deck["title"].replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        for n, (x, w, algn, run) in enumerate(
            (
                (LEFT, 8, "l", f'<a:r><a:rPr lang="en-US" sz="1000">{color}</a:rPr><a:t>{title}</a:t></a:r>'),
                (11.58, 1, "r", f'<a:fld id="{{B6F15528-21DE-4FAA-801E-634DDDAF4B2B}}" type="slidenum"><a:rPr lang="en-US" sz="1000">{color}</a:rPr><a:t>‹#›</a:t></a:fld>'),
            )
        ):
            layout.shapes._spTree.append(
                parse_xml(
                    f'<p:sp {NS}><p:nvSpPr><p:cNvPr id="{90 + n}" name="{("Deck name", "Slide number")[n]}"/><p:cNvSpPr txBox="1"/><p:nvPr userDrawn="1"/></p:nvSpPr>'
                    f'<p:spPr><a:xfrm><a:off x="{Inches(x)}" y="{Inches(6.98)}"/><a:ext cx="{Inches(w)}" cy="{Inches(0.25)}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr>'
                    f'<p:txBody><a:bodyPr wrap="square" lIns="0" tIns="0" rIns="0" bIns="0" anchor="ctr"/><a:lstStyle/><a:p><a:pPr algn="{algn}"/>{run}</a:p></p:txBody></p:sp>'
                )
            )

    # Small parts.

    def color(self, target, role: str) -> None:
        """Give a fill, line or font colour a role; every role follows the theme."""
        dark = self.look.dark
        name, _, shade = role.partition("/")
        if name.startswith("on") and name[2:].isdigit():
            name = self.look.on(int(name[2:]))
        theme, bright = {
            "text": (TC.TEXT_1, 0),
            "muted": (TC.TEXT_1, -0.25 if dark else 0.32),
            "page": (TC.BACKGROUND_1, 0),
            "soft": (TC.BACKGROUND_2, 0),
            "deep": (TC.BACKGROUND_2 if dark else TC.TEXT_2, 0),
            "ondeep": (TC.TEXT_1 if dark else TC.BACKGROUND_1, 0),
            "ondeep2": (TC.TEXT_1 if dark else TC.BACKGROUND_1, -0.18),
        }.get(name) or (getattr(TC, f"ACCENT_{name}"), 0)
        target.theme_color = theme
        bright = float(shade) if shade else bright
        if bright:
            target.brightness = bright

    def shape(self, kind, x, y, w, h, fill: str | None, name: str, *, line: str | None = None, weight=0.0, turn=0.0, round_=None):
        sp = self.slide.shapes.add_shape(kind, Inches(x), Inches(y), Inches(w), Inches(h))
        sp.name = name
        sp.shadow.inherit = False
        if fill:
            sp.fill.solid()
            self.color(sp.fill.fore_color, fill)
        else:
            sp.fill.background()
        if line:
            self.color(sp.line.color, line)
            sp.line.width = Pt(weight)
        else:
            sp.line.fill.background()
        if turn:
            sp.rotation = turn
        if round_ is not None and kind == MSO_SHAPE.ROUNDED_RECTANGLE:
            sp.adjustments[0] = min(0.5, round_ / min(w, h))
        return sp

    def card(self, x, y, w, h, fill: str, name: str):
        return self.shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, w, h, fill, name, round_=0.18)

    def text(self, x, y, w, h, words, size: float, role: str, name: str, *, head=False, bold=False, align="l", anchor="t", gap=0.0, italic=False, space=0):
        box = self.slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        box.name = name
        frame = box.text_frame
        frame.word_wrap = True
        frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
        frame.vertical_anchor = {"t": MSO_ANCHOR.TOP, "m": MSO_ANCHOR.MIDDLE, "b": MSO_ANCHOR.BOTTOM}[anchor]
        for i, line in enumerate([words] if isinstance(words, str) else words):
            p = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
            p.alignment = {"l": PP_ALIGN.LEFT, "c": PP_ALIGN.CENTER, "r": PP_ALIGN.RIGHT}[align]
            if i and gap:
                p.space_before = Pt(gap)
            r = p.add_run()
            r.text = line
            r.font.size = Pt(size)
            r.font.bold = bold
            r.font.italic = italic or None
            if head:
                r._r.get_or_add_rPr().append(parse_xml(f'<a:latin {NS} typeface="+mj-lt"/>'))
            if space:
                r._r.get_or_add_rPr().set("spc", str(space))
            self.color(r.font.color, role)
        return box

    @property
    def page(self) -> int:
        return self.before + len(self.prs.slides)

    @property
    def strong(self) -> bool:
        return self.deck["font"] != "business"  # Franklin Gothic Demi is bold already

    def icon(self, name: str, x, y, size, role: str, weight: float | None = None) -> None:
        """An icon as a drawn, recolourable shape."""
        path = icons().get(name) or icons()["sparkles"]
        parts = []
        for cmd, nums in re.findall(r"([MLCZ])([-\d,]*)", path):
            v = nums.split(",") if nums else []
            pts = "".join(f'<a:pt x="{v[i]}" y="{v[i + 1]}"/>' for i in range(0, len(v), 2))
            tag = {"M": "moveTo", "L": "lnTo", "C": "cubicBezTo", "Z": "close"}[cmd]
            parts.append(f"<a:{tag}>{pts}</a:{tag}>" if pts else "<a:close/>")
        sp = self.shape(MSO_SHAPE.RECTANGLE, x, y, size, size, None, f"Icon {name}", line=role, weight=weight or max(1.5, size * 5.2))
        geom = parse_xml(
            f'<a:custGeom {NS}><a:avLst/><a:gdLst/><a:ahLst/><a:cxnLst/><a:rect l="0" t="0" r="r" b="b"/>'
            f'<a:pathLst><a:path w="2400" h="2400" fill="none">{"".join(parts)}</a:path></a:pathLst></a:custGeom>'
        )
        props = sp._element.spPr
        props.replace(props.find(qn("a:prstGeom")), geom)
        ln = props.find(qn("a:ln"))
        ln.set("cap", "rnd")
        ln.append(parse_xml(f"<a:round {NS}/>"))

    def badge(self, name: str, x, y, size, fill: str, role: str) -> None:
        """An icon on a filled shape of the deck's motif."""
        self.shape(self.motif, x, y, size, size, fill, "Badge", round_=size * 0.28)
        inner = size * (0.4 if self.motif == MSO_SHAPE.DIAMOND else 0.5)
        self.icon(name, x + (size - inner) / 2, y + (size - inner) / 2, inner, role)

    def drawing(self, text: str, x, y, size, name: str) -> bool:
        """A picture the model drew (art.py), as one group of editable shapes."""
        parts = art.shapes(text)
        if not parts:
            return False
        page, unit = self.slide.shapes, size / art.SHEET
        group = page.add_group_shape()
        for n, part in enumerate(parts, 1):
            x0, y0, x1, y1 = part.box()
            x0, y0, x1, y1 = x0 - 0.25, y0 - 0.25, x1 + 0.25, y1 + 0.25  # a straight line has a size too
            sp = group.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x + x0 * unit), Inches(y + y0 * unit), Inches((x1 - x0) * unit), Inches((y1 - y0) * unit))
            sp.name = f"Part {n}"
            sp.shadow.inherit = False
            path = "".join(
                f"<a:{ {'M': 'moveTo', 'L': 'lnTo', 'C': 'cubicBezTo'}[k]}>" + "".join(f'<a:pt x="{round((u - x0) * 100)}" y="{round((v - y0) * 100)}"/>' for u, v in pts)
                + f"</a:{ {'M': 'moveTo', 'L': 'lnTo', 'C': 'cubicBezTo'}[k]}>" if pts else "<a:close/>"
                for k, pts in part.steps
            )
            props = sp._element.spPr
            props.replace(props.find(qn("a:prstGeom")), parse_xml(
                f'<a:custGeom {NS}><a:avLst/><a:gdLst/><a:ahLst/><a:cxnLst/><a:rect l="0" t="0" r="r" b="b"/><a:pathLst>'
                f'<a:path w="{round((x1 - x0) * 100)}" h="{round((y1 - y0) * 100)}"{"" if part.fill else " fill=" + chr(34) + "none" + chr(34)}>{path}</a:path></a:pathLst></a:custGeom>'
            ))
            for color, target in ((part.fill, sp.fill), (part.line, sp.line.fill)):
                if color is None:
                    target.background()
                    continue
                target.solid()
                if color.startswith("a") and len(color) == 2:
                    target.fore_color.theme_color = getattr(TC, f"ACCENT_{color[1]}")
                else:
                    target.fore_color.rgb = RGBColor.from_string(color)
                if part.opacity < 0.98:
                    for c in target._xPr.find(qn("a:solidFill")):
                        c.append(parse_xml(f'<a:alpha {NS} val="{round(part.opacity * 100000)}"/>'))
            if part.line:
                sp.line.width = Pt(max(0.5, part.weight * unit * 72))
                ln = props.find(qn("a:ln"))
                ln.set("cap", "rnd")
                ln.append(parse_xml(f"<a:round {NS}/>"))
        group.name = name
        group._element.nvGrpSpPr.cNvPr.set("descr", name)
        return True

    def picture(self, text: str, icon: str, cx, cy, size, fill: str, name: str, wanted: str = "") -> None:
        """A drawing on a pastel plate of the deck's motif, or the icon when there is none."""
        self.shape(self.motif, cx - size / 2, cy - size / 2, size, size, fill, "Plate", round_=size * 0.22)
        inner = size * (0.56 if self.motif == MSO_SHAPE.DIAMOND else 0.78)
        self.spots.append({k: round(v * 72, 2) for k, v in zip("xywh", (cx - inner / 2, cy - inner / 2, inner, inner))})
        if self.waiting and wanted and not text:
            return
        if not self.drawing(text, cx - inner / 2, cy - inner / 2, inner, name):
            inner = size * (0.4 if self.motif == MSO_SHAPE.DIAMOND else 0.5)
            self.icon(icon, cx - inner / 2, cy - inner / 2, inner, "1" if not self.look.dark else "page")

    def blob(self, tag: str, cx, cy, size, fill: str | None, *, line=None, weight=0.0, turn=0.0) -> None:
        """A large shape of the motif. The same name on the next slide makes
        PowerPoint's Morph move it there."""
        self.shape(self.motif, cx - size / 2, cy - size / 2, size, size, fill, "!!" + tag, line=line, weight=weight, turn=turn, round_=size * 0.2)

    def dots(self, x, y, cols, rows, role: str) -> None:
        for i in range(cols):
            for j in range(rows):
                self.shape(MSO_SHAPE.OVAL, x + i * 0.26, y + j * 0.26, 0.07, 0.07, role, f"!!dot {i}-{j}")

    # Frames.

    def start(self, layout: int, s: dict):
        self.slide = self.prs.slides.add_slide(self.prs.slide_layouts[layout])
        if s.get("notes"):
            self.slide.notes_slide.notes_text_frame.text = s["notes"]

    def titled(self, s: dict, w=10.7, art=True) -> None:
        self.start(PLAIN, s)
        if art:
            n = self.page
            self.blob("one", W - 0.25, 0.15, 1.9, "1", turn=8 + n * 6)
            self.blob("two", W - 1.45, 0.62 if n % 2 else 0.5, 0.42, "2", turn=20)
        if s.get("kicker"):
            self.text(LEFT, 0.5, w, 0.28, s["kicker"].upper(), 12, "1/0.35" if self.look.dark else "1", "Kicker", bold=True, space=120)
        title = self.slide.shapes.title
        title.text_frame.text = s["title"]
        size = self.look.fit([s["title"]], w, 0.6, (32, 25), head=True, bold=self.strong, most=1)
        if self.look.tall([s["title"]], w, size, head=True, bold=self.strong) > 0.6:
            size = self.look.fit([s["title"]], w, 1.0, (28, 20), head=True, bold=self.strong, most=2)
        if w != 10.7:
            title.left, title.top, title.width, title.height = Inches(LEFT), Inches(0.86), Inches(w), Inches(1.1)
        if size != 32:
            title.text_frame.paragraphs[0].runs[0].font.size = Pt(size)

    def number(self, x, y, role: str) -> None:
        """The slide number again, where a panel covers the layout's."""
        box = self.text(x, y, 1, 0.25, "0", 10, role, "Slide number", align="r", anchor="m")
        run = box.text_frame.paragraphs[0].runs[0]._r
        field = parse_xml(f'<a:fld {NS} id="{{B6F15528-21DE-4FAA-801E-634DDDAF4B2B}}" type="slidenum"/>')
        for child in list(run):
            field.append(child)
        field.find(qn("a:t")).text = str(self.page)
        run.getparent().replace(run, field)

    def source(self, s: dict) -> None:
        if s.get("source"):
            self.text(LEFT, 6.66, 9.5, 0.24, "Source: " + s["source"], 10, "muted", "Source")

    # The slides.

    def do_title(self, s: dict) -> None:
        self.start(TITLE, s)
        self.blob("one", 10.45, 3.65, 5.6, "1", turn=8)
        self.blob("ring", 8.35, 6.15, 1.7, None, line="2", weight=9, turn=14)
        self.blob("two", 12.55, 0.95, 1.15, "2", turn=20)
        self.blob("three", 8.1, 1.25, 0.5, "3", turn=20)
        self.dots(11.7, 6.45, 5, 3, "ondeep2")
        if art.shapes(s.get("art")) or (self.waiting and s.get("draw")):
            self.picture(s.get("art", ""), s["icon"], 10.45, 3.65, 4.5, PASTEL[1], s["title"], s.get("draw", ""))
        else:
            self.icon(s["icon"], 9.35, 2.55, 2.2, "on1", 9)
        title, sub = self.slide.placeholders[0], self.slide.placeholders[1]
        title.text_frame.text = s["title"]
        size = self.look.fit([s["title"]], 6.7, 2.6, (54, 30), head=True, bold=self.strong, most=4)
        title.text_frame.paragraphs[0].runs[0].font.size = Pt(size)
        if s.get("text"):
            sub.text_frame.text = s["text"]
            sub.text_frame.paragraphs[0].runs[0].font.size = Pt(self.look.fit([s["text"]], 6.3, 1.3, (20, 14)))
            self.color(sub.text_frame.paragraphs[0].runs[0].font.color, "ondeep2")
        else:
            sub._element.getparent().remove(sub._element)

    def do_section(self, s: dict) -> None:
        self.sections += 1
        self.start(SECTION, s)
        self.blob("one", 2.5, 3.75, 6.3, "1", turn=30)
        self.blob("ring", 5.5, 6.2, 1.3, None, line="2", weight=8, turn=30)
        self.blob("two", 5.35, 1.2, 0.8, "2", turn=40)
        self.icon(s["icon"], 1.55, 2.7, 2.1, "on1", 8)
        self.text(6.6, 1.3, 3, 0.6, f"{self.sections:02d}", 32, "2", "Number", head=True, bold=self.strong)
        title, sub = self.slide.placeholders[0], self.slide.placeholders[1]
        title.text_frame.text = s["title"]
        title.text_frame.paragraphs[0].runs[0].font.size = Pt(self.look.fit([s["title"]], 5.9, 2.0, (40, 26), head=True, bold=self.strong))
        if s.get("text"):
            sub.text_frame.text = s["text"]
            sub.text_frame.paragraphs[0].runs[0].font.size = Pt(self.look.fit([s["text"]], 5.7, 1.6, (20, 14)))
            self.color(sub.text_frame.paragraphs[0].runs[0].font.color, "ondeep2")
        else:
            sub._element.getparent().remove(sub._element)

    def do_agenda(self, s: dict) -> None:
        self.titled(s)
        items = s["items"][:6]
        cols = 1 if len(items) <= 3 else 2
        rows = -(-len(items) // cols)
        w, h = (WIDE - 0.4 * (cols - 1)) / cols, min(1.7, (FLOOR - TOP - 0.25 * (rows - 1)) / rows)
        tw = w - 1.6
        size = self.look.fit([i["title"] for i in items], tw, 0.45, (22, 14), head=True, bold=self.strong, most=1)
        small = self.look.fit([i.get("text", "") for i in items], tw, h - 0.75, (16, 12))
        for n, item in enumerate(items):
            x, y = LEFT + (n // rows) * (w + 0.4), TOP + (n % rows) * (h + 0.25)
            self.card(x, y, w, h, "soft", f"Panel {n + 1}")
            self.text(x + 0.3, y, 0.95, h, f"{n + 1:02d}", 30, "1/0.35" if self.look.dark else "1", f"Number {n + 1}", head=True, bold=self.strong, anchor="m")
            tall = self.look.tall([item["title"]], tw, size, head=True, bold=self.strong)
            body = self.look.tall([item.get("text", "")], tw, small)
            top = y + (h - tall - (body + 0.06 if body else 0)) / 2
            self.text(x + 1.3, top, tw, tall, item["title"], size, "text", f"Topic {n + 1}", head=True, bold=self.strong)
            if body:
                self.text(x + 1.3, top + tall + 0.06, tw, body, item["text"], small, "muted", f"About {n + 1}")

    def do_cards(self, s: dict) -> None:
        self.titled(s)
        items = s["items"][:6]
        n = len(items)
        cols = n if n <= 4 else 3
        rows = -(-n // cols)
        gap = 0.3
        w, h = (WIDE - gap * (cols - 1)) / cols, (FLOOR - TOP - gap * (rows - 1)) / rows
        side = rows > 1 or n == 1  # the icon next to the words when the card is low
        pad = 0.28
        tw = w - 2 * pad - (0.95 if side else 0)
        size = self.look.fit([i["title"] for i in items], tw, 0.8, (20 if side else 22, 14), head=True, bold=self.strong, most=2)
        tall = self.look.tall([i["title"] for i in items], tw, size, head=True, bold=self.strong)
        room = h - 2 * pad - tall - 0.12 - (0 if side else 1.2)
        small = self.look.fit([i.get("text", "") for i in items], tw, room, (16 if side else 18, 11))
        if not side:  # no taller than the words need
            h = min(h, max(3.9, 2 * pad + 1.2 + tall + 0.12 + self.look.tall([i.get("text", "") for i in items], tw, small) + 0.25))
        for k, item in enumerate(items):
            x, y = LEFT + (k % cols) * (w + gap), TOP + (k // cols) * (h + gap)
            lead = k == 0 and n in (3, 4) and s.get("lead")
            accent = 1 + k % 5 if s.get("colorful") else 1
            self.card(x, y, w, h, "1" if lead else "soft", f"Card {k + 1}")
            self.badge(item["icon"], x + pad, y + pad, 0.78, "2" if lead else str(accent), "on2" if lead else f"on{accent}")
            tx, ty = (x + pad + 0.95, y + pad) if side else (x + pad, y + pad + 1.05)
            self.text(tx, ty, tw, tall, item["title"], size, "on1" if lead else "text", f"Heading {k + 1}", head=True, bold=self.strong)
            if item.get("text"):
                self.text(tx, ty + tall + 0.1, tw, y + h - pad - ty - tall - 0.1, item["text"], small, "on1" if lead else "muted", f"Text {k + 1}")

    def do_points(self, s: dict) -> None:
        """Points on the left; the one thing to remember on a tall panel on the right."""
        self.titled(s, w=7.5, art=False)
        x0 = 8.95
        self.shape(MSO_SHAPE.RECTANGLE, x0, 0, W - x0, H, "deep", "Panel")
        self.blob("one", W - 0.4, 0.5, 3.0, "1", turn=30)
        self.blob("two", x0 + 0.95, H - 0.7, 0.42, "2", turn=20)
        self.icon(s["icon"], x0 + 0.55, 1.5, 1.25, "2", 6)
        self.number(W - 1.75, 6.98, "ondeep2")
        words = s.get("panel") or s["title"]
        size = self.look.fit([words], W - x0 - 1.1, 3.0, (28, 16), head=True, bold=self.strong)
        self.text(x0 + 0.55, 3.1, W - x0 - 1.1, 3.0, words, size, "ondeep", "Key message", head=True, bold=self.strong)
        items = s["items"][:5]
        w = 7.5 - 1.0
        room = (FLOOR + 0.1 - TOP) / len(items)
        size = self.look.fit([i["title"] for i in items], w, 0.38, (18, 14), head=True, bold=self.strong, most=1)
        tall = self.look.tall([i["title"] for i in items], w, size, head=True, bold=self.strong)
        small = self.look.fit([i.get("text", "") for i in items], w, room - tall - 0.25, (15, 11))
        step = min(room, 1.35)
        for k, item in enumerate(items):
            y = TOP + k * step
            self.badge(item["icon"], LEFT, y, 0.66, "1", "on1")
            body = item.get("text", "")
            self.text(LEFT + 0.95, y + (0 if body else 0.14), w, tall, item["title"], size, "text", f"Heading {k + 1}", head=True, bold=self.strong)
            if body:
                self.text(LEFT + 0.95, y + tall + 0.05, w, self.look.tall([body], w, small), body, small, "muted", f"Text {k + 1}")

    def do_stats(self, s: dict) -> None:
        self.titled(s)
        items = s["items"][:4]
        n = len(items)
        gap = 0.3
        first = 5.3 if n > 1 else WIDE
        h = FLOOR - TOP
        lead = items[0]
        self.card(LEFT, TOP, first, h, "1", "Main number")
        size = self.look.fit([lead["value"]], first - 0.9, 1.6, (88, 34), head=True, bold=self.strong, most=1)
        self.text(LEFT + 0.45, TOP + 0.5, first - 0.9, 1.6, lead["value"], size, "on1", "Value 1", head=True, bold=self.strong, anchor="m")
        self.text(LEFT + 0.45, TOP + 2.3, first - 0.9, 0.7, lead["title"], self.look.fit([lead["title"]], first - 0.9, 0.7, (20, 14), bold=True), "on1", "Label 1", bold=True)
        if lead.get("text"):
            self.text(LEFT + 0.45, TOP + 3.05, first - 0.9, h - 3.35, lead["text"], self.look.fit([lead["text"]], first - 0.9, h - 3.35, (15, 11)), "on1", "Text 1")
        rest = items[1:]
        if rest:
            x, w = LEFT + first + gap, WIDE - first - gap
            hh = (h - gap * (len(rest) - 1)) / len(rest)
            size = self.look.fit([i["value"] for i in rest], 2.55, hh - 0.4, (44, 20), head=True, bold=self.strong, most=1)
            vw = min(2.55, max(width(i["value"], self.look.fonts[0], size, self.strong) for i in rest) / 72 + 0.15)
            tw = w - vw - 0.95
            big = self.look.fit([i["title"] for i in rest], tw, 0.62, (17, 13), bold=True)
            small = self.look.fit([i.get("text", "") for i in rest], tw, hh - 0.4 - self.look.tall([i["title"] for i in rest], tw, big, bold=True), (14, 11))
            for k, item in enumerate(rest):
                y = TOP + k * (hh + gap)
                self.card(x, y, w, hh, "soft", f"Number panel {k + 2}")
                self.text(x + 0.35, y, vw, hh, item["value"], size, "1/0.35" if self.look.dark else "1", f"Value {k + 2}", head=True, bold=self.strong, anchor="m")
                t = self.look.tall([item["title"]], tw, big, bold=True)
                b = self.look.tall([item.get("text", "")], tw, small)
                ty = y + (hh - t - (b + 0.05 if b else 0)) / 2
                self.text(x + 0.35 + vw + 0.3, ty, tw, t, item["title"], big, "text", f"Label {k + 2}", bold=True)
                if b:
                    self.text(x + 0.35 + vw + 0.3, ty + t + 0.05, tw, b, item["text"], small, "muted", f"Text {k + 2}")
        self.source(s)

    def do_chart(self, s: dict) -> None:
        self.titled(s)
        kind = s["chart"]
        round_chart = kind in ("pie", "doughnut")
        data = CategoryChartData()
        data.categories = s["labels"]
        for row in s["series"][: 1 if round_chart else 4]:
            data.add_series(row["name"], row["values"])
        many = len(data) > 1
        cw = 7.7
        self.card(LEFT, TOP, cw, FLOOR - TOP, "soft", "Chart panel")
        types = {
            "column": XL_CHART_TYPE.COLUMN_CLUSTERED,
            "bar": XL_CHART_TYPE.BAR_CLUSTERED,
            "line": XL_CHART_TYPE.LINE_MARKERS,
            "area": XL_CHART_TYPE.AREA,
            "pie": XL_CHART_TYPE.PIE,
            "doughnut": XL_CHART_TYPE.DOUGHNUT,
        }
        box = self.slide.shapes.add_chart(types[kind], Inches(LEFT + 0.2), Inches(TOP + 0.2), Inches(cw - 0.4), Inches(FLOOR - TOP - 0.4), data)
        box.name = "Chart"
        chart = box.chart
        chart.font.size = Pt(12)
        self.color(chart.font.color, "text")
        chart.has_title = False
        chart.has_legend = many or round_chart
        if chart.has_legend:
            chart.legend.position = XL_LEGEND_POSITION.BOTTOM
            chart.legend.include_in_layout = False
            chart.legend.font.size = Pt(12)
            self.color(chart.legend.font.color, "text")
        whole = all(float(v).is_integer() for r in s["series"] for v in r["values"] if v is not None)
        unit = re.sub(r'["\\]', "", s.get("unit", ""))
        number = "#,##0" if whole else "#,##0.0"
        number = f'"{unit}"{number}' if unit in ("$", "€", "£", "¥", "₹", "৳") else (f'{number}"{unit if unit == "%" else " " + unit}"' if unit else number)
        plot = chart.plots[0]
        plot.vary_by_categories = round_chart
        few = len(s["labels"]) * len(data) <= 14
        words = few and kind != "area" and not (kind == "line" and many)  # two lines: their numbers would collide
        if round_chart or words:
            plot.has_data_labels = True
            labels = plot.data_labels
            labels.number_format, labels.number_format_is_linked = number, False
            labels.show_value = True
            labels.font.size = Pt(12)
            labels.font.bold = True
            self.color(labels.font.color, "text")
            if kind in ("column", "bar"):
                labels.position = XL_LABEL_POSITION.OUTSIDE_END
            elif kind == "line":
                labels.position = XL_LABEL_POSITION.ABOVE
            elif kind == "pie":
                labels.position = XL_LABEL_POSITION.OUTSIDE_END
        if round_chart:
            for i in range(len(s["labels"])):
                fill = plot.series[0].points[i].format.fill
                fill.solid()
                self.color(fill.fore_color, str(1 + i % 6))
                if kind == "doughnut":  # its labels sit on the ring
                    font = plot.series[0].points[i].data_label.font
                    font.size, font.bold = Pt(12), True
                    self.color(font.color, f"on{1 + i % 6}")
                    label = plot.series[0].points[i].data_label._dLbl
                    fmt = etree.SubElement(label, qn("c:numFmt"))
                    fmt.set("formatCode", number)
                    fmt.set("sourceLinked", "0")
                    before = next(c for c in label if c.tag in (qn("c:spPr"), qn("c:txPr")))
                    before.addprevious(fmt)
        else:
            axis, values = chart.category_axis, chart.value_axis
            axis.format.line.width = Pt(1)
            self.color(axis.format.line.color, "muted")
            axis.has_major_gridlines = False
            axis.major_tick_mark = values.major_tick_mark = values.minor_tick_mark = XL_TICK_MARK.NONE
            axis.tick_labels.font.size = Pt(12)
            if kind == "bar":
                axis.reverse_order = True  # the first label at the top
            values.format.line.fill.background()
            values.tick_labels.number_format, values.tick_labels.number_format_is_linked = number, False
            values.tick_labels.font.size = Pt(12)
            if words:  # the numbers are on the chart already
                values.has_major_gridlines = False
                values.tick_label_position = XL_TICK_LABEL_POSITION.NONE
            else:
                values.has_major_gridlines = True
                values.major_gridlines.format.line.width = Pt(0.75)
                self.color(values.major_gridlines.format.line.color, "text/0.8" if not self.look.dark else "text/-0.6")
            if min((v for r in s["series"] for v in r["values"] if v is not None), default=0) >= 0 and kind != "line":
                values.minimum_scale = 0
            if kind in ("column", "bar"):
                plot.gap_width = 55 if not many else 70
                plot.overlap = -5 if many else 0
            for i, ser in enumerate(plot.series):
                if kind == "line":
                    ser.smooth = False
                    ser.format.line.width = Pt(3.25)
                    self.color(ser.format.line.color, str(1 + i))
                    ser.marker.style = 8  # a circle
                    ser.marker.size = 9
                    ser.marker.format.fill.solid()
                    self.color(ser.marker.format.fill.fore_color, str(1 + i))
                    ser.marker.format.line.fill.background()
                    continue
                ser.format.fill.solid()
                star = s.get("highlight") if not many else None
                self.color(ser.format.fill.fore_color, ("6" if self.look.dark else "6/0.4") if star in s["labels"] else str(1 + i))
                if star in s["labels"]:
                    fill = ser.points[s["labels"].index(star)].format.fill
                    fill.solid()
                    self.color(fill.fore_color, "2" if self.look.dark else "1")
        x, w = LEFT + cw + 0.45, WIDE - cw - 0.45
        y = TOP + 0.1
        if s.get("headline"):
            short = len(s["headline"]) <= 9
            size = self.look.fit([s["headline"]], w, 1.7, (60 if short else 26, 18), head=True, bold=self.strong, most=1 if short else 4)
            tall = self.look.tall([s["headline"]], w, size, head=True, bold=self.strong)
            self.text(x, y, w, tall, s["headline"], size, "1/0.35" if self.look.dark else "1", "Headline", head=True, bold=self.strong)
            y += tall + 0.2
        if s.get("text"):
            self.text(x, y, w, FLOOR - y, s["text"], self.look.fit([s["text"]], w, FLOOR - y, (17, 12)), "text", "What it means")
        self.source(s)

    def do_timeline(self, s: dict) -> None:
        self.titled(s)
        items = s["items"][:6]
        n = len(items)
        gap = 0.3
        w = (WIDE - gap * (n - 1)) / n
        shift = 0.35 if n < 6 else 0
        line_y = TOP + 1.0 + shift
        rail = self.slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(LEFT), Inches(line_y), Inches(LEFT + WIDE), Inches(line_y))
        rail.name = "Line"
        rail._element.remove(rail._element.find(qn("p:style")))  # the theme's shadow
        rail.line.width = Pt(3)
        self.color(rail.line.color, "1/0.6" if not self.look.dark else "1")
        when = self.look.fit([i["when"] for i in items], w, 0.6, (28, 14), head=True, bold=self.strong, most=1)
        size = self.look.fit([i["title"] for i in items], w - 0.4, 0.7, (19, 12), head=True, bold=self.strong, most=3)
        tall = self.look.tall([i["title"] for i in items], w - 0.4, size, head=True, bold=self.strong)
        top = line_y + 0.5
        small = self.look.fit([i.get("text", "") for i in items], w - 0.4, FLOOR - top - tall - 0.5, (16, 11))
        h = min(FLOOR - top, 0.5 + tall + self.look.tall([i.get("text", "") for i in items], w - 0.4, small) + 0.15)
        for k, item in enumerate(items):
            x = LEFT + k * (w + gap)
            last = k == n - 1
            self.text(x, line_y - 1.02, w, 0.65, item["when"], when, "1/0.35" if self.look.dark else "1", f"When {k + 1}", head=True, bold=self.strong, anchor="b")
            self.shape(self.motif, x, line_y - 0.16, 0.32, 0.32, "2" if last else "1", f"Point {k + 1}", line="page", weight=3, round_=0.08)
            self.card(x, top, w, h, "soft", f"Card {k + 1}")
            self.text(x + 0.2, top + 0.2, w - 0.4, tall, item["title"], size, "text", f"Heading {k + 1}", head=True, bold=self.strong)
            if item.get("text"):
                self.text(x + 0.2, top + 0.3 + tall, w - 0.4, h - tall - 0.4, item["text"], small, "muted", f"Text {k + 1}")

    def do_steps(self, s: dict) -> None:
        self.titled(s)
        items = s["items"][:5]
        n = len(items)
        w = WIDE / n
        for k, item in enumerate(items):
            x = LEFT + k * w
            last = k == n - 1
            sp = self.shape(MSO_SHAPE.PENTAGON if k == 0 else MSO_SHAPE.CHEVRON, x - (0.12 if k else 0), TOP + 0.35, w + (0.12 if k else 0), 1.5, "2" if last else "1", f"Step {k + 1}")
            sp.adjustments[0] = 0.28
            self.icon(item["icon"], x + w / 2 - 0.31, TOP + 0.79, 0.62, "on2" if last else "on1", 3.2)
        tw = w - 0.35
        size = self.look.fit([i["title"] for i in items], tw, 0.75, (22, 13), head=True, bold=self.strong, most=2)
        tall = self.look.tall([i["title"] for i in items], tw, size, head=True, bold=self.strong)
        top = TOP + 2.2
        small = self.look.fit([i.get("text", "") for i in items], tw, FLOOR - top - tall - 0.5, (18, 11))
        for k, item in enumerate(items):
            x = LEFT + k * w + 0.05
            self.text(x, top, tw, 0.35, f"STEP {k + 1}", 12, "muted", f"Count {k + 1}", bold=True, space=100)
            self.text(x, top + 0.36, tw, tall, item["title"], size, "text", f"Heading {k + 1}", head=True, bold=self.strong)
            if item.get("text"):
                self.text(x, top + 0.48 + tall, tw, FLOOR - top - 0.48 - tall, item["text"], small, "muted", f"Text {k + 1}")

    def do_poster(self, s: dict) -> None:
        """One page that says it all: a large drawing, and a drawing for every step or idea."""
        self.start(PLAIN, s)
        self.slide._element.set("showMasterSp", "0")  # no deck name and number under the panel and the tip
        items, steps, bold = s["items"][:6], s.get("steps", True), self.strong
        side = 4.35
        self.shape(MSO_SHAPE.RECTANGLE, 0, 0, side, H, "deep", "Panel")
        # The panel: what it is about, and the large drawing.
        y, room = 0.62, side - 0.55 - 0.4
        if s.get("kicker"):
            self.text(0.55, y, room, 0.28, s["kicker"].upper(), 12, "2", "Kicker", bold=True, space=120)
            y += 0.42
        title = self.slide.shapes.title
        size = self.look.fit([s["title"]], room, 1.95, (36, 20), head=True, bold=bold, most=4)
        tall = self.look.tall([s["title"]], room, size, head=True, bold=bold) + 0.05
        title.left, title.top, title.width, title.height = Inches(0.55), Inches(y), Inches(room), Inches(tall)
        title.text_frame.text = s["title"]
        run = title.text_frame.paragraphs[0].runs[0]
        run.font.size = Pt(size)
        self.color(run.font.color, "ondeep")
        self.slide.shapes._spTree.append(title._element)  # above the panel
        y += tall + 0.15
        if s.get("text"):
            small = self.look.fit([s["text"]], room, 0.95, (16, 12))
            tall = self.look.tall([s["text"]], room, small)
            self.text(0.55, y, room, tall, s["text"], small, "ondeep2", "Subtitle")
            y += tall + 0.2
        hero = min(3.35, H - 0.45 - y)
        cy = H - 0.45 - hero / 2
        self.shape(MSO_SHAPE.OVAL, 0.42, cy - hero / 2 + 0.1, 0.34, 0.34, "3", "Dot")
        self.shape(MSO_SHAPE.OVAL, side - 0.72, cy + hero / 2 - 0.45, 0.42, 0.42, "2", "Dot")
        self.picture(s.get("art", ""), s["icon"], side / 2, cy, hero, PASTEL[1], s["title"], s.get("draw", ""))
        # The steps: rows of three side by side, or three wide rows.
        n, left, right = len(items), side + 0.5, W - 0.5
        tip = s.get("panel")
        if (wide := n <= 3):
            rows, cols = n, 1
        else:
            rows, cols = 2, 2 if n == 4 else 3
        spare = n == 5 and bool(tip)  # the tip takes the empty sixth place
        floor = H - 0.45 - (0.8 if tip and not spare else 0)
        gap = 0.3
        w, h = (right - left - gap * (cols - 1)) / cols, (floor - 0.45 - gap * (rows - 1)) / rows
        at = lambda k: (left + (k % cols) * (w + gap), 0.45 + (k // cols) * (h + gap))  # noqa: E731
        heads, notes = [i["title"] for i in items], [i.get("text", "") for i in items]
        plate = min(h - 0.3, 1.75) if wide else min(w * 0.72, 1.72)
        tw = w - plate - 0.95 if wide else w - 0.4
        size = self.look.fit(heads, tw, 0.8, (22 if wide else 18, 14), head=True, bold=bold, most=1)
        if self.look.tall(heads, tw, size, head=True, bold=bold) > size * 1.3 / 72:  # not on one line: two
            size = self.look.fit(heads, tw, 0.8, (20 if wide else 17, 11), head=True, bold=bold, most=2)
        tall = self.look.tall(heads, tw, size, head=True, bold=bold)
        if wide:
            small = self.look.fit(notes, tw, h - tall - 0.45, (17, 10))
        else:  # the words take what they need, the picture the rest
            small = self.look.fit(notes, tw, h - tall - 0.58 - 1.35, (14, 10))
            plate = max(0.9, min(plate, h - tall - 0.58 - self.look.tall(notes, tw, small)))
        top = plate + 0.32
        for k, item in enumerate(items):
            x, y = at(k)
            self.card(x, y, w, h, "soft", f"Card {k + 1}")
            cx, cy = (x + 0.25 + plate / 2, y + h / 2) if wide else (x + w / 2, y + 0.2 + plate / 2)
            self.picture(item.get("art", ""), item["icon"], cx, cy, plate, PASTEL[k % len(PASTEL)], item["title"], item.get("draw", ""))
            if steps:
                b = 0.46
                bx, by = (x + 0.16, y + 0.16)
                self.shape(MSO_SHAPE.OVAL, bx, by, b, b, "1", f"Number plate {k + 1}")
                self.text(bx, by, b, b, str(k + 1), 15, "on1", f"Number {k + 1}", head=True, bold=bold, align="c", anchor="m")
            own = self.look.tall([item["title"]], tw, size, head=True, bold=bold)
            words = self.look.tall([item.get("text", "")], tw, small)
            if wide:
                tx, ty, align = x + plate + 0.6, y + max(0.15, (h - own - words - 0.08) / 2), "l"
            else:
                tx, ty, align = x + 0.2, y + top, "c"
            self.text(tx, ty, tw, own, item["title"], size, "text", f"Heading {k + 1}", head=True, bold=bold, align=align)
            if item.get("text"):
                ty += (own if wide else tall) + 0.08
                self.text(tx, ty, tw, min(words, y + h - ty), item["text"], small, "muted", f"Text {k + 1}", align=align)
        if steps:  # small arrows from one step to the next
            for k in range(n - 1):
                (x, y), (x2, y2) = at(k), at(k + 1)
                if y == y2:
                    self.shape(MSO_SHAPE.CHEVRON, x + w + gap / 2 - 0.13, y + 0.2 + plate / 2 - 0.15, 0.26, 0.3, "2", f"Arrow {k + 1}")
                elif cols == 1:
                    self.shape(MSO_SHAPE.CHEVRON, x + 0.25 + plate / 2 - 0.13, y + h + gap / 2 - 0.15, 0.26, 0.3, "2", f"Arrow {k + 1}", turn=90)
        if spare:
            x, y = at(5)
            self.card(x, y, w, h, "1", "Tip card")
            self.icon("lightbulb", x + w / 2 - 0.3, y + 0.35, 0.6, "on1", 3)
            size = self.look.fit([tip], w - 0.5, h - 1.45, (18, 11), most=7)
            self.text(x + 0.25, y + 1.15, w - 0.5, h - 1.4, tip, size, "on1", "Tip", align="c", anchor="m")
        elif tip:
            self.card(left, H - 1.0, right - left, 0.55, "1", "Tip card")
            self.icon("lightbulb", left + 0.2, H - 0.88, 0.31, "on1", 1.8)
            size = self.look.fit([tip], right - left - 0.95, 0.5, (15, 10), most=1)
            self.text(left + 0.68, H - 1.0, right - left - 0.9, 0.55, tip, size, "on1", "Tip", anchor="m")

    def do_compare(self, s: dict) -> None:
        self.titled(s)
        gap = 0.4
        w, h = (WIDE - gap) / 2, FLOOR - TOP
        sides = (s["left"], s["right"])
        tw = w - 1.35
        size = self.look.fit([i for c in sides for i in c["items"]], tw, 0.62, (17, 12), most=2)
        head = self.look.fit([c["title"] for c in sides], w - 1.8, 0.5, (22, 14), head=True, bold=self.strong, most=1)
        rows = max(len(c["items"]) for c in sides)
        step = min(0.85, (h - 1.5) / rows)
        for k, side in enumerate(sides):
            x = LEFT + k * (w + gap)
            strong = k == 1
            self.card(x, TOP, w, h, "1" if strong else "soft", ("Left", "Right")[k] + " panel")
            self.badge(side["icon"], x + 0.35, TOP + 0.35, 0.78, "2" if strong else "1", "on2" if strong else "on1")
            self.text(x + 1.4, TOP + 0.35, w - 1.75, 0.78, side["title"], head, "on1" if strong else "text", f"Side {k + 1}", head=True, bold=self.strong, anchor="m")
            for j, item in enumerate(side["items"]):
                y = TOP + 1.42 + j * step
                mark = side.get("mark", "check")
                self.icon("x" if mark == "x" else "check", x + 0.4, y + 0.02, 0.27, ("2" if strong else "1") if mark != "x" else ("on1" if strong else "muted"), 2.6)
                self.text(x + 0.9, y, tw, step, item, size, "on1" if strong else "text", f"Point {k + 1}.{j + 1}")

    def do_quote(self, s: dict) -> None:
        self.start(SECTION, s)
        title, sub = self.slide.placeholders[0], self.slide.placeholders[1]
        self.blob("one", W - 0.6, H - 0.3, 4.6, "1", turn=30)
        self.blob("two", 11.2, 1.1, 0.7, "2", turn=20)
        self.blob("ring", W - 3.4, H - 0.9, 1.1, None, line="2", weight=7, turn=10)
        self.icon("quote", LEFT, 1.0, 1.0, "2", 5.5)
        title.left, title.top, title.width, title.height = Inches(LEFT), Inches(2.2), Inches(10.2), Inches(3.0)
        title.text_frame.text = s["title"]
        title.text_frame.vertical_anchor = MSO_ANCHOR.TOP
        size = self.look.fit([s["title"]], 10.2, 3.0, (40, 22), head=True, bold=self.strong)
        title.text_frame.paragraphs[0].runs[0].font.size = Pt(size)
        if s.get("text"):
            top = 2.2 + self.look.tall([s["title"]], 10.2, size, head=True, bold=self.strong) + 0.35
            sub.left, sub.top, sub.width, sub.height = Inches(LEFT), Inches(top), Inches(8), Inches(0.9)
            sub.text_frame.text = s["text"]
            sub.text_frame.paragraphs[0].runs[0].font.size = Pt(18)
            self.color(sub.text_frame.paragraphs[0].runs[0].font.color, "2")
        else:
            sub._element.getparent().remove(sub._element)

    def do_table(self, s: dict) -> None:
        self.titled(s)
        cols, rows = s["columns"][:6], [r[: len(s["columns"][:6])] for r in s["rows"][:8]]
        most = [max(6, min(34, max(len(str(r[i])) for r in [cols, *rows] if i < len(r)))) for i in range(len(cols))]
        widths = [WIDE * m / sum(most) for m in most]
        row_h = min(0.95, (FLOOR - TOP) / (len(rows) + 1))
        size = min(self.look.fit([str(r[i]) for r in rows if i < len(r)], widths[i] - 0.3, row_h - 0.1, (16, 10)) for i in range(len(cols)))
        frame = self.slide.shapes.add_table(len(rows) + 1, len(cols), Inches(LEFT), Inches(TOP), Inches(WIDE), Inches(row_h * (len(rows) + 1)))
        frame.name = "Table"
        table = frame.table
        frame._element.find(".//" + qn("a:tableStyleId")).text = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"  # no style, no grid
        for i, w in enumerate(widths):
            table.columns[i].width = Inches(w)
        for r, row in enumerate([cols, *rows]):
            table.rows[r].height = Inches(row_h)
            for c in range(len(cols)):
                cell = table.cell(r, c)
                cell.margin_left = cell.margin_right = Inches(0.15)
                cell.margin_top = cell.margin_bottom = Inches(0.03)
                cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                cell.fill.solid()
                self.color(cell.fill.fore_color, "1" if r == 0 else ("soft" if r % 2 else "page"))
                words = str(row[c]) if c < len(row) else ""
                run = cell.text_frame.paragraphs[0].add_run()
                run.text = words
                run.font.size = Pt(size)
                run.font.bold = r == 0 or c == 0
                self.color(run.font.color, "on1" if r == 0 else "text")
        self.source(s)

    def do_closing(self, s: dict) -> None:
        self.start(TITLE, s)
        self.blob("one", 11.9, 5.9, 5.4, "1", turn=50)
        self.blob("ring", 8.9, 6.55, 1.3, None, line="2", weight=8, turn=30)
        self.blob("two", 12.2, 1.2, 0.9, "2", turn=40)
        self.icon(s["icon"], 10.95, 4.6, 1.75, "on1", 7.5)
        title, sub = self.slide.placeholders[0], self.slide.placeholders[1]
        items = s.get("items", [])[:4]
        top = 1.0 if items else 2.0
        title.left, title.top, title.width, title.height = Inches(LEFT), Inches(top), Inches(9.4), Inches(1.7)
        title.text_frame.text = s["title"]
        title.text_frame.vertical_anchor = MSO_ANCHOR.TOP
        size = self.look.fit([s["title"]], 9.4, 1.7, (44, 26), head=True, bold=self.strong, most=2)
        title.text_frame.paragraphs[0].runs[0].font.size = Pt(size)
        y = top + self.look.tall([s["title"]], 9.4, size, head=True, bold=self.strong) + 0.3
        if s.get("text"):
            small = self.look.fit([s["text"]], 7.6, 1.0, (20, 14))
            tall = self.look.tall([s["text"]], 7.6, small)
            sub.left, sub.top, sub.width, sub.height = Inches(LEFT), Inches(y), Inches(7.6), Inches(tall)
            sub.text_frame.text = s["text"]
            sub.text_frame.paragraphs[0].runs[0].font.size = Pt(small)
            self.color(sub.text_frame.paragraphs[0].runs[0].font.color, "ondeep2")
            y += tall + 0.4
        else:
            sub._element.getparent().remove(sub._element)
        if items:
            size = self.look.fit([i["title"] for i in items], 6.6, 0.6, (18, 13), most=2)
            step = min(0.8, (6.9 - y) / len(items))
            for k, item in enumerate(items):
                self.badge(item["icon"], LEFT, y + k * step, 0.5, "2", "on2")
                self.text(LEFT + 0.75, y + k * step, 6.6, 0.5, item["title"], size, "ondeep", f"Next step {k + 1}", anchor="m")

    def bytes(self) -> bytes:
        out = BytesIO()
        self.build(out)
        return out.getvalue()

    def build(self, path, only: int | None = None) -> None:
        """The whole deck, or slide number `only` (from 0) in a file of its own."""
        slides = self.deck["slides"]
        if only is not None:
            self.before, self.sections = only, sum(s["kind"] == "section" for s in slides[:only])
            slides = slides[only : only + 1]
        for s in slides:
            getattr(self, "do_" + s["kind"])(s)
            tree = self.slide._element
            move = parse_xml(MORPH)
            after = tree.find(qn("p:clrMapOvr"))
            after.addnext(move) if after is not None else tree.append(move)
        self.prs.save(str(path) if isinstance(path, Path) else path)


KINDS = tuple(n[3:] for n in vars(Builder) if n.startswith("do_"))
__all__ = ["Builder", "FONTS", "KINDS", "MOTIFS", "PALETTES", "Emu", "RGBColor", "icons"]
