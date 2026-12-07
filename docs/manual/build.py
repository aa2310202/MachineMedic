#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Build the MachineMedic Manual: docs/manual/src/*.md  ->  manual.html  ->  MachineMedic-Manual.pdf

    python docs/manual/build.py [--html-only] [--draft]

The chapters are Markdown with a few block commands (``::: fig``, ``::: screens``, ``::: shot``, ``::: table``,
``::: note`` ...; see README.md in this folder).  This script numbers chapters, sections, figures and tables,
resolves the ``{@id}`` cross references, writes the table of contents and prints the page to PDF with the print
engine of Microsoft Edge or Google Chrome (two passes: the second one knows the page numbers).  A last step with
PyMuPDF puts the full-bleed artwork (cover, part openers, chapter bands) onto its pages.

Needs: Python 3.10+, the packages in requirements.txt (markdown, Pillow, PyMuPDF) and Edge or Chrome.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import os
import re
import shlex
import subprocess
import sys

import fitz                      # PyMuPDF
import markdown
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SRC = os.path.join(HERE, "src")
GEN = os.path.join(HERE, "img", "_gen")
PDF_NAME = "MachineMedic-Manual.pdf"

TITLE = "MachineMedic Manual"
AUTHOR = "Abdullah Abubaker Almubark"
FW_VERSION = "1.4.0"
APP_VERSION = "1.4.0"
EDITION = "First edition, December 2026"

# The book: ("part", roman, title, blurb) | ("chapter", file) | ("appendix", file) | ("front", file)
BOOK = [
    ("front", "00-about.md"),
    ("part", "I", "The System",
     "What MachineMedic is, what is inside the case, and how it turns vibration and sound into numbers."),
    ("chapter", "01-introduction.md"),
    ("chapter", "02-hardware.md"),
    ("chapter", "03-how-it-works.md"),
    ("part", "II", "Using the Device",
     "The knob, the screens and the menus; mounting, measuring, analysing and looking after the instrument."),
    ("chapter", "04-getting-started.md"),
    ("chapter", "05-controls.md"),
    ("chapter", "06-live-screens.md"),
    ("chapter", "07-menus.md"),
    ("chapter", "08-measuring.md"),
    ("chapter", "09-manual-analysis.md"),
    ("chapter", "10-automatic-diagnostic.md"),
    ("chapter", "11-calibration.md"),
    ("chapter", "12-care.md"),
    ("part", "III", "The Dashboard",
     "MachineMedic Desktop page by page, the Test Bench, the console and the command line."),
    ("chapter", "13-desktop.md"),
    ("chapter", "14-analysis-pages.md"),
    ("chapter", "15-test-bench.md"),
    ("chapter", "16-other-pages.md"),
    ("chapter", "17-console.md"),
    ("part", "IV", "How Everything Interacts",
     "One protocol on two links: what travels between the device and the dashboard, and when."),
    ("chapter", "18-interaction.md"),
    ("part", "", "Appendices", "Specifications, settings, commands, fault rules, troubleshooting and terms."),
    ("appendix", "a-specifications.md"),
    ("appendix", "b-settings.md"),
    ("appendix", "c-commands.md"),
    ("appendix", "d-faults.md"),
    ("appendix", "e-troubleshooting.md"),
    ("appendix", "f-building.md"),
    ("appendix", "g-glossary.md"),
]

MM = 72 / 25.4                    # points per millimetre
PAGE_W, PAGE_H = 210 * MM, 297 * MM
BAND_H = (22 + 46) * MM           # chapter band: top margin + .ch-open height (manual.css)
NAVY = (0x0e / 255, 0x1b / 255, 0x2a / 255)
SKY = (0x4b / 255, 0xa3 / 255, 0xff / 255)


class BuildError(Exception):
    pass


# --------------------------------------------------------------------------- markdown helpers
def _md() -> markdown.Markdown:
    return markdown.Markdown(extensions=["tables", "attr_list", "fenced_code", "def_list", "sane_lists",
                                         "md_in_html"], output_format="html5")


def md_block(text: str) -> str:
    out = _md().convert(text)
    # A pipe inside a code span of a table cell is written "\|"; the table extension keeps the backslash there.
    return re.sub(r"<code>[^<]*</code>", lambda m: m.group(0).replace("\\|", "|"), out)


def md_inline(text: str) -> str:
    out = _md().convert(text.strip())
    out = re.sub(r"^<p>(.*)</p>$", r"\1", out.strip(), flags=re.S)
    return out.replace("</p>\n<p>", "<br>")


def inline_marks(text: str) -> str:
    """[[Menu ▸ Item]] -> menu path; ((text)) -> text as shown on the device screen."""
    def one_line(m: re.Match) -> str:
        return " ".join(m.group(1).split())

    text = re.sub(r"\[\[(.+?)\]\]", lambda m: f'<span class="path">{one_line(m)}</span>', text, flags=re.S)
    text = re.sub(r"\(\((.+?)\)\)", lambda m: f'<span class="oled-t">{one_line(m)}</span>', text, flags=re.S)
    return text


def esc(s: str) -> str:
    return html.escape(s, quote=True)


def css_str(s: str) -> str:
    """A CSS string literal that is safe whatever the file encoding."""
    out = []
    for ch in s:
        if ch in '"\\':
            out.append("\\" + ch)
        elif ord(ch) > 126:
            out.append(f"\\{ord(ch):X} ")
        else:
            out.append(ch)
    return '"' + "".join(out) + '"'


# --------------------------------------------------------------------------- the book model
class Book:
    def __init__(self) -> None:
        self.refs: dict[str, tuple[str, str]] = {}       # id -> (label, kind)
        self.toc: list[dict] = []                         # {level, num, title, id}
        self.page_css: list[str] = []
        self.bleeds: list[tuple[str, str]] = []           # (id, html of a full-bleed page)
        self.chapter_ids: list[str] = []
        self.body: list[str] = []
        self.counts = {"fig": 0, "tab": 0, "shots": 0, "screens": 0}

    def register(self, ident: str, label: str, kind: str) -> None:
        if ident in self.refs:
            raise BuildError(f"duplicate id '{ident}'")
        self.refs[ident] = (label, kind)


