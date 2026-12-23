"""The Word file, written by hand: styles, page numbers, lists, and real equations."""

from __future__ import annotations

import copy
import zipfile
from io import BytesIO

from ..decks import google
from . import tex, write

NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
_OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml"
MARK = "\u200b"  # a character nobody sees: the live page types in front of it
# font, size (half points), space between lines (240 = one), after a paragraph, first line, justified
LOOKS = {
    "academic": dict(font="Times New Roman", size=24, line=360, after=120, first=0, both=True, title=32, head=26, color="000000"),
    "modern": dict(font="Calibri", size=22, line=288, after=160, first=0, both=False, title=52, head=30, color="1F4E79"),
}


def _styles(style: str) -> str:
    k = LOOKS[style]
    font = f'<w:rFonts w:ascii="{k["font"]}" w:hAnsi="{k["font"]}" w:cs="{k["font"]}" w:eastAsia="{k["font"]}"/>'
    size = lambda n: f'<w:sz w:val="{n}"/><w:szCs w:val="{n}"/>'  # noqa: E731
    middle = '<w:jc w:val="center"/>' if style == "academic" else ""
    return (
        f"{HEAD}<w:styles {NS}><w:docDefaults><w:rPrDefault><w:rPr>{font}{size(k['size'])}</w:rPr></w:rPrDefault><w:pPrDefault/></w:docDefaults>"
        f'<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/><w:pPr><w:spacing w:after="{k["after"]}" w:line="{k["line"]}" w:lineRule="auto"/>'
        f"{'<w:jc w:val=' + chr(34) + 'both' + chr(34) + '/>' if k['both'] else ''}</w:pPr></w:style>"
        f'<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:pPr><w:spacing w:before="0" w:after="280" w:line="264" w:lineRule="auto"/>{middle or "<w:jc w:val=" + chr(34) + "left" + chr(34) + "/>"}</w:pPr>'
        f'<w:rPr><w:b/><w:color w:val="{k["color"]}"/>{size(k["title"])}</w:rPr></w:style>'
        f'<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:spacing w:before="280" w:after="100" w:line="264" w:lineRule="auto"/><w:jc w:val="left"/><w:outlineLvl w:val="0"/></w:pPr>'
        f'<w:rPr><w:b/><w:color w:val="{k["color"]}"/>{size(k["head"])}</w:rPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="ListParagraph"><w:name w:val="List Paragraph"/><w:basedOn w:val="Normal"/><w:qFormat/><w:pPr><w:spacing w:after="60"/><w:ind w:left="720" w:hanging="360"/><w:jc w:val="left"/></w:pPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="Footer"><w:name w:val="footer"/><w:basedOn w:val="Normal"/><w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/><w:jc w:val="center"/></w:pPr>'
        f"<w:rPr>{size(20)}</w:rPr></w:style></w:styles>"
    )


def _numbers(lists: int) -> str:
    level = lambda kind, mark, font: f'<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="{kind}"/><w:lvlText w:val="{mark}"/><w:lvlJc w:val="left"/><w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr>{font}</w:lvl>'  # noqa: E731
    return (
        f'{HEAD}<w:numbering {NS}><w:abstractNum w:abstractNumId="0"><w:multiLevelType w:val="hybridMultilevel"/>{level("bullet", "•", "")}</w:abstractNum>'
        f'<w:abstractNum w:abstractNumId="1"><w:multiLevelType w:val="hybridMultilevel"/>{level("decimal", "%1.", "")}</w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>'
        # Every numbered list starts at 1 again.
        + "".join(f'<w:num w:numId="{n + 2}"><w:abstractNumId w:val="1"/><w:lvlOverride w:ilvl="0"><w:startOverride w:val="1"/></w:lvlOverride></w:num>' for n in range(lists))
        + "</w:numbering>"
    )


def _run(text: str, look: str = "") -> str:
    return f'<w:r>{f"<w:rPr>{look}</w:rPr>" if look else ""}<w:t xml:space="preserve">{tex.clean(text)}</w:t></w:r>'


def _line(text: str, look: str = "") -> str:
    out = ""
    for kind, piece in write.spans(text):
        if kind == "m":
            out += tex.omml(piece)
        elif kind:
            out += _line(piece, look + ("<w:b/>" if kind == "b" else "<w:i/>")) if piece != text else _run(piece, look)
        else:
            out += _run(piece, look)
    return out


def _para(inside: str, style: str = "", more: str = "") -> str:
    look = (f'<w:pStyle w:val="{style}"/>' if style else "") + more
    return f"<w:p>{f'<w:pPr>{look}</w:pPr>' if look else ''}{inside}</w:p>"


def equation(latex: str) -> str:
    return _para(tex.display(latex), more='<w:spacing w:before="80" w:after="160"/>')


