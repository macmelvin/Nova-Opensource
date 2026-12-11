"""Text from Excel (.xlsx) and PowerPoint (.pptx) files, with the standard library only.

Both are zip files of XML. Nothing in them is executed: macros, links, formulas and
embedded objects are ignored, and only the values last saved by the program are read.
"""
import io
import posixpath
import re
import zipfile
from datetime import datetime, timedelta
from xml.etree import ElementTree

MAX_MEMBER_BYTES = 20_000_000
MAX_TOTAL_BYTES = 60_000_000
MAX_SHEETS = 50
MAX_SLIDES = 300
MAX_ROWS = 20_000
CHUNK = 500

SHEET = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
DRAWING = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
SLIDES = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PACKAGE = "{http://schemas.openxmlformats.org/package/2006/relationships}"


class _Package:
    def __init__(self, data):
        self.zip = zipfile.ZipFile(io.BytesIO(data))
        self.used = 0

    def xml(self, name):
        """One part, parsed. Refuses zip bombs and XML that declares its own entities."""
        size = self.zip.getinfo(name).file_size
        self.used += size
        if size > MAX_MEMBER_BYTES or self.used > MAX_TOTAL_BYTES:
            raise ValueError("too large")
        raw = self.zip.read(name)
        # Office writes UTF-8. Anything else could hide a DOCTYPE from this check.
        if b"\x00" in raw or b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
            raise ValueError("unsafe XML")
        return ElementTree.fromstring(raw)

    def has(self, name):
        return name in self.zip.namelist()

    def links(self, part):
        """{relationship id: (target part, type)} for one part. External links are left out."""
        folder, name = posixpath.split(part)
        rels = posixpath.join(folder, "_rels", name + ".rels")
        if not self.has(rels):
            return {}
        found = {}
        for r in self.xml(rels).iter(PACKAGE + "Relationship"):
            if r.get("TargetMode") != "External":
                target = r.get("Target", "")
                target = target.lstrip("/") if target.startswith("/") else \
                    posixpath.normpath(posixpath.join(folder, target))
                found[r.get("Id")] = (target, r.get("Type", ""))
        return found


def _date_styles(package):
    """Which cell styles show a number as a date."""
    if not package.has("xl/styles.xml"):
        return set()
    root = package.xml("xl/styles.xml")
    custom = {f.get("numFmtId"): f.get("formatCode", "") for f in root.iter(SHEET + "numFmt")}
    formats = root.find(SHEET + "cellXfs")
    found = set()
    for index, style in enumerate(formats if formats is not None else []):
        number = style.get("numFmtId", "0")
        code = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", custom.get(number, ""))
        if number in {str(n) for n in range(14, 23)} or re.search(r"[yd]", code, re.I):
            found.add(index)
    return found


def _value(cell, shared, dates):
    kind = cell.get("t", "n")
    if kind == "inlineStr":
        return "".join(t.text or "" for t in cell.iter(SHEET + "t"))
    raw = cell.findtext(SHEET + "v")
    if raw is None:
        return ""
    if kind == "s":
        return shared[int(raw)]
    if kind == "b":
        return "yes" if raw == "1" else "no"
    if kind == "n":
        number = float(raw)
        if int(cell.get("s", 0)) in dates and 0 < number < 100000:
            when = datetime(1899, 12, 30) + timedelta(days=number)
            return when.strftime("%Y-%m-%d" if number == int(number) else "%Y-%m-%d %H:%M")
        # Excel stores 0.1+0.2 as 0.30000000000000004.
        return str(int(number)) if number == int(number) else "%.10g" % number
    return raw


def _column(reference):
    return re.match(r"[A-Z]*", reference or "").group(0)


def xlsx_pages(data):
    """[(where it is, text)]: rows labelled with their column headings."""
    package = _Package(data)
    shared = []
    if package.has("xl/sharedStrings.xml"):
        shared = ["".join(t.text or "" for t in item.iter(SHEET + "t"))
                  for item in package.xml("xl/sharedStrings.xml").iter(SHEET + "si")]
    dates = _date_styles(package)
    links = package.links("xl/workbook.xml")
    pages, total = [], 0
    for sheet in list(package.xml("xl/workbook.xml").iter(SHEET + "sheet"))[:MAX_SHEETS]:
        name = " ".join(sheet.get("name", "Sheet").split())[:40]
        target = links[sheet.get(REL + "id")][0]
        headings, block, first, last = None, [], 0, 0

        def flush():
            if block:
                where = "row %d" % first if first == last else "rows %d–%d" % (first, last)
                pages.append(("sheet “%s”, %s" % (name, where),
                              "Sheet %s\n%s" % (name, "\n".join(block))))
                del block[:]

        for position, row in enumerate(package.xml(target).iter(SHEET + "row"), 1):
            total += 1
            if total > MAX_ROWS:
                break
            number = int(row.get("r", position))
            cells = [(_column(c.get("r")), " ".join(_value(c, shared, dates).split()))
                     for c in row.iter(SHEET + "c")]
            cells = [(column, value) for column, value in cells if value]
            if not cells:
                continue
            if headings is None:
                # A first row of two or more labels names the columns.
                if len(cells) > 1 and not any(re.fullmatch(r"-?[\d.,]+", v) for _, v in cells):
                    headings = dict(cells)
                    line = " | ".join(v for _, v in cells)
                else:
                    headings = {}
                    line = "; ".join(v for _, v in cells)
            else:
                line = "; ".join("%s: %s" % (headings[c], v) if c in headings else v for c, v in cells)
            if block and sum(map(len, block)) + len(line) > CHUNK:
                flush()
            if not block:
                first = number
            block.append(line)
            last = number
        flush()
    return pages


def _paragraphs(root):
    lines = ("".join(t.text or "" for t in p.iter(DRAWING + "t")).strip()
             for p in root.iter(DRAWING + "p"))
    return [line for line in lines if line]


def pptx_pages(data):
    """[("slide 3", text)], in the order the slides are shown, with speaker notes."""
    package = _Package(data)
    links = package.links("ppt/presentation.xml")
    order = [links[s.get(REL + "id")][0]
             for s in package.xml("ppt/presentation.xml").iter(SLIDES + "sldId")]
    pages = []
    for number, part in enumerate(order[:MAX_SLIDES], 1):
        lines = _paragraphs(package.xml(part))
        for target, kind in package.links(part).values():
            if kind.endswith("/notesSlide"):
                notes = [n for n in _paragraphs(package.xml(target)) if not n.isdigit()]
                if notes:
                    lines += ["Speaker notes:"] + notes
        if lines:
            pages.append(("slide %d" % number, "\n".join(lines)))
    return pages