class Chapter:
    def __init__(self, book: Book, kind: str, num: str, path: str) -> None:
        self.book, self.kind, self.num, self.path = book, kind, num, path
        self.fig = self.tab = self.sec = self.eq = 0
        self.blocks: dict[str, str] = {}
        self.lead = ""
        self.sections: list[tuple[str, str, str]] = []    # (num, title, id)

    # ---- numbering
    def next_fig(self, ident: str) -> str:
        self.fig += 1
        label = f"Figure {self.num}.{self.fig}" if self.num else f"Figure {self.fig}"
        if ident and ident != "-":
            self.book.register(ident, label, "fig")
        self.book.counts["fig"] += 1
        return label

    def next_tab(self, ident: str) -> str:
        self.tab += 1
        label = f"Table {self.num}.{self.tab}" if self.num else f"Table {self.tab}"
        if ident and ident != "-":
            self.book.register(ident, label, "tab")
        self.book.counts["tab"] += 1
        return label

    # ---- block commands
    def put(self, html_text: str) -> str:
        key = f"@@BLOCK{len(self.blocks)}@@"
        self.blocks[key] = html_text
        return f"\n\n{key}\n\n"

    def img_size(self, src: str) -> tuple[int, int]:
        p = os.path.join(HERE, src)
        if not os.path.exists(p):
            raise BuildError(f"{self.path}: image not found: {src}")
        with Image.open(p) as im:
            return im.size

    def block(self, name: str, args: list[str], body: list[str]) -> str:
        opts = {}
        pos = []
        for a in args:
            if "=" in a and not a.startswith("="):
                k, v = a.split("=", 1)
                opts[k] = v
            else:
                pos.append(a)
        fn = getattr(self, "b_" + name, None)
        if fn is None:
            raise BuildError(f"{self.path}: unknown block ':::{name}'")
        return fn(pos, opts, body)

    @staticmethod
    def _split(body: list[str]) -> tuple[list[str], str]:
        if "---" in body:
            i = body.index("---")
            return [x for x in body[:i] if x.strip()], "\n".join(body[i + 1:]).strip()
        return [], "\n".join(body).strip()

    def _caption(self, ident: str, text: str) -> str:
        if ident == "-":
            return f"<figcaption>{md_inline(inline_marks(text))}</figcaption>" if text else ""
        label = self.next_fig(ident)
        return f"<figcaption><b>{label}</b> {md_inline(inline_marks(text))}</figcaption>"

    @staticmethod
    def _width(opts: dict) -> str:
        w = opts.get("w")
        return f' style="width:{w}%;margin-left:auto;margin-right:auto"' if w else ""

    def b_lead(self, pos, opts, body) -> str:
        self.lead = md_inline(inline_marks("\n".join(body)))
        return ""

    def b_fig(self, pos, opts, body) -> str:
        ident, src = pos[0], pos[1]
        self.img_size(src) if not src.endswith(".svg") else None
        if not os.path.exists(os.path.join(HERE, src)):
            raise BuildError(f"{self.path}: figure not found: {src}")
        cls = "fig " + opts.get("class", "")
        anchor = f' id="{ident}"' if ident != "-" else ""
        cap = self._caption(ident, "\n".join(body).strip())
        inner = f'<img class="art" src="{esc(src)}" alt="">{cap}'
        if "sideways" in cls:                      # a landscape drawing turned to fill a portrait page
            inner = f'<div class="rot">{inner}</div>'
        return self.put(f'<figure class="{cls.strip()}"{anchor}{self._width(opts)}>{inner}</figure>')

    def b_screens(self, pos, opts, body) -> str:
        ident = pos[0]
        items, caption = self._split(body)
        cols = int(opts.get("cols", min(3, len(items))))
        cells = []
        letters = "abcdefghijklmnop"
        for i, line in enumerate(items):
            name, _, lab = (x.strip() for x in line.partition("|"))
            src = f"img/device/{name}.png"
            self.img_size(src)
            kind = "tft" if name.startswith("tft_") else "oled"
            tag = f"<b>({letters[i]})</b>" if len(items) > 1 and opts.get("letters", "1") != "0" else ""
            sl = f'<div class="sl">{tag}{md_inline(inline_marks(lab))}</div>' if (lab or tag) else ""
            cells.append(f'<div class="scr {kind}"><div class="bezel"><img src="{src}" alt=""></div>{sl}</div>')
            self.book.counts["screens"] += 1
        cw = opts.get("cw", "46" if cols >= 3 else "56")
        anchor = f' id="{ident}"' if ident != "-" else ""
        cap = self._caption(ident, caption)
        grid = f'<div class="screens" style="grid-template-columns:repeat({cols},{cw}mm)">{"".join(cells)}</div>'
        return self.put(f'<figure class="fig"{anchor}>{grid}{cap}</figure>')

    def b_gallery(self, pos, opts, body) -> str:
        """Several pictures side by side: lines 'src | label', then '---' and the caption."""
        ident = pos[0]
        items, caption = self._split(body)
        cols = int(opts.get("cols", len(items)))
        letters = "abcdefghijklmnop"
        cells = []
        for i, line in enumerate(items):
            src, _, lab = (x.strip() for x in line.partition("|"))
            if not os.path.exists(os.path.join(HERE, src)):
                raise BuildError(f"{self.path}: picture not found: {src}")
            tag = f"<b>({letters[i]})</b>" if len(items) > 1 else ""
            sl = f'<div class="sl">{tag}{md_inline(inline_marks(lab))}</div>' if (lab or tag) else ""
            frame = ' class="framed"' if opts.get("frame") == "1" else ""
            if src.startswith("img/device/"):
                frame = ' class="bezel"'
            cells.append(f'<div class="gal"><img{frame} src="{esc(src)}" alt="">{sl}</div>')
        anchor = f' id="{ident}"' if ident != "-" else ""
        cap = self._caption(ident, caption)
        tracks = (" ".join(f"{w}fr" for w in opts["widths"].split(",")) if "widths" in opts
                  else f"repeat({cols},1fr)")
        grid = (f'<div class="gallery" style="grid-template-columns:{tracks};'
                f'gap:{opts.get("gap", "5")}mm">{"".join(cells)}</div>')
        return self.put(f'<figure class="fig"{anchor}{self._width(opts)}>{grid}{cap}</figure>')

    def b_shot(self, pos, opts, body) -> str:
        ident, src = pos[0], pos[1]
        items, caption = self._split(body)
        w, h = self.img_size(src)
        x0, y0, cw, ch = 0, 0, w, h
        out_src = src
        if "crop" in opts:
            x0, y0, cw, ch = (int(float(v)) for v in opts["crop"].split(","))
            x0, y0 = max(0, x0), max(0, y0)
            cw, ch = min(cw, w - x0), min(ch, h - y0)
            pad = int(opts.get("pad", 0))                # a margin in the colour of the page background
            os.makedirs(GEN, exist_ok=True)
            key = hashlib.md5(f"{src}:{x0},{y0},{cw},{ch},{pad}:{os.path.getmtime(os.path.join(HERE, src))}"
                              .encode()).hexdigest()[:12]
            out_src = f"img/_gen/{os.path.splitext(os.path.basename(src))[0]}-{key}.png"
            if not os.path.exists(os.path.join(HERE, out_src)):
                with Image.open(os.path.join(HERE, src)) as im:
                    part = im.convert("RGB").crop((x0, y0, x0 + cw, y0 + ch))
                    if pad:
                        canvas = Image.new("RGB", (cw + 2 * pad, ch + 2 * pad), opts.get("bg", "#0b0f14"))
                        canvas.paste(part, (pad, pad))
                        part = canvas
                    part.save(os.path.join(HERE, out_src), optimize=True)
            x0, y0, cw, ch = x0 - pad, y0 - pad, cw + 2 * pad, ch + 2 * pad
        calls, legend = [], []
        for line in items:
            m = re.match(r"^(\S+?)(?:@([lrtb])(-?\d+)?)?(!)?\s+(-?[\d.]+),(-?[\d.]+)(?:,([\d.]+),([\d.]+))?\s*(.*)$",
                         line.strip())
            if not m:
                raise BuildError(f"{self.path}: bad call-out line: {line}")
            key, side, at, ctl, px, py, bw, bh, text = m.groups()
            tx, ty = float(px) - x0, float(py) - y0
            box = (tx, ty, float(bw), float(bh)) if bw else None
            if not (-2 <= tx <= cw + 2 and -2 <= ty <= ch + 2):
                raise BuildError(f"{self.path}: call-out {key} of {ident} lies outside the picture: {line}")
            if box and not (tx + box[2] <= cw + 2 and ty + box[3] <= ch + 2):
                raise BuildError(f"{self.path}: call-out {key} of {ident} reaches outside the picture: {line}")
            pos = None if at is None else float(at) - (y0 if side in "lr" else x0)
            calls.append({"key": key, "side": side, "x": tx, "y": ty, "box": box, "pos": pos, "ctl": bool(ctl)})
            if key != "-" and text:
                legend.append(f'<li><span class="k">{esc(key)}</span>{md_inline(inline_marks(text))}</li>')
        dev = src.startswith("img/device/")
        anchor = f' id="{ident}"' if ident != "-" else ""
        cap = self._caption(ident, caption)
        leg = ""
        if legend:
            one = " one" if opts.get("legend") == "1" or len(legend) < 4 else ""
            leg = f'<ol class="legend{one}">{"".join(legend)}</ol>'
        self.book.counts["shots"] += 1
        cls = "fig " + opts.get("class", "")
        picture = callout_svg(out_src, cw, ch, calls, float(opts.get("w", 100)), dev, opts.get("cut", ""),
                              f"co{self.book.counts['shots']}")
        return self.put(f'<figure class="{cls.strip()}"{anchor}{self._width(opts)}>{picture}{leg}{cap}</figure>')

    def b_table(self, pos, opts, body) -> str:
        ident = pos[0]
        text = "\n".join(body).strip()
        cap_text, _, table_md = text.partition("\n\n")
        if not table_md.strip():
            cap_text, table_md = "", text
        label = self.next_tab(ident) if ident != "-" else ""
        cap = ""
        if cap_text:
            lab = f"<b>{label}</b> " if label else ""
            cap = f'<div class="cap">{lab}{md_inline(inline_marks(cap_text))}</div>'
        anchor = f' id="{ident}"' if ident != "-" else ""
        cls = "tbl " + opts.get("class", "")
        table_html = md_block(inline_marks(table_md))
        if "widths" in opts:
            cols = "".join(f'<col style="width:{w}%">' for w in opts["widths"].split(","))
            table_html = table_html.replace("<table>", f"<table><colgroup>{cols}</colgroup>", 1)
        return self.put(f'<div class="{cls.strip()}"{anchor}>{cap}{table_html}</div>')

    def _adm(self, kind: str, default: str, pos, body) -> str:
        title = " ".join(pos) or default
        return self.put(f'<aside class="adm {kind}"><div class="adm-t">{esc(title)}</div>'
                        f'{md_block(inline_marks(chr(10).join(body)))}</aside>')

    def b_note(self, pos, opts, body): return self._adm("note", "Note", pos, body)
    def b_tip(self, pos, opts, body): return self._adm("tip", "Tip", pos, body)
    def b_caution(self, pos, opts, body): return self._adm("caution", "Caution", pos, body)
    def b_warning(self, pos, opts, body): return self._adm("warning", "Warning", pos, body)
    def b_example(self, pos, opts, body): return self._adm("example", "Worked example", pos, body)

    def b_eq(self, pos, opts, body) -> str:
        self.eq += 1
        label = f"({self.num}.{self.eq})"
        if pos and pos[0] != "-":
            self.book.register(pos[0], f"Equation {self.num}.{self.eq}", "eq")
        anchor = f' id="{pos[0]}"' if pos and pos[0] != "-" else ""
        return self.put(f'<div class="eq"{anchor}><div class="e">{" ".join(body)}</div>'
                        f'<div class="no">{label}</div></div>')

    def b_steps(self, pos, opts, body) -> str:
        out = md_block(inline_marks("\n".join(body)))
        return self.put(out.replace("<ol>", '<ol class="steps">', 1))

    def b_raw(self, pos, opts, body) -> str:
        return self.put("\n".join(body))

    def b_kv(self, pos, opts, body) -> str:
        cells = []
        for line in body:
            if "|" in line:
                v, k = (x.strip() for x in line.split("|", 1))
                cells.append(f'<div><div class="v">{v}</div><div class="k">{md_inline(k)}</div></div>')
        n = len(cells)
        return self.put(f'<div class="kv" style="grid-template-columns:repeat({n},1fr)">{"".join(cells)}</div>')

    # ---- the chapter
    def render(self) -> tuple[str, str, str]:
        with open(os.path.join(SRC, self.path), encoding="utf-8") as f:
            text = f.read().replace("\r\n", "\n")
        m = re.match(r"^# (.+?)\s*\{#([\w-]+)\}\s*\n", text)
        if not m:
            raise BuildError(f"{self.path}: first line must be '# Title {{#id}}'")
        title, ident = m.group(1).strip(), m.group(2)
        text = text[m.end():]

        out, lines, i = [], text.split("\n"), 0
        while i < len(lines):
            mm_ = re.match(r"^::: ?(\w+)(.*)$", lines[i])
            if mm_:
                j = i + 1
                while j < len(lines) and lines[j].strip() != ":::":
                    j += 1
                if j >= len(lines):
                    raise BuildError(f"{self.path}: block ':::{mm_.group(1)}' at line {i + 2} is not closed")
                try:
                    args = shlex.split(mm_.group(2))
                except ValueError:                       # a title with an apostrophe
                    args = mm_.group(2).split()
                out.append(self.block(mm_.group(1), args, lines[i + 1:j]))
                i = j + 1
            else:
                out.append(lines[i])
                i += 1
        body = md_block(inline_marks("\n".join(out)))
        for key, val in self.blocks.items():
            body = body.replace(f"<p>{key}</p>", val).replace(key, val)

        # headings: md ## -> h3 (numbered section), ### -> h4, #### -> h5
        def heading(mh: re.Match) -> str:
            level, attrs, inner = int(mh.group(1)), mh.group(2) or "", mh.group(3)
            mid = re.search(r'id="([^"]+)"', attrs)
            if level == 2:
                self.sec += 1
                num = f"{self.num}.{self.sec}" if self.num else ""
                sid = mid.group(1) if mid else f"sec-{(self.num or 'f').lower()}-{self.sec}"
                plain = re.sub(r"<[^>]+>", "", inner)
                if num:
                    self.book.register(sid, f"Section {num}", "sec")
                else:
                    self.book.register(sid, plain, "sec")
                self.sections.append((num, plain, sid))
                n = f'<span class="n">{num}</span>' if num else ""
                return f'<h3 id="{sid}">{n}<span>{inner}</span></h3>'
            sid = f' id="{mid.group(1)}"' if mid else ""
            if mid:
                self.book.register(mid.group(1), re.sub(r"<[^>]+>", "", inner), "sub")
            return f"<h{level + 1}{sid}>{inner}</h{level + 1}>"

        body = re.sub(r"<h([234])((?: [^>]*)?)>(.*?)</h\1>", heading, body, flags=re.S)

        # console listings: colour the prompt and the trailing comments
        def listing(mc: re.Match) -> str:
            rows = []
            for ln in mc.group(1).split("\n"):
                ln = re.sub(r"^&gt; ", '<span class="p">&gt;</span> ', ln)
                ln = re.sub(r"(  # .*)$", r'<span class="c">\1</span>', ln)
                rows.append(ln)
            return "<pre><code>" + "\n".join(rows) + "</code></pre>"

        body = re.sub(r"<pre><code>(.*?)</code></pre>", listing, body, flags=re.S)
        return title, ident, body


