"""Turn a scientist-facing Markdown page into Google Docs `documents.batchUpdate` requests, to keep the Google Doc
"How to Build a Science Sandbox" in step with this repository. The Markdown is the source; the Doc mirrors it.
GUIDE.md is the Doc's first tab, the one-pager; WALKTHROUGH.md is its second tab, "What it looks like".

Run from the repository root:
  python3 maintainers/guide_to_gdoc_requests.py OUT_DIR [--source GUIDE.md] [--tab TAB_ID] [--patch DOC.json]
It writes two files into OUT_DIR:
  requests.json  every paragraph except a table, with headings, lists, bold, code font, chat lines, code blocks,
                 font sizes and spacing, for an EMPTY tab body (the text is inserted at index 1)
  rows.json      the rows of the page's table, if it has one, to insert after the paragraph that precedes it
With --tab, every location and range names that tab (a new tab comes from an `addDocumentTab` request).

Whoever applies them (an agent with a Google Docs connector) sends requests.json first, reads the doc again,
inserts the table after the paragraph that precedes it, and then sets the layout the Doc has had since
2026-11-20, which keeps the one-pager on one page: margins 36 pt top and bottom and 54 pt left and right; single
line spacing; title 0 pt above and 8 below, section headings 12 above and 4 below; 9 pt table text; table
columns 112/222/170 pt with 3 pt cell padding top and bottom, rows that do not break across pages; and an 8 pt
empty paragraph after the table (Docs ignores the space above the first paragraph after a table); and a page
break before "Before you come", because the PDF export ignores "keep with next" and the checklist would
otherwise be split from its heading. The walkthrough tab gets the same heading spacing and single line spacing,
which requests.json now sets itself.
For a wording change that keeps the same paragraphs and table shape, update the Doc in place instead:
  python3 maintainers/guide_to_gdoc_requests.py OUT_DIR --patch DOC.json [--source ...] [--tab TAB_ID]
where DOC.json is a saved read_doc result. It writes OUT_DIR/patch.json, which replaces only the changed
paragraphs (last to first, so indexes stay valid) and keeps the Doc's layout. Send it with the revision id from
that same read as requiredRevisionId.

Markdown understood: `#` title, `##` headings, numbered lists, `-` lists, one table, a `>` box with a bold label
and `-` items, fenced code blocks (one Doc paragraph per line; blank lines inside are dropped), paragraphs that
start with `**Assistant:**` or `**Scientist:**` (shown as indented chat lines), `**bold**` and `` `code` ``.
"""
import argparse, json, re, pathlib, sys

ap = argparse.ArgumentParser()
ap.add_argument("out_dir")
ap.add_argument("--source", default="GUIDE.md")
ap.add_argument("--tab")
ap.add_argument("--patch", metavar="DOC.json")
args = ap.parse_args()

root = pathlib.Path(__file__).resolve().parent.parent
src = (root / args.source).read_text()
out_dir = pathlib.Path(args.out_dir)
out_dir.mkdir(parents=True, exist_ok=True)
u16 = lambda s: len(s.encode("utf-16-le")) // 2

BODY_PT, CODE_PT = 10, 7          # 7 pt keeps a 112-character report line on one line
CHAT = re.compile(r"^\*\*(Assistant|Scientist):\*\*")
LISTS = {"step": "NUMBERED_DECIMAL_ALPHA_ROMAN", "boxitem": "BULLET_DISC_CIRCLE_SQUARE",
         "item": "BULLET_DISC_CIRCLE_SQUARE"}

paras = []   # each: {"kind": title|h2|step|item|body|chat|boxlabel|boxitem|codeline, "text", "bold", "code"}
rows = []

def inline(md):
    out, bold, code, i = "", [], [], 0
    pat = re.compile(r"\*\*(.+?)\*\*|`(.+?)`")
    for m in pat.finditer(md):
        out += md[i:m.start()]
        a = u16(out)
        inner = m.group(1) if m.group(1) is not None else m.group(2)
        out += inner
        (bold if m.group(1) is not None else code).append((a, u16(out)))
        i = m.end()
    out += md[i:]
    return out, bold, code

def add(kind, md):
    text, bold, code = inline(" ".join(md.split()))
    paras.append({"kind": kind, "text": text, "bold": bold, "code": code})

# Fenced code blocks become placeholder blocks first, so the blank-line split below cannot cut them.
fences, lines_out, inside = [], [], None
for ln in src.strip().split("\n"):
    if ln.startswith("```"):
        if inside is None:
            inside = []
        else:
            fences.append(inside)
            lines_out += ["", f"\x00FENCE{len(fences) - 1}", ""]
            inside = None
        continue
    (inside if inside is not None else lines_out).append(ln)

blocks = re.split(r"\n\s*\n", "\n".join(lines_out).strip())
merged = []
for b in blocks:                       # glue blockquote pieces that a bare ">" line separated
    if merged and b.lstrip().startswith(">") and merged[-1].lstrip().startswith(">"):
        merged[-1] += "\n" + b
    else:
        merged.append(b)

