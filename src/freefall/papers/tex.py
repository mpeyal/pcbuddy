"""LaTeX maths to what Word uses (`omml`), and to a line of plain text (`plain`).

Only maths as Claude writes it in a text: fractions, roots, powers, sums, matrices,
Greek. What is not known here stays readable as its own name; nothing raises."""

from __future__ import annotations

import re
from html import escape

_TOKEN = re.compile(r"\\[a-zA-Z]+\*?|\\.|[{}^_&']|\s+|\d+(?:[.,]\d+)*|.", re.S)
GREEK = dict(
    alpha="α", beta="β", gamma="γ", delta="δ", epsilon="ϵ", varepsilon="ε", zeta="ζ", eta="η", theta="θ", vartheta="ϑ", iota="ι", kappa="κ",
    lambda_="λ", mu="μ", nu="ν", xi="ξ", pi="π", varpi="ϖ", rho="ρ", varrho="ϱ", sigma="σ", varsigma="ς", tau="τ", upsilon="υ", phi="ϕ",
    varphi="φ", chi="χ", psi="ψ", omega="ω", Gamma="Γ", Delta="Δ", Theta="Θ", Lambda="Λ", Xi="Ξ", Pi="Π", Sigma="Σ", Upsilon="Υ", Phi="Φ",
    Psi="Ψ", Omega="Ω",
)
SIGNS = {
    **{k.rstrip("_"): v for k, v in GREEK.items()},
    **dict(
        cdot="⋅", times="×", div="÷", pm="±", mp="∓", ast="∗", star="⋆", circ="∘", bullet="∙", oplus="⊕", otimes="⊗", leq="≤", le="≤", geq="≥",
        ge="≥", neq="≠", ne="≠", approx="≈", equiv="≡", sim="∼", simeq="≃", cong="≅", propto="∝", ll="≪", gg="≫", to="→", rightarrow="→",
        leftarrow="←", Rightarrow="⇒", Leftarrow="⇐", Leftrightarrow="⇔", leftrightarrow="↔", longrightarrow="⟶", longleftarrow="⟵", mapsto="↦",
        implies="⟹", iff="⟺", uparrow="↑", downarrow="↓", rightleftharpoons="⇌", infty="∞", partial="∂", nabla="∇", forall="∀", exists="∃",
        nexists="∄", emptyset="∅", varnothing="∅", notin="∉", subset="⊂", supset="⊃", subseteq="⊆", supseteq="⊇", cup="∪", cap="∩",
        setminus="∖", land="∧", wedge="∧", lor="∨", vee="∨", neg="¬", lnot="¬", hbar="ℏ", ell="ℓ", Re="ℜ", Im="ℑ", aleph="ℵ", angle="∠",
        degree="°", prime="′", dots="…", ldots="…", cdots="⋯", vdots="⋮", ddots="⋱", langle="⟨", rangle="⟩", lceil="⌈", rceil="⌉",
        lfloor="⌊", rfloor="⌋", lvert="|", rvert="|", vert="|", mid="∣", lVert="‖", rVert="‖", Vert="‖", parallel="∥", perp="⊥", therefore="∴",
        because="∵", square="□", triangle="△", top="⊤", vdash="⊢", models="⊨", asymp="≍", doteq="≐", dagger="†", backslash="∖", lbrace="{",
        rbrace="}", colon=":", surd="√", checkmark="✓",
    ),
}
SIGNS["in"] = "∈"
SIGNS["ni"] = "∋"
SPACES = {",": "\u2009", ":": "\u2005", ";": "\u2004", " ": " ", "quad": "\u2003", "qquad": "\u2003\u2003", "!": "", "thinspace": "\u2009", "enspace": "\u2002", "~": " "}
NARY = dict(sum="∑", prod="∏", coprod="∐", int="∫", iint="∬", iiint="∭", oint="∮", bigcup="⋃", bigcap="⋂", bigoplus="⨁", bigotimes="⨂")
WORDS = {"sin", "cos", "tan", "cot", "sec", "csc", "sinh", "cosh", "tanh", "coth", "arcsin", "arccos", "arctan", "log", "ln", "lg", "exp", "det", "dim", "ker", "deg", "arg", "hom", "gcd", "Pr"}
UNDER = {"lim", "max", "min", "sup", "inf", "limsup", "liminf", "argmax", "argmin"}
ACCENTS = dict(hat="\u0302", widehat="\u0302", tilde="\u0303", widetilde="\u0303", vec="\u20d7", dot="\u0307", ddot="\u0308", bar="\u0305", check="\u030c", acute="\u0301", grave="\u0300", breve="\u0306", overrightarrow="\u20d7")
PLAIN_WORDS = {"text", "textrm", "textit", "textbf", "textnormal", "mbox", "hbox"}
UPRIGHT = {"mathrm", "operatorname", "operatorname*", "rm", "mathsf", "mathtt", "mathit"}
OPEN, CLOSE = "([{⟨⌈⌊|‖", ")]}⟩⌉⌋|‖"
DOUBLE = str.maketrans("CHNPQRZ", "ℂℍℕℙℚℝℤ")
RELATIONS = set("=≠≈≡∼≃≅<>≤≥≪≫→⇒⇔⟹⟺∝,;")
SUP = dict(zip("0123456789+-−=()ni", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻⁼⁽⁾ⁿⁱ"))
SUB = dict(zip("0123456789+-−=()aeoxhklmnpstijruv", "₀₁₂₃₄₅₆₇₈₉₊₋₋₌₍₎ₐₑₒₓₕₖₗₘₙₚₛₜᵢⱼᵣᵤᵥ"))


class _Parser:
    def __init__(self, tex: str):
        self.t = _TOKEN.findall(tex)
        self.i = 0
        self.depth = 0

    def peek(self) -> str:
        while self.i < len(self.t) and self.t[self.i].isspace():
            self.i += 1
        return self.t[self.i] if self.i < len(self.t) else ""

    def next(self) -> str:
        x = self.peek()
        self.i += 1
        return x

    def raw(self) -> str:
        """The text in {...}, as it is."""
        if self.peek() != "{":
            return self.next()
        self.i += 1
        out, depth = "", 1
        while self.i < len(self.t):
            x = self.t[self.i]
            self.i += 1
            depth += (x == "{") - (x == "}")
            if not depth:
                break
            out += x
        return out

    def row(self, stop=()) -> list:
        out: list = []
        while (x := self.peek()) and x not in stop:
            if x in "}&" or x == "\\\\":
                if not stop:
                    self.i += 1  # one too many
                    continue
                break
            out += self.scripts(self.atom())
        return out

    def group(self) -> list:
        """One argument: {...} or a single thing."""
        if self.peek() == "{":
            self.i += 1
            out = self.row(("}",))
            if self.peek() == "}":
                self.i += 1
            return out
        return self.atom() if self.peek() and self.peek() not in "}&^_" else []

    def scripts(self, base: list) -> list:
        sub = sup = None
        while (x := self.peek()) in ("^", "_", "'"):
            self.i += 1
            if x == "'":
                sup = (sup or []) + [("r", "′", "")]
            elif x == "^":
                sup = (sup or []) + self.group()
            else:
                sub = (sub or []) + self.group()
        head = base[-1] if base else None
        if head and head[0] == "nary":
            over = []
            while (y := self.peek()) and y not in ("}", "&", "\\\\", "\\right", "\\end") and not (y in RELATIONS or SIGNS.get(y[1:], "") in RELATIONS):
                over += self.scripts(self.atom())
            return [("nary", head[1], sub, sup, over)]
        if sub is None and sup is None:
            return base
        if head and head[0] == "word" and head[2] and sub is not None:
            return [("lim", [head], sub), *([("sup", [], sup)] if sup else [])]
        return base[:-1] + [("script", base[-1:], sub, sup)]

    def atom(self) -> list:
        self.depth += 1
        try:
            return self._atom() if self.depth < 60 else [("r", self.next(), "")]
        finally:
            self.depth -= 1

    def _atom(self) -> list:
        x = self.next()
        if x == "{":
            self.i -= 1
            return self.group()
        if not x.startswith("\\") or len(x) < 2:
            return [("r", {"-": "−", "*": "∗", "~": " "}.get(x, x), "")]
        name = x[1:]
        if name in SPACES:
            return [("r", SPACES[name], "")] if SPACES[name] else []
        if name in ("frac", "dfrac", "tfrac", "cfrac"):
            return [("frac", self.group(), self.group())]
        if name in ("binom", "dbinom", "tbinom"):
            return [("d", "(", ")", [("stack", self.group(), self.group())])]
        if name == "sqrt":
            deg = None
            if self.peek() == "[":
                self.i += 1
                deg = self.row(("]",))
                self.next()
            return [("rad", deg, self.group())]
        if name in NARY:
            if self.peek() in ("\\limits", "\\nolimits"):
                self.i += 1
            return [("nary", NARY[name], None, None, [])]
        if name in PLAIN_WORDS:
            return [("r", self.raw(), "text")]
        if name in UPRIGHT:
            return [("r", re.sub(r"\\[,;: ]|~", " ", self.raw()).replace("\\", ""), "p")]
        if name in ("mathbf", "boldsymbol", "bm", "pmb", "bf"):
            return [("bold", self.group())]
        if name in ("mathbb",):
            return [("r", self.raw().translate(DOUBLE), "p")]
        if name in ("mathcal", "mathscr", "mathfrak", "displaystyle", "textstyle", "limits", "nolimits", "left.", "phantom", "boxed", "ensuremath"):
            return self.group() if self.peek() == "{" else []
        if name in WORDS or name in UNDER:
            return [("word", name, name in UNDER)]
        if name in ACCENTS:
            return [("acc", ACCENTS[name], self.group())]
        if name in ("overline", "underline"):
            return [("bar", "top" if name[0] == "o" else "bot", self.group())]
        if name in ("overbrace", "underbrace"):
            return self.group()
        if name in ("overset", "stackrel", "underset"):
            above, base = self.group(), self.group()
            return [("lim" if name == "underset" else "upp", base, above)]
        if name in ("left", "bigl", "Bigl", "biggl", "Biggl", "big", "Big", "bigg", "Bigg"):
            beg = self._mark()
            if name != "left":
                return [("r", beg, "")]
            rows = [self.row(("\\right", "\\middle"))]
            while self.peek() == "\\middle":
                self.i += 1
                rows[-1].append(("r", self._mark(), ""))
                rows[-1] += self.row(("\\right", "\\middle"))
            end = ""
            if self.peek() == "\\right":
                self.i += 1
                end = self._mark()
            return [("d", beg, end, rows[0])]
        if name in ("right", "bigr", "Bigr", "biggr", "Biggr", "middle"):
            return [("r", self._mark(), "")]
        if name == "begin":
            return self._table(self.raw())
        if name in ("end", "label"):
            self.raw()
            return []
        if name == "tag":
            return [("r", "\u2003(" + self.raw() + ")", "text")]
        if name == "not":
            made = self.atom()
            return [("r", {"=": "≠", "∈": "∉"}.get(made[0][1], str(made[0][1]) + "\u0338"), "")] if made and made[0][0] == "r" else made
        if name in SIGNS:
            return [("r", SIGNS[name], "")]
        if len(name) == 1 and not name.isalpha():
            return [("r", {"|": "‖"}.get(name, name), "")]
        return [("r", name.rstrip("*"), "p")]

    def _mark(self) -> str:
        x = self.next()
        return "" if x == "." else SIGNS.get(x[1:], {"\\|": "‖"}.get(x, x.lstrip("\\"))) if x.startswith("\\") else x

    def _table(self, kind: str) -> list:
        kind = kind.rstrip("*")
        if kind == "array":
            self.raw()
        rows: list = [[[]]]
        while (x := self.peek()) and x != "\\end":
            if x == "&":
                self.i += 1
                rows[-1].append([])
            elif x == "\\\\":
                self.i += 1
                rows.append([[]])
            elif x == "\\hline":
                self.i += 1
            else:
                at = self.i
                rows[-1][-1] += self.row(("\\end", "&", "\\\\"))
                if self.i == at:
                    self.i += 1
        if self.peek() == "\\end":
            self.i += 1
            self.raw()
        rows = [r for r in rows if any(r)] or [[[]]]
        if kind in ("aligned", "align", "split", "gathered", "gather", "equation", "eqnarray", "multline"):
            lines = [[n for cell in r for n in cell] for r in rows]
            return lines[0] if len(lines) == 1 else [("lines", lines)]
        made = ("m", rows)
        marks = {"pmatrix": "()", "bmatrix": "[]", "Bmatrix": "{}", "vmatrix": "||", "Vmatrix": "‖‖", "cases": "{ "}.get(kind)
        return [("d", marks[0], marks[1].strip(), [made])] if marks else [made]


def parse(tex: str) -> list:
    return _Parser(tex.strip()).row()


def rows(tex: str) -> list[list]:
    """The lines of an equation that has several."""
    made = parse(tex)
    return made[0][1] if len(made) == 1 and made[0][0] == "lines" else [made]


# To Word.

_FONT = '<w:rPr><w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math"/></w:rPr>'


def clean(text: str) -> str:
    """Text that may stand in a Word file."""
    return escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", "", text), quote=True)


def _run(text: str, style: str = "") -> str:
    look = {"p": '<m:rPr><m:sty m:val="p"/></m:rPr>', "b": '<m:rPr><m:sty m:val="bi"/></m:rPr>', "text": "<m:rPr><m:nor/></m:rPr>"}.get(style, "")
    return f'<m:r>{look}{_FONT}<m:t xml:space="preserve">{clean(text)}</m:t></m:r>'


def _box(tag: str, nodes: list | None, bold: bool = False) -> str:
    return f"<m:{tag}>{_row(nodes or [], bold) or _run(chr(0x200b))}</m:{tag}>"  # an empty one would show a dotted square


def _row(nodes: list, bold: bool = False) -> str:
    out = ""
    for k, n in enumerate(nodes):
        kind = n[0]
        if kind == "r":
            out += _run(n[1], n[2] or ("b" if bold else ""))
        elif kind == "word":
            after = nodes[k + 1] if k + 1 < len(nodes) else None
            out += _run(n[1] + ("" if after is None or after[0] == "r" and after[1][:1] in OPEN or after[0] == "d" else "\u2009"), "p")
        elif kind == "bold":
            out += _row(n[1], True)
        elif kind == "frac":
            out += f"<m:f>{_box('num', n[1], bold)}{_box('den', n[2], bold)}</m:f>"
        elif kind == "stack":
            out += f'<m:f><m:fPr><m:type m:val="noBar"/></m:fPr>{_box("num", n[1])}{_box("den", n[2])}</m:f>'
        elif kind == "rad":
            hide = "" if n[1] else '<m:radPr><m:degHide m:val="1"/></m:radPr>'
            out += f"<m:rad>{hide}{_box('deg', n[1]) if n[1] else '<m:deg/>'}{_box('e', n[2], bold)}</m:rad>"
        elif kind == "script":
            tag = "sSubSup" if n[2] is not None and n[3] is not None else "sSub" if n[2] is not None else "sSup"
            out += f"<m:{tag}>{_box('e', n[1], bold)}{_box('sub', n[2]) if n[2] is not None else ''}{_box('sup', n[3]) if n[3] is not None else ''}</m:{tag}>"
        elif kind == "sup":
            out += f"<m:sSup>{_box('e', n[1])}{_box('sup', n[2])}</m:sSup>"
        elif kind == "nary":
            place = "subSup" if n[1] in "∫∬∭∮" else "undOvr"
            hide = "".join(f'<m:{h}Hide m:val="1"/>' for h, v in (("sub", n[2]), ("sup", n[3])) if v is None)
            out += (
                f'<m:nary><m:naryPr><m:chr m:val="{n[1]}"/><m:limLoc m:val="{place}"/>{hide}</m:naryPr>'
                f"{_box('sub', n[2]) if n[2] is not None else '<m:sub/>'}{_box('sup', n[3]) if n[3] is not None else '<m:sup/>'}{_box('e', n[4], bold)}</m:nary>"
            )
        elif kind == "d":
            out += f'<m:d><m:dPr><m:begChr m:val="{clean(n[1])}"/><m:endChr m:val="{clean(n[2])}"/></m:dPr>{_box("e", n[3], bold)}</m:d>'
        elif kind == "acc":
            out += f'<m:acc><m:accPr><m:chr m:val="{n[1]}"/></m:accPr>{_box("e", n[2], bold)}</m:acc>'
        elif kind == "bar":
            out += f'<m:bar><m:barPr><m:pos m:val="{n[1]}"/></m:barPr>{_box("e", n[2], bold)}</m:bar>'
        elif kind in ("lim", "upp"):
            tag = "limLow" if kind == "lim" else "limUpp"
            out += f"<m:{tag}>{_box('e', n[1], bold)}{_box('lim', n[2])}</m:{tag}>"
        elif kind == "m":
            wide = max(len(r) for r in n[1])
            out += "<m:m>" + "".join("<m:mr>" + "".join(_box("e", r[c] if c < len(r) else [], bold) for c in range(wide)) + "</m:mr>" for r in n[1]) + "</m:m>"
        elif kind == "lines":
            out += "<m:eqArr>" + "".join(_box("e", r, bold) for r in n[1]) + "</m:eqArr>"
    return out


def omml(tex: str) -> str:
    """One piece of maths inside a line."""
    return f"<m:oMath>{_row(parse(tex)) or _run(chr(0x200b))}</m:oMath>"


def display(tex: str) -> str:
    """An equation on its own; several lines stay below each other."""
    return "<m:oMathPara>" + "".join(f"<m:oMath>{_row(r) or _run(chr(0x200b))}</m:oMath>" for r in rows(tex)) + "</m:oMathPara>"


# To plain text.


def _small(text: str, chars: dict, mark: str) -> str:
    if text and all(c in chars for c in text):
        return "".join(chars[c] for c in text)
    return mark + (text if len(text) == 1 or text.isalnum() else f"({text})")


def _line(nodes: list | None) -> str:
    out = ""
    for n in nodes or []:
        kind = n[0]
        if kind == "r":
            out += f" {n[1]} " if n[1] in RELATIONS - set(",;") else n[1]
        elif kind == "word":
            out += n[1] + " "
        elif kind == "bold":
            out += _line(n[1])
        elif kind in ("frac", "stack"):
            a, b = (t if re.fullmatch(r"[\w.]*[^\s]?", t) else f"({t})" for t in (_line(n[1]).strip(), _line(n[2]).strip()))
            out += f"{a}/{b}"
        elif kind == "rad":
            t = _line(n[2]).strip()
            out += "√" + (t if len(t) == 1 else f"({t})")
        elif kind == "script":
            out += _line(n[1]) + (_small(_line(n[2]).strip(), SUB, "_") if n[2] else "") + (_small(_line(n[3]).strip(), {**SUP, "′": "′"}, "^") if n[3] else "")
        elif kind == "sup":
            out += _small(_line(n[2]).strip(), SUP, "^")
        elif kind == "nary":
            out += n[1] + (_small(_line(n[2]).strip(), SUB, "_") if n[2] else "") + (_small(_line(n[3]).strip(), SUP, "^") if n[3] else "") + " " + _line(n[4])
        elif kind == "d":
            out += n[1] + _line(n[3]).strip() + n[2]
        elif kind == "acc":
            t = _line(n[2])
            out += t[:1] + n[1] + t[1:]
        elif kind == "bar":
            out += _line(n[2])
        elif kind in ("lim", "upp"):
            out += _line(n[1]).strip() + _small(_line(n[2]).strip(), SUB if kind == "lim" else SUP, "_" if kind == "lim" else "^") + " "
        elif kind == "m":
            out += "; ".join(", ".join(_line(c).strip() for c in r) for r in n[1])
        elif kind == "lines":
            out += "; ".join(_line(r).strip() for r in n[1])
    return out


def plain(tex: str) -> str:
    return re.sub(r" {2,}", " ", _line(parse(tex))).strip()