# --------------------------------------------------------------------------- pictures with call-outs
TEXT_MM = 162.0               # width of the text block (A4 less the side margins of manual.css)
INK = "#14181d"


def callout_svg(src: str, W: float, H: float, calls: list[dict], wpct: float, dev: bool,
                cut: str = "", uid: str = "c") -> str:
    """A picture with numbered balloons in the white around it and thin leaders to what they name.

    Coordinates are picture pixels.  A call-out is a point or a box (x, y, w, h); its balloon goes to the nearest
    side of the picture unless the call-out names one (``3@r``; ``3@r420`` also says where along that side).
    Balloons on one side are spread so that they do not touch.  Inside the (dark) picture a leader is white with
    a dark edge, outside it is black.  A point ends in a dot, a region gets a thin outline, and a single control
    (``3!``) is touched by an arrowhead and not outlined.  ``cut`` names the sides (``b``, ``t``) where the picture
    goes on: it fades out there instead of ending in a hard edge.
    """
    disp = TEXT_MM * wpct / 100.0
    R, GAP = 2.15, 2.1                                   # balloon radius and its distance from the picture, mm
    G = 2 * R + GAP + 0.5                                # the white a side with balloons needs
    bez_mm = 1.6 if dev else 0.0                         # device screens sit in a dark bezel
    named = [c for c in calls if c["key"] != "-"]
    for c in named:
        if c["side"]:
            continue
        if c["box"]:
            bx, by, bw, bh = c["box"]
            d = {"l": bx, "r": W - bx - bw, "t": by, "b": H - by - bh}
        else:
            d = {"l": c["x"], "r": W - c["x"], "t": c["y"], "b": H - c["y"]}
        c["side"] = min(d, key=lambda k: d[k] * (1.0 if k in "lr" else 1.15))
    used = {c["side"] for c in named}
    s = W / (disp - G * (("l" in used) + ("r" in used)) - 2 * bez_mm)          # picture pixels per mm
    r, gap, bz = R * s, GAP * s, bez_mm * s
    pad = {k: (G * s if k in used else 0.0) + bz for k in "lrtb"}
    step = 2 * r + 0.9 * s
    for side in used:
        grp = [c for c in named if c["side"] == side]
        length = H if side in "lr" else W
        for c in grp:
            if c["box"]:
                bx, by, bw, bh = c["box"]
                c["p"] = (by + bh / 2) if side in "lr" else (bx + bw / 2)
            else:
                c["p"] = c["y"] if side in "lr" else c["x"]
            if c.get("pos") is not None:
                c["p"] = c["pos"]
        grp.sort(key=lambda c: c["p"])
        for i, c in enumerate(grp):                      # push apart, then pull back inside the side
            lo = r if i == 0 else grp[i - 1]["p"] + step
            c["p"] = max(c["p"], lo)
        for i in range(len(grp) - 1, -1, -1):
            hi = (length - r) if i == len(grp) - 1 else grp[i + 1]["p"] - step
            grp[i]["p"] = min(grp[i]["p"], hi)
    out = []
    if dev:
        out.append(f'<rect x="{-bz:.1f}" y="{-bz:.1f}" width="{W + 2 * bz:.1f}" height="{H + 2 * bz:.1f}" '
                   f'rx="{bz:.1f}" fill="#05080c" stroke="#2b3644" stroke-width="{0.35 * s:.2f}"/>')
    rendering = ' style="image-rendering:pixelated"' if dev else ""
    out.append(f'<image href="{esc(src)}" x="0" y="0" width="{W:.0f}" height="{H:.0f}"{rendering}/>')
    if not dev:
        fade = 3.2 * s
        if "b" in cut:
            out.append(f'<defs><linearGradient id="{uid}b" x1="0" y1="0" x2="0" y2="1"><stop offset="0" '
                       f'stop-color="#fff" stop-opacity="0"/><stop offset="0.85" stop-color="#fff"/></linearGradient>'
                       f'</defs><rect x="{-0.3 * s:.1f}" y="{H - fade:.1f}" width="{W + 0.6 * s:.1f}" '
                       f'height="{fade + 0.3 * s:.1f}" fill="url(#{uid}b)"/>')
        if "t" in cut:
            out.append(f'<defs><linearGradient id="{uid}t" x1="0" y1="1" x2="0" y2="0"><stop offset="0" '
                       f'stop-color="#fff" stop-opacity="0"/><stop offset="0.85" stop-color="#fff"/></linearGradient>'
                       f'</defs><rect x="{-0.3 * s:.1f}" y="{-0.3 * s:.1f}" width="{W + 0.6 * s:.1f}" '
                       f'height="{fade + 0.3 * s:.1f}" fill="url(#{uid}t)"/>')
        ya = fade if "t" in cut else 0.0
        yb = H - fade if "b" in cut else H
        frame = f'fill="none" stroke="#2b3644" stroke-width="{0.15 * s:.2f}"'
        if cut:
            top = "" if "t" in cut else f'M0 {ya:.1f}H{W:.0f}'
            bot = "" if "b" in cut else f'M0 {yb:.1f}H{W:.0f}'
            out.append(f'<path d="M0 {ya:.1f}V{yb:.1f}M{W:.0f} {ya:.1f}V{yb:.1f}{top}{bot}" {frame}/>')
        else:
            out.append(f'<rect x="0" y="0" width="{W:.0f}" height="{H:.0f}" {frame}/>')
    halo = f'stroke="{INK}" stroke-opacity="0.6" stroke-width="{0.8 * s:.2f}" stroke-linecap="round"'
    white = f'stroke="#ffffff" stroke-width="{0.3 * s:.2f}" stroke-linecap="round"'
    black = f'stroke="{INK}" stroke-width="{0.2 * s:.2f}"'
    for c in calls:
        if c["box"] and not c.get("ctl"):
            bx, by, bw, bh = c["box"]
            geo = f'x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" fill="none"'
            out.append(f'<rect {geo} {halo}/><rect {geo} {white}/>')
    balloons = []
    for c in named:
        side, p = c["side"], c["p"]
        off = bz + gap + r
        cx, cy = {"l": (-off, p), "r": (W + off, p), "t": (p, -off), "b": (p, H + off)}[side]
        if c["box"]:
            bx, by, bw, bh = c["box"]
            ax = {"l": bx, "r": bx + bw}.get(side, min(max(p, bx), bx + bw))
            ay = {"t": by, "b": by + bh}.get(side, min(max(p, by), by + bh))
        else:
            ax, ay = c["x"], c["y"]
        # the leader leaves the balloon at its rim and changes colour where it enters the picture
        dx, dy = ax - cx, ay - cy
        ln = (dx * dx + dy * dy) ** 0.5 or 1.0
        sx, sy = cx + dx / ln * r, cy + dy / ln * r
        if side in "lr":
            ex = -bz if side == "l" else W + bz
            t = (ex - cx) / dx if dx else 0.0
        else:
            ey_ = -bz if side == "t" else H + bz
            t = (ey_ - cy) / dy if dy else 0.0
        t = min(max(t, 0.0), 1.0)
        mx, my = cx + dx * t, cy + dy * t
        out.append(f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{mx:.1f}" y2="{my:.1f}" {black}/>')
        out.append(f'<line x1="{mx:.1f}" y1="{my:.1f}" x2="{ax:.1f}" y2="{ay:.1f}" {halo}/>')
        out.append(f'<line x1="{mx:.1f}" y1="{my:.1f}" x2="{ax:.1f}" y2="{ay:.1f}" {white}/>')
        if not c["box"]:
            out.append(f'<circle cx="{ax:.1f}" cy="{ay:.1f}" r="{0.62 * s:.2f}" fill="#ffffff" stroke="{INK}" '
                       f'stroke-width="{0.2 * s:.2f}"/>')
        elif c.get("ctl"):                               # an arrowhead that touches the control
            ux, uy = dx / ln, dy / ln
            al, aw = 1.9 * s, 0.62 * s
            bx_, by_ = ax - ux * al, ay - uy * al
            out.append(f'<path d="M{ax:.1f} {ay:.1f}L{bx_ - uy * aw:.1f} {by_ + ux * aw:.1f}L{bx_ + uy * aw:.1f} '
                       f'{by_ - ux * aw:.1f}Z" fill="#ffffff" stroke="{INK}" stroke-width="{0.2 * s:.2f}" '
                       f'stroke-linejoin="round"/>')
        fs = 2.55 * s
        balloons.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="#ffffff" stroke="{INK}" '
                        f'stroke-width="{0.22 * s:.2f}"/><text x="{cx:.1f}" y="{cy + fs * 0.35:.1f}" '
                        f'font-size="{fs:.1f}" font-weight="700" text-anchor="middle" fill="{INK}">{esc(c["key"])}</text>')
    vb = f'{-pad["l"]:.1f} {-pad["t"]:.1f} {W + pad["l"] + pad["r"]:.1f} {H + pad["t"] + pad["b"]:.1f}'
    return (f'<svg class="callout" xmlns="http://www.w3.org/2000/svg" viewBox="{vb}" '
            f"font-family=\"'Sitka Small', 'Sitka Text', Georgia, serif\">{''.join(out)}{''.join(balloons)}</svg>")