def list_items(lines, marker):
    item = None
    for ln in lines:
        m = re.match(marker, ln)
        if m:
            if item is not None: yield item
            item = ln[m.end():]
        else:
            item += " " + ln.strip()
    if item is not None: yield item

for b in merged:
    lines = b.split("\n")
    if lines[0].startswith("\x00FENCE"):
        for ln in fences[int(lines[0][6:])]:
            if ln.strip():
                paras.append({"kind": "codeline", "text": ln.rstrip(), "bold": [], "code": []})
    elif lines[0].startswith("# "):
        add("title", lines[0][2:])
    elif lines[0].startswith("## "):
        add("h2", lines[0][3:])
    elif lines[0].startswith("|"):
        for ln in lines:
            cells = [c.strip() for c in ln.strip().strip("|").split("|")]
            if all(set(c) <= set("-: ") for c in cells):
                continue
            rows.append([inline(c) for c in cells])
        paras.append({"kind": "TABLE"})
    elif re.match(r"\d+\. ", lines[0]):
        for item in list_items(lines, r"\d+\. "):
            add("step", item)
    elif lines[0].startswith("- "):
        for item in list_items(lines, r"- "):
            add("item", item)
    elif lines[0].startswith(">"):
        item = None
        for ln in lines:
            ln = re.sub(r"^>\s?", "", ln)
            if not ln.strip():
                continue
            if ln.startswith("- "):
                if item is not None: add("boxitem", item)
                item = ln[2:]
            elif item is None:
                add("boxlabel", ln)
            else:
                item += " " + ln.strip()
        if item is not None: add("boxitem", item)
    else:
        add("chat" if CHAT.match(lines[0]) else "body", " ".join(lines))

# Text: every paragraph but the table placeholder, joined by newlines; the doc's own final newline ends the last.
real = [p for p in paras if p["kind"] != "TABLE"]
text, pos = "", 1
for k, p in enumerate(real):
    p["start"] = pos
    text += p["text"] + ("\n" if k < len(real) - 1 else "")
    pos += u16(p["text"]) + 1
    p["end"] = pos                      # end index, including the paragraph's newline
anchor = None
for k, p in enumerate(paras):
    if p["kind"] == "TABLE":
        anchor = paras[k - 1]["text"]

rng = lambda a, b: {"startIndex": a, "endIndex": b}
pstyle = lambda p, style, fields: {"updateParagraphStyle": {"range": rng(p["start"], p["end"]),
                                   "paragraphStyle": style, "fields": fields}}
pt = lambda n: {"magnitude": n, "unit": "PT"}
reqs = [{"insertText": {"location": {"index": 1}, "text": text}}]
for p in real:
    if p["kind"] in ("title", "h2"):
        reqs.append(pstyle(p, {"namedStyleType": "HEADING_1" if p["kind"] == "title" else "HEADING_2"},
                           "namedStyleType"))
        above, below = (0, 8) if p["kind"] == "title" else (12, 4)
        reqs.append(pstyle(p, {"spaceAbove": pt(above), "spaceBelow": pt(below)}, "spaceAbove,spaceBelow"))
if real:
    reqs.append(pstyle({"start": 1, "end": real[-1]["end"]}, {"lineSpacing": 100}, "lineSpacing"))

groups = []                             # runs of consecutive paragraphs of one kind
for p in real:
    if groups and groups[-1][0]["kind"] == p["kind"]:
        groups[-1].append(p)
    else:
        groups.append([p])
for g in groups:
    if g[0]["kind"] in LISTS:
        reqs.append({"createParagraphBullets": {"range": rng(g[0]["start"], g[-1]["end"]),
                                                "bulletPreset": LISTS[g[0]["kind"]]}})
# Styling is grouped: one request per run of consecutive paragraphs of a kind, so a long page stays small.
if real:
    reqs.append({"updateTextStyle": {"range": rng(1, real[-1]["end"] - 1), "textStyle": {"fontSize": pt(BODY_PT)},
                                     "fields": "fontSize"}})
for p in real:
    for a, b in p["bold"]:
        reqs.append({"updateTextStyle": {"range": rng(p["start"] + a, p["start"] + b), "textStyle": {"bold": True}, "fields": "bold"}})
    for a, b in p["code"]:
        reqs.append({"updateTextStyle": {"range": rng(p["start"] + a, p["start"] + b),
                     "textStyle": {"weightedFontFamily": {"fontFamily": "Roboto Mono"}}, "fields": "weightedFontFamily"}})