def _pack(body: str, style: str, title: str = "", lists: int = 0) -> bytes:
    files = {
        "[Content_Types].xml": f'{HEAD}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
        f'<Override PartName="/word/document.xml" ContentType="{_WORD}.document.main+xml"/><Override PartName="/word/styles.xml" ContentType="{_WORD}.styles+xml"/><Override PartName="/word/settings.xml" ContentType="{_WORD}.settings+xml"/>'
        f'<Override PartName="/word/numbering.xml" ContentType="{_WORD}.numbering+xml"/><Override PartName="/word/footer1.xml" ContentType="{_WORD}.footer+xml"/><Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/></Types>',
        "_rels/.rels": f'{HEAD}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="{_OFFICE}/officeDocument" Target="word/document.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/></Relationships>',
        "docProps/core.xml": f'{HEAD}<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>{tex.clean(title)}</dc:title></cp:coreProperties>',
        "word/_rels/document.xml.rels": f'{HEAD}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(f'<Relationship Id="rId{n}" Type="{_OFFICE}/{kind}" Target="{name}"/>' for n, (kind, name) in enumerate((("styles", "styles.xml"), ("settings", "settings.xml"), ("numbering", "numbering.xml"), ("footer", "footer1.xml")), 1))
        + "</Relationships>",
        "word/styles.xml": _styles(style),
        "word/numbering.xml": _numbers(lists),
        "word/settings.xml": f'{HEAD}<w:settings {NS}><w:compat><w:compatSetting w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/office/word" w:val="15"/></w:compat></w:settings>',
        "word/footer1.xml": f'{HEAD}<w:ftr {NS}><w:p><w:pPr><w:pStyle w:val="Footer"/></w:pPr><w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> PAGE </w:instrText></w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>1</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p></w:ftr>',
        "word/document.xml": f"{HEAD}<w:document {NS}><w:body>{body}"
        '<w:sectPr><w:footerReference w:type="default" r:id="rId4"/><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="720" w:footer="720" w:gutter="0"/></w:sectPr></w:body></w:document>',
    }
    out = BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(name, text)
    return out.getvalue()


def paper(made: dict, *, empty: bool = False) -> bytes:
    """The whole text. empty: title and headings only, with a named place for every part."""
    body, lists, before = _para(_run(made["title"]), "Title"), 0, ""
    for k, part in enumerate(made["parts"], 1):
        if made["headings"]:
            body += _para(_run(part["heading"]), "Heading1")
        if empty:
            body += _para(f'<w:bookmarkStart w:id="{k}" w:name="part{k}"/>{_run(MARK)}<w:bookmarkEnd w:id="{k}"/>')
            continue
        before = ""
        for b in write.blocks(part["text"]):
            if b["kind"] == "eq":
                body += equation(b["text"])
            elif b["kind"] in ("li", "ol"):
                lists += b["kind"] == "ol" and before != "ol"
                body += _para(_line(b["text"]), "ListParagraph", f'<w:numPr><w:ilvl w:val="0"/><w:numId w:val="{1 if b["kind"] == "li" else lists + 1}"/></w:numPr>')
            else:
                body += _para(_line(b["text"]))
            before = b["kind"]
    return _pack(body, made["style"], made["title"], lists)


def begun(data: bytes) -> tuple[bytes, list[dict]]:
    """For Google Docs: the text with its paragraphs only begun, and what is still to be
    typed. Title, headings and equations are there at once."""
    from lxml import etree

    w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    with zipfile.ZipFile(BytesIO(data)) as z:
        files = {name: z.read(name) for name in z.namelist()}
    doc, spots = etree.fromstring(files["word/document.xml"]), []
    for p in doc.iterfind(f"{w}body/{w}p"):
        style = p.find(f"{w}pPr/{w}pStyle")
        if style is not None and style.get(f"{w}val") in ("Title", "Heading1"):
            continue
        for run in p.findall(f"{w}r"):
            words = run.find(f"{w}t")
            if words is None or (parts := google.split(words.text or "", 3)) is None:
                continue
            spots.append(google.spot(len(spots), parts[1]))
            if parts[2]:
                after = copy.deepcopy(run)
                after.find(f"{w}t").text = parts[2]
                run.addnext(after)
            block = copy.deepcopy(run)
            block.find(f"{w}t").text = google.BLOCK
            look = block.find(f"{w}rPr")
            if look is None:
                look = block.makeelement(f"{w}rPr", {})
                block.insert(0, look)
            look.append(look.makeelement(f"{w}color", {f"{w}val": spots[-1]["color"].upper()}))
            run.addnext(block)
            words.text = parts[0]
    files["word/document.xml"] = etree.tostring(doc, xml_declaration=True, encoding="UTF-8", standalone=True)
    out = BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in files.items():
            z.writestr(name, content)
    return out.getvalue(), spots


def one_equation(latex: str, style: str) -> bytes:
    """A file with nothing but this equation, for Word to take in."""
    return _pack(equation(latex), style)