# --------------------------------------------------------------------------- assembling
def build_html(book: Book, page_of: dict[str, int]) -> str:
    chap_n, app_n = 0, 0
    parts_html: list[str] = []
    for entry in BOOK:
        kind = entry[0]
        if kind == "part":
            _, roman, title, blurb = entry
            pid = "part-" + (roman.lower() if roman else "appendices")
            label = f"Part {roman}" if roman else ""
            book.toc.append({"level": 0, "num": label, "title": title, "id": pid})
            book.bleeds.append((pid, part_page(roman, title, blurb, entry, BOOK)))
            ghost = f"{label} \u00b7 {title}" if label else title
            parts_html.append(f'<section class="bleed-ph"><h1 class="ghost" id="{pid}">{esc(ghost)}</h1></section>')
            continue
        path = entry[1]
        if not os.path.exists(os.path.join(SRC, path)):
            print(f"  (skipping {path}: not written yet)")
            continue
        if kind == "chapter":
            chap_n += 1
            num, kicker = str(chap_n), "Chapter"
        elif kind == "appendix":
            app_n += 1
            num, kicker = chr(64 + app_n), "Appendix"
        else:
            num, kicker = "", ""
        ch = Chapter(book, kind, num, path)
        title, ident, body = ch.render()
        book.register(ident, f"{kicker} {num}" if num else title, "ch")
        book.chapter_ids.append(ident)
        book.toc.append({"level": 1, "num": num, "title": title, "id": ident, "front": kind == "front"})
        for snum, stitle, sid in ch.sections:
            book.toc.append({"level": 2, "num": snum, "title": stitle, "id": sid})
        page_name = f"pg{len(book.chapter_ids)}"
        head = f"{kicker} {num} \u00b7 {title}" if num else title
        book.page_css.append(f"@page {page_name} {{ @top-right {{ content: {css_str(head)}; }} }}\n"
                             f".{page_name} {{ page: {page_name}; }}")
        tag = "h2" if kind != "front" else "h1"
        numdiv = f'<div class="ch-num">{num}</div>' if num else ""
        kick = f'<div class="ch-kicker">{kicker}</div>' if kicker else '<div class="ch-kicker">Before you start</div>'
        opener = (f'<header class="ch-open">{kick}{numdiv}<{tag} id="{ident}">{esc(title)}</{tag}></header>')
        lead = f'<p class="lead">{ch.lead}</p>' if ch.lead else ""
        mini = ""
        if len(ch.sections) >= 3 and kind != "front":
            items = "".join(f'<div class="i"><span class="n">{n}</span><span>{esc(t)}</span></div>'
                            for n, t, _ in ch.sections)
            mini = f'<nav class="ch-toc"><div class="h">In this {kicker.lower()}</div>{items}</nav>'
        parts_html.append(f'<section class="chapter {page_name}">{opener}{lead}{mini}{body}</section>')

    body = "\n".join(parts_html)

    def xref(m: re.Match) -> str:
        ident = m.group(1)
        if ident not in book.refs:
            raise BuildError(f"unknown reference {{@{ident}}}")
        label, _kind = book.refs[ident]
        return f'<a class="xref" href="#{ident}">{esc(label)}</a>'

    body = re.sub(r"\{@([\w-]+)\}", xref, body)
    body = re.sub(r"\{p@([\w-]+)\}", lambda m: str(page_of.get(m.group(1), 0) or "000"), body)

    # table of contents
    rows = []
    for t in book.toc:
        pg = page_of.get(t["id"], 0) or "000"
        if t["level"] == 0:
            lab = f'{t["num"]} \u00b7 ' if t["num"] else ""
            rows.append(f'<a class="tp" href="#{t["id"]}">{lab}{esc(t["title"])}</a>')
        elif t["level"] == 1:
            rows.append(f'<a class="tc" href="#{t["id"]}"><span class="n">{t["num"]}</span>'
                        f'<span>{esc(t["title"])}</span><span class="dots"></span><span class="pg">{pg}</span></a>')
        else:
            if not t["num"]:
                continue
            rows.append(f'<a class="ts" href="#{t["id"]}"><span class="n">{t["num"]}</span>'
                        f'<span>{esc(t["title"])}</span><span class="dots"></span><span class="pg">{pg}</span></a>')
    toc = (f'<section class="front toc"><h1 id="contents">Contents</h1>'
           f'<div class="cols">{"".join(rows)}</div></section>')

    cover_ph = '<section class="bleed-ph" style="break-before:auto"><h1 class="ghost" id="cover">Cover</h1></section>'
    book.bleeds.insert(0, ("cover", cover_page()))
    title_page = f"""
<section class="titlepage">
  <div class="t-kicker">USER AND TECHNICAL MANUAL</div>
  <div class="t-title">Machine<span>Medic</span></div>
  <div class="t-sub">The handheld vibration and acoustic condition monitor: how it works, how to use it,
  and how the device and its dashboard work together.</div>
  <div class="t-author">{AUTHOR}</div>
  <div class="t-rule"></div>
  <div class="t-meta"><b>Device firmware</b> {FW_VERSION} &nbsp;&middot;&nbsp; <b>MachineMedic Desktop</b> {APP_VERSION}
  &nbsp;&middot;&nbsp; <b>Protocol</b> v1<br>{EDITION}</div>
  <div class="t-foot">An open-source project, released under the MIT License.<br>
  Every device screen and every dashboard picture in this book was rendered by the real firmware and the real
  application.</div>
</section>"""
    imprint = imprint_page()
    page_css = "\n".join(book.page_css)
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>{TITLE}</title>
<meta name="author" content="{AUTHOR}">
<link rel="stylesheet" href="manual.css">
<style>
{page_css}
</style></head>
<body>
{cover_ph}
{title_page}
{imprint}
{toc}
{body}
</body></html>
"""


def imprint_page() -> str:
    return f"""