for g in groups:
    kind, first, last = g[0]["kind"], g[0], g[-1]
    span = {"start": first["start"], "end": last["end"]}
    if kind in ("title", "h2"):
        reqs.append({"updateTextStyle": {"range": rng(first["start"], last["end"] - 1), "textStyle": {},
                                         "fields": "fontSize"}})
    if kind == "codeline":
        reqs.append({"updateTextStyle": {"range": rng(first["start"], last["end"] - 1),
                     "textStyle": {"fontSize": pt(CODE_PT), "weightedFontFamily": {"fontFamily": "Roboto Mono"}},
                     "fields": "fontSize,weightedFontFamily"}})
        reqs.append(pstyle(span, {"spaceAbove": pt(0), "spaceBelow": pt(0), "indentStart": pt(10),
                                  "shading": {"backgroundColor": {"color": {"rgbColor": {"red": 0.95, "green": 0.95, "blue": 0.95}}}}},
                           "spaceAbove,spaceBelow,indentStart,shading"))
    if kind == "chat":
        reqs.append(pstyle(span, {"indentStart": pt(14), "spaceBelow": pt(4)}, "indentStart,spaceBelow"))
    if kind == "body": reqs.append(pstyle(span, {"spaceBelow": pt(8)}, "spaceBelow"))
    if kind == "boxlabel": reqs.append(pstyle(span, {"spaceBelow": pt(3)}, "spaceBelow"))
for g in groups:
    if g[0]["kind"] in LISTS or g[0]["kind"] in ("codeline", "chat"):
        reqs.append(pstyle(g[-1], {"spaceBelow": pt(8)}, "spaceBelow"))

def with_tab(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("location", "range", "tableStartLocation") and isinstance(v, dict):
                v["tabId"] = args.tab
            with_tab(v)
    elif isinstance(obj, list):
        for v in obj:
            with_tab(v)
    return obj

if args.tab:
    with_tab(reqs)
json.dump(reqs, open(out_dir / "requests.json", "w"), ensure_ascii=False, separators=(",", ":"))
json.dump([[c[0] for c in r] for r in rows], open(out_dir / "rows.json", "w"), ensure_ascii=False, indent=1)

if args.patch:
    # In-place update of an existing tab whose paragraphs and table have the same shape as the Markdown.
    # Each changed paragraph's text is replaced; its font size and font are kept, bold and code font reapplied.
    doc = json.load(open(args.patch))
    doc = doc.get("content", doc)
    def tabs(ts):
        for t in ts:
            yield t
            yield from tabs(t.get("childTabs", []))
    all_tabs = list(tabs(doc["tabs"]))
    tab = next((t for t in all_tabs if t["tabProperties"]["tabId"] == args.tab), None) if args.tab else all_tabs[0]
    if tab is None:
        sys.exit(f"no tab {args.tab} in {args.patch}")
    found = []
    def walk(els):
        for e in els:
            if "paragraph" in e:
                runs = [r for r in e["paragraph"]["elements"] if "textRun" in r]
                t = "".join(r["textRun"]["content"] for r in runs)
                if t.strip():
                    found.append((e["startIndex"], e["endIndex"], t.rstrip("\n"), runs[0]["textRun"]["textStyle"]))
            if "table" in e:
                for row in e["table"]["tableRows"]:
                    for cell in row["tableCells"]:
                        walk(cell["content"])
    walk(tab["documentTab"]["body"]["content"])
    wanted = []
    for p in paras:
        if p["kind"] == "TABLE":
            for k, r in enumerate(rows):
                for text_, bold, code in r:
                    wanted.append((text_, [(0, u16(text_))] if k == 0 else bold, code, False))
        else:
            wanted.append((p["text"], p["bold"], p["code"], p["kind"] == "codeline"))
    if len(found) != len(wanted):
        sys.exit(f"shape differs: Doc has {len(found)} paragraphs, {args.source} {len(wanted)}; rebuild instead")
    patch = []
    for (start, end, old, style0), (new, bold, code, mono) in reversed(list(zip(found, wanted))):
        if old == new:
            continue
        patch.append({"deleteContentRange": {"range": rng(start, end - 1)}})
        patch.append({"insertText": {"location": {"index": start}, "text": new}})
        style = {k: style0[k] for k in ("fontSize", "weightedFontFamily") if k in style0 and (k != "weightedFontFamily" or mono)}
        patch.append({"updateTextStyle": {"range": rng(start, start + u16(new)), "textStyle": style,
                      "fields": "bold,italic,weightedFontFamily,fontSize"}})
        for a, b in bold:
            patch.append({"updateTextStyle": {"range": rng(start + a, start + b), "textStyle": {"bold": True}, "fields": "bold"}})
        for a, b in code:
            patch.append({"updateTextStyle": {"range": rng(start + a, start + b),
                          "textStyle": {"weightedFontFamily": {"fontFamily": "Roboto Mono"}}, "fields": "weightedFontFamily"}})
    if args.tab:
        with_tab(patch)
    json.dump(patch, open(out_dir / "patch.json", "w"), ensure_ascii=False)
    print("changed paragraphs:", sum(1 for r in patch if "insertText" in r), "patch requests:", len(patch))
print("paragraphs:", [(p["kind"], p.get("start"), p.get("end")) for p in paras])
print("text units:", u16(text), "requests:", len(reqs), "table:", f"{len(rows)} x {len(rows[0])}" if rows else "none")
print("anchor paragraph:", anchor)
print("non-ascii:", sorted({c for c in text if ord(c) > 127}))