<section class="imprint">
<div class="h6">MachineMedic Manual</div>
<p>Written by {AUTHOR}. {EDITION}. Describes device firmware {FW_VERSION}, MachineMedic Desktop {APP_VERSION} and protocol version 1.
Later versions may differ; the release notes are in <code>CHANGELOG.md</code>.</p>
<div class="h6">Licence</div>
<p>MachineMedic (hardware design, firmware, applications and this manual) is published under the MIT License.
You may use, copy, modify and distribute it, provided the copyright notice and the licence text stay with it.
The software is provided &ldquo;as is&rdquo;, without warranty of any kind.</p>
<div class="h6">Safety and intended use</div>
<p>MachineMedic is a screening and learning instrument. It is not a certified measuring instrument, not a
machinery-protection system and not rated for explosive atmospheres or wet environments. Its ISO zones, alarm
limits and automatic findings are guidance: confirm them before you spend money or take a machine out of
service. Mount the device only on a machine that is stopped and locked out, and keep the device, the microphone
and their leads clear of rotating parts. The device contains a lithium-ion cell: observe the precautions in
Chapter 2 and Appendix F.</p>
<div class="h6">About the pictures</div>
<p>The device screens are frames drawn by the firmware&rsquo;s own user-interface code, enlarged without
smoothing. The dashboard pictures are the real desktop application running its built-in simulator (scenario
&ldquo;bearing outer race&rdquo;). The diagrams and plots were drawn for this manual; plots of signals are
computed, not sketched, and say so where the signal is simulated.</p>
<div class="h6">Sources</div>
<p>This manual is generated from <code>docs/manual/</code> in the MachineMedic repository
(<code>python docs/manual/build.py</code>).</p>
</section>"""


# --------------------------------------------------------------------------- full-bleed artwork
BLEED_CSS = """
@page { size: A4; margin: 0; }
* { box-sizing: border-box; }
html { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body { margin: 0; font-family: Bahnschrift, "Segoe UI", sans-serif; }
.pg { width: 210mm; height: 297mm; position: relative; overflow: hidden; break-after: page; background: #0e1b2a;
  color: #fff; }
.pg svg.bg { position: absolute; left: 0; top: 0; width: 210mm; height: 297mm; }
.cover .logo { position: absolute; left: 24mm; top: 26mm; width: 17mm; height: 17mm; }
.cover .brand { position: absolute; left: 45mm; top: 30.2mm; font: 600 9pt Bahnschrift; letter-spacing: .26em;
  color: #9fb4c9; }
.cover h1 { position: absolute; left: 24mm; top: 70mm; margin: 0; font: 600 64pt/0.95 Bahnschrift;
  font-stretch: 88%; letter-spacing: -.012em; }
.cover h1 span { color: #4ba3ff; }
.cover .sub { position: absolute; left: 24mm; top: 100mm; font: 300 19pt/1.3 Bahnschrift; color: #c9d6e4;
  width: 150mm; }
.cover .rule { position: absolute; left: 24mm; top: 128mm; width: 30mm; height: 1.4mm; background: #4ba3ff; }
.cover .by { position: absolute; left: 24mm; top: 135mm; font: 400 12.5pt/1.2 Bahnschrift; letter-spacing: .04em;
  color: #e6edf5; }
.cover .dev { position: absolute; left: 24mm; top: 150mm; width: 78mm; background: #05080c; padding: 3mm;
  border-radius: 3mm; border: .5mm solid #33465b; box-shadow: 0 6mm 18mm rgba(0,0,0,.55); }
.cover .dev img { display: block; width: 100%; image-rendering: pixelated; }
.cover .app { position: absolute; left: 84mm; top: 168mm; width: 138mm; border-radius: 2mm; overflow: hidden;
  border: .3mm solid #33465b; box-shadow: 0 6mm 18mm rgba(0,0,0,.55); }
.cover .app img { display: block; width: 100%; }
.cover .dev { z-index: 2; }
.cover .foot { position: absolute; left: 24mm; right: 24mm; top: 268mm; font: 400 9.2pt/1.5 "Segoe UI";
  color: #9fb4c9; display: flex; justify-content: space-between; border-top: .3mm solid #2a3d52; padding-top: 3mm; }
.cover .foot b { color: #fff; font-weight: 600; }
.part .k { position: absolute; left: 24mm; top: 92mm; font: 600 10pt Bahnschrift; letter-spacing: .3em;
  color: #4ba3ff; }
.part .num { position: absolute; right: 22mm; top: 44mm; font: 300 150pt/1 Bahnschrift; font-stretch: 80%;
  color: #1d3550; }
.part h1 { position: absolute; left: 24mm; top: 101mm; margin: 0; font: 600 44pt/1.02 Bahnschrift;
  font-stretch: 90%; width: 150mm; letter-spacing: -.01em; }
.part .rule { position: absolute; left: 24mm; top: 138mm; width: 30mm; height: 1.4mm; background: #4ba3ff; }
.part .blurb { position: absolute; left: 24mm; top: 147mm; width: 118mm; font: 300 13.5pt/1.45 Bahnschrift;
  color: #c9d6e4; }
.part .list { position: absolute; left: 24mm; top: 190mm; width: 150mm; font: 400 10.5pt/1.9 "Segoe UI";
  color: #dfe8f2; }
.part .list div { display: flex; border-bottom: .2mm solid #23374c; }
.part .list .n { width: 12mm; color: #4ba3ff; font: 600 10.5pt/1.9 Bahnschrift; }
"""

WAVE_BG = """<svg class="bg" viewBox="0 0 210 297" preserveAspectRatio="none" xmlns="http://www.w3.org/2000/svg">
<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#132438"/>
<stop offset="1" stop-color="#0b1622"/></linearGradient></defs>
<rect width="210" height="297" fill="url(#g)"/>
__LINES__
</svg>"""


def _spectrum_lines(seed: int, y0: float, h: float, opacity: float) -> str:
    """A quiet line-spectrum motif: shaft harmonics and a bearing tone on a noise floor (decorative)."""
    import math
    import random
    rnd = random.Random(seed)
    pts = []
    n = 420
    peaks = {40: 1.0, 80: 0.42, 120: 0.2, 143: 0.55, 160: 0.12, 286: 0.3, 200: 0.08, 240: 0.06}
    for i in range(n + 1):
        x = 210 * i / n
        a = 0.018 + 0.012 * rnd.random()
        for k, amp in peaks.items():
            d = (i - k) / 1.25
            a += amp * math.exp(-d * d)
        pts.append(f"{x:.2f},{y0 - a * h:.2f}")
    return (f'<polyline points="{" ".join(pts)}" fill="none" stroke="#4ba3ff" stroke-width=".28" '
            f'opacity="{opacity}" stroke-linejoin="round"/>')


def cover_page() -> str:
    logo = open(os.path.join(ROOT, "desktop", "assets", "logo.svg"), encoding="utf-8").read()
    logo = re.sub(r"<svg ", '<svg class="logo" ', logo, count=1)
    grid = "".join(f'<line x1="0" x2="210" y1="{y}" y2="{y}" stroke="#1a2e44" stroke-width=".15"/>'
                   for y in range(150, 262, 14))
    bg = WAVE_BG.replace("__LINES__", grid + _spectrum_lines(7, 258, 96, 0.5))
    return f"""<div class="pg cover">{bg}{logo}
<div class="brand">CONDITION MONITORING</div>
<h1>Machine<span>Medic</span></h1>
<div class="sub">User and Technical Manual</div>
<div class="rule"></div>
<div class="by">{AUTHOR}</div>
<div class="app"><img src="img/desktop/bands.png" alt=""></div>
<div class="dev"><img src="img/device/tft_10_bands.png" alt=""></div>
<div class="foot"><span><b>Firmware {FW_VERSION}</b> &nbsp;&middot;&nbsp; <b>Desktop {APP_VERSION}</b></span>
<span>{EDITION}</span></div>
</div>"""


def part_page(roman: str, title: str, blurb: str, entry, book_list) -> str:
    # the chapters of this part, for the list on its opener
    i = book_list.index(entry)
    files = []
    for e in book_list[i + 1:]:
        if e[0] == "part":
            break
        files.append(e)
    rows = []
    cn = sum(1 for e in book_list[:i] if e[0] == "chapter")
    an = sum(1 for e in book_list[:i] if e[0] == "appendix")
    for e in files:
        p = os.path.join(SRC, e[1])
        if not os.path.exists(p):
            continue
        with open(p, encoding="utf-8") as f:
            m = re.match(r"^# (.+?)\s*\{#", f.readline())
        if e[0] == "chapter":
            cn += 1
            n = str(cn)
        else:
            an += 1
            n = chr(64 + an)
        rows.append(f'<div><span class="n">{n}</span><span>{esc(m.group(1) if m else e[1])}</span></div>')
    k = f"PART {roman}" if roman else "REFERENCE"
    bg = WAVE_BG.replace("__LINES__", _spectrum_lines(len(title), 286, 40, 0.35))
    return f"""<div class="pg part">{bg}
<div class="num">{roman}</div><div class="k">{k}</div><h1>{esc(title)}</h1><div class="rule"></div>
<div class="blurb">{esc(blurb)}</div><div class="list">{"".join(rows)}</div></div>"""


# --------------------------------------------------------------------------- printing
def find_browser() -> str:
    cands = [
        os.environ.get("MM_BROWSER", ""),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser",
    ]
    for c in cands:
        if c and os.path.exists(c):
            return c
    raise BuildError("no Edge / Chrome found (set MM_BROWSER to the executable)")


def print_pdf(html_path: str, pdf_path: str) -> None:
    if os.path.exists(pdf_path):
        os.remove(pdf_path)
    url = "file:///" + html_path.replace("\\", "/").replace(" ", "%20")
    cmd = [find_browser(), "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
           "--generate-pdf-document-outline", "--run-all-compositor-stages-before-draw",
           f"--print-to-pdf={pdf_path}", url]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=900)
    if not os.path.exists(pdf_path):
        raise BuildError("the browser wrote no PDF")


def dest_pages(pdf_path: str) -> dict[str, int]:
    doc = fitz.open(pdf_path)
    names = doc.resolve_names()
    out = {k: v["page"] + 1 for k, v in names.items() if v.get("page", -1) >= 0}
    out["__pages__"] = len(doc)
    doc.close()
    return out


def postprocess(tmp_pdf: str, bleed_pdf: str, book: Book, out_pdf: str) -> int:
    doc = fitz.open(tmp_pdf)
    bleed = fitz.open(bleed_pdf)
    names = doc.resolve_names()

    def page_of(ident: str) -> int:
        if ident == "cover":
            return 0
        if ident not in names:
            raise BuildError(f"no destination for '{ident}' in the PDF")
        return names[ident]["page"]

    for i, (ident, _html) in enumerate(book.bleeds):
        page = doc[page_of(ident)]
        page.show_pdf_page(page.rect, bleed, i, overlay=True)
    for ident in book.chapter_ids:
        page = doc[page_of(ident)]
        page.add_redact_annot(fitz.Rect(0, 0, PAGE_W, 20.5 * MM))       # the running head of an opening page
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE)
        shape = page.new_shape()
        shape.draw_rect(fitz.Rect(0, 0, PAGE_W, BAND_H))
        shape.finish(fill=NAVY, color=None)
        shape.draw_rect(fitz.Rect(0, BAND_H - 1.1 * MM, PAGE_W, BAND_H))
        shape.finish(fill=SKY, color=None)
        shape.commit(overlay=False)
    outline = [[1, "Cover", 1], [1, "Contents", 4]]      # cover, title, imprint, contents
    in_part = False
    for t in book.toc:
        if t["level"] == 2 and not t["num"]:
            continue                                   # sections of the front matter are not in the contents
        pg = page_of(t["id"]) + 1
        if t["level"] == 0:
            in_part = True
            outline.append([1, f'{t["num"]} · {t["title"]}' if t["num"] else t["title"], pg])
        elif t["level"] == 1:
            label = f'{t["num"]}  {t["title"]}' if t["num"] else t["title"]
            outline.append([2 if in_part else 1, label, pg])
        elif t["num"]:
            outline.append([3 if in_part else 2, f'{t["num"]}  {t["title"]}', pg])
    doc.set_toc(outline)
    doc.set_metadata({"title": TITLE, "author": AUTHOR,
                      "subject": f"User and technical manual, firmware {FW_VERSION}, desktop {APP_VERSION}",
                      "keywords": "vibration analysis, condition monitoring, MachineMedic", "creator": "docs/manual/build.py"})
    n = len(doc)
    doc.save(out_pdf, garbage=4, deflate=True, clean=False)
    doc.close()
    bleed.close()
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--html-only", action="store_true")
    ap.add_argument("--draft", action="store_true", help="one pass: page numbers in the contents stay 000")
    args = ap.parse_args()
    html_path = os.path.join(HERE, "manual.html")
    bleed_html = os.path.join(HERE, "_bleeds.html")
    tmp_pdf = os.path.join(HERE, "_pass.pdf")
    bleed_pdf = os.path.join(HERE, "_bleeds.pdf")
    out_pdf = os.path.join(HERE, PDF_NAME)
    try:
        page_of: dict[str, int] = {}
        passes = 1 if (args.draft or args.html_only) else 2
        for n in range(passes):
            book = Book()
            doc_html = build_html(book, page_of)
            with open(html_path, "w", encoding="utf-8") as f:
                f.write(doc_html)
            if args.html_only:
                print("wrote", os.path.relpath(html_path, ROOT))
                return 0
            print(f"pass {n + 1}: printing ...")
            print_pdf(html_path, tmp_pdf)
            new_pages = dest_pages(tmp_pdf)
            if n == 1 and any(new_pages.get(k) != v for k, v in page_of.items()):
                print("  note: page numbers moved between the passes; run again if the contents look off")
            page_of = new_pages
        with open(bleed_html, "w", encoding="utf-8") as f:
            f.write(f'<!DOCTYPE html><html><head><meta charset="utf-8"><style>{BLEED_CSS}</style></head><body>'
                    + "".join(h for _i, h in book.bleeds) + "</body></html>")
        print_pdf(bleed_html, bleed_pdf)
        pages = postprocess(tmp_pdf, bleed_pdf, book, out_pdf)
        for p in (tmp_pdf, bleed_pdf, bleed_html):
            if os.path.exists(p):
                os.remove(p)
        c = book.counts
        size = os.path.getsize(out_pdf) / 1e6
        print(f"wrote {os.path.relpath(out_pdf, ROOT)}: {pages} pages, {size:.1f} MB; "
              f"{c['fig']} figures ({c['shots']} annotated pictures, {c['screens']} device screens), {c['tab']} tables")
        return 0
    except BuildError as e:
        print("build failed:", e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
