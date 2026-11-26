"""The file formats BroadBox reads for an answer handed in as a file (contract 8.5), and their writers.

A reader turns the bytes of a collected file into the value the field would have had inline: a `values` CSV
becomes the nested object, a `set` JSONL file the list of members, and so on. The built-in checks of
`submission.py` then run on that value exactly as on an inline one, so a file answer and an inline answer are
held to the same rules and reach creator code in the same shape (6.6). A `table` is always a file; it is read
into a list of rows, one object per row. A `file` field is never read: creator code gets the frozen copy.

A reader never raises for anything in the file. What it cannot read becomes a problem object of 7.2, computed
from the bytes, the declaration and the public lists only, so a refusal says nothing about the hidden state.

The writers do the reverse for BroadBox's own callers that hold an answer in memory (`check`, a scripted
strategy): they write it as the agent would, and the box server reads it back through the same path. A value
that the file format cannot express raises `Unwritable`.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import zlib
from pathlib import Path

from broadbox.config import canonical_json
from broadbox.replay.table import as_decimal, number_text
from broadbox.text import results as words
from broadbox.text.platform import FILE_EXPANDED_MIB, MIB

from .reading import number_in_text, parse_text
from .submission import item_key, list_name, public_list


class Unwritable(ValueError):
    """An in-memory value that the field's file format cannot express."""


class FileRef(str):
    """The path of a file, held where an answer's values are held (an example's `file` field). Anything that
    copies the answer as JSON sees the path as text; `write` and `for_creator` read the file."""


def for_creator(variant, answer):
    """An answer held in memory as creator code receives it: each `file` field becomes the upload of its bytes,
    as the box server hands over a frozen copy (6.6). Raises `Unwritable` for a `file` field whose bytes are not
    at hand (a locked answer's reference to a copy in another run's folder)."""
    from broadbox.runtime.wire import Upload

    if not isinstance(answer, dict):
        return answer
    out = dict(answer)
    for name, f in variant.final_submission.fields.items():
        if f.type != "file" or out.get(name) is None or isinstance(out[name], Upload):
            continue
        if isinstance(out[name], dict):
            raise Unwritable(f"the file of `{name}` is a reference to a copy that is not at hand")
        data = file_bytes(out[name])
        out[name] = Upload(f.file_name, hashlib.sha256(data).hexdigest(), len(data), data)
    return out


def split_suffix(name: str) -> tuple[str, bool]:
    """(the format suffix, compressed?) of a file name: `predictions.csv.gz` -> (`.csv`, True)."""
    lower = name.lower()
    gz = lower.endswith(".gz")
    if gz:
        lower = lower[:-3]
    dot = lower.rfind(".")
    return (lower[dot:] if dot > 0 else ""), gz


# --- reading -----------------------------------------------------------------------------------------------

def read(field, data: bytes, public: dict) -> tuple[object, list, list]:
    """(value, problems, tolerated) for the bytes of one collected file. `value` is None when there are
    problems. `tolerated` holds codes of `broadbox.text.results.TOLERATED`."""
    suffix, gz = split_suffix(field.file_name)
    problems: list = []
    tolerated: list = []
    if gz:
        data = _gunzip(field, data, problems)
        if data is None:
            return None, problems, tolerated
    try:
        value = _READERS[(field.type, suffix)](field, data, public, problems, tolerated)
    except RecursionError:
        problems.append(words.file_problem(field, words.json_file_rule("JSON nested at most a few levels deep"),
                                           "nested too deeply to read"))
        value = None
    return (None if problems else value), problems, tolerated


def _gunzip(field, data: bytes, problems: list) -> bytes | None:
    cap = FILE_EXPANDED_MIB * MIB
    out = io.BytesIO()
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as g:
            while True:
                chunk = g.read(1 << 20)
                if not chunk:
                    break
                out.write(chunk)
                if out.tell() > cap:
                    problems.append(words.file_problem(field, words.file_expanded_rule(FILE_EXPANDED_MIB), "more"))
                    return None
    except (OSError, EOFError, zlib.error):
        problems.append(words.file_problem(field, words.FILE_GZIP_RULE, "data that is not gzip"))
        return None
    return out.getvalue()


def _text(field, data: bytes, problems: list, tolerated: list) -> str | None:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        problems.append(words.file_problem(field, words.FILE_UTF8_RULE, "bytes that are not UTF-8"))
        return None
    if "\r" in text:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        if "windows_line_endings" not in tolerated:
            tolerated.append("windows_line_endings")
    return text


def _json(field, data, problems, tolerated, what: str):
    text = _text(field, data, problems, tolerated)
    if text is None:
        return None
    try:
        return parse_text(text)
    except ValueError as e:
        problems.append(words.file_problem(field, words.json_file_rule(what), f"not JSON ({_short(e)})"))
        return None


def _short(error: Exception) -> str:
    text = str(error)
    return text if len(text) <= 60 else text[:57] + "..."


def _jsonl(field, data, problems, tolerated) -> list | None:
    text = _text(field, data, problems, tolerated)
    if text is None:
        return None
    out = []
    for n, line in enumerate(text.split("\n"), start=1):
        if not line.strip():
            continue
        try:
            out.append(parse_text(line))
        except ValueError:
            problems.append(words.file_problem(field, words.JSONL_RULE, words.jsonl_got(n)))
            if len(problems) >= 10:
                break
    return out


def _csv(field, data, problems, tolerated, columns: list[str]):
    """(header as declared, rows as lists of cells with their line numbers) or None. Columns may come in any
    order and in any case; a header in another case is a tolerated near-miss (8.2)."""
    text = _text(field, data, problems, tolerated)
    if text is None:
        return None
    try:
        lines = list(csv.reader(io.StringIO(text, newline="")))
    except csv.Error as e:
        problems.append(words.file_problem(field, words.csv_header_rule(columns), f"not CSV ({_short(e)})"))
        return None
    lines = [(n, row) for n, row in enumerate(lines, start=1) if any(cell.strip() for cell in row)]
    if not lines:
        problems.append(words.file_problem(field, words.csv_header_rule(columns), "an empty file"))
        return None
    header = [cell.strip() for cell in lines[0][1]]
    wanted = {c.lower(): c for c in columns}
    if len(header) != len(columns) or {h.lower() for h in header} != set(wanted):
        problems.append(words.file_problem(field, words.csv_header_rule(columns), ",".join(header)))
        return None
    if any(h != wanted[h.lower()] for h in header) and "header_case" not in tolerated:
        tolerated.append("header_case")
    order = [wanted[h.lower()] for h in header]
    rows = []
    for n, row in lines[1:]:
        if len(row) != len(order):
            problems.append(words.file_problem(field, words.csv_row_rule(len(order)), words.csv_row_got(n, len(row))))
            if len(problems) >= 10:
                return None
            continue
        rows.append((n, {c: cell.strip() for c, cell in zip(order, row)}))
    return rows


def _cell_number(cell: str):
    """A CSV cell is text: one that holds a number is that number, anything else stays text for the field's
    own rule to refuse."""
    d = number_in_text(cell)
    return d if d is not None else cell


def _values_csv(field, data, public, problems, tolerated):
    lists = [list_name(k) for k in field.declaration.get("keys", ())]
    rows = _csv(field, data, problems, tolerated, lists + [field.name])
    if rows is None:
        return None
    out: dict = {}
    seen: dict = {}
    for n, row in rows:
        keys = [row[name] for name in lists]
        if tuple(keys) in seen:
            problems.append(words.file_problem(field, words.repeated_row_rule(lists), words.repeated_row_got(n, keys)))
            continue
        seen[tuple(keys)] = n
        node = out
        for k in keys[:-1]:
            child = node.setdefault(k, {})
            if not isinstance(child, dict):
                break
            node = child
        node[keys[-1]] = _cell_number(row[field.name])
    return out


def _values_json(field, data, public, problems, tolerated):
    return _json(field, data, problems, tolerated, "one object nested by the key lists")


def _values_npy(field, data, public, problems, tolerated):
    import numpy as np

    lists = [public_list(public, k) for k in field.declaration.get("keys", ())]
    shape = tuple(len(items) for items in lists)
    try:
        array = np.load(io.BytesIO(data), allow_pickle=False)
    except (ValueError, OSError, EOFError) as e:
        got = "pickled objects" if "pickle" in str(e).lower() else "not a .npy file"
        problems.append(words.file_problem(field, words.npy_rule(), got))
        return None
    if not isinstance(array, np.ndarray) or array.dtype.kind not in "iuf":
        problems.append(words.file_problem(field, words.npy_rule(), f"an array of {getattr(array, 'dtype', '?')}"))
        return None
    if array.shape != shape:
        problems.append(words.file_problem(field, words.npy_rule(shape),
                                           "shape (" + ", ".join(f"{n:,}" for n in array.shape) + ")"))
        return None
    keys = [[item_key(i) for i in items] for items in lists]

    def nest(depth, index):
        if depth == len(keys):
            x = array[tuple(index)].item()
            d = None if isinstance(x, int) else as_decimal(x)
            return x if d is None else d
        return {k: nest(depth + 1, index + [i]) for i, k in enumerate(keys[depth])}
    return nest(0, [])


def _set_json(field, data, public, problems, tolerated):
    value = _json(field, data, problems, tolerated, "one list of members")
    if value is not None and not isinstance(value, list):
        problems.append(words.file_problem(field, words.json_file_rule("one list of members"),
                                           "a JSON " + type(value).__name__.replace("dict", "object")))
        return None
    return value


def _set_jsonl(field, data, public, problems, tolerated):
    return _jsonl(field, data, problems, tolerated)


def _set_txt(field, data, public, problems, tolerated):
    text = _text(field, data, problems, tolerated)
    return None if text is None else [line for line in text.split("\n") if line.strip()]


def _text_file(field, data, public, problems, tolerated):
    return _text(field, data, problems, tolerated)


def _request_json(field, data, public, problems, tolerated):
    return _json(field, data, problems, tolerated, "one request object")


def _columns(field) -> dict:
    columns = field.declaration.get("columns")
    return columns if isinstance(columns, dict) else {}


def _table_csv(field, data, public, problems, tolerated):
    columns = _columns(field)
    rows = _csv(field, data, problems, tolerated, list(columns))
    if rows is None:
        return None
    out = []
    for _n, row in rows:
        out.append({c: (_cell_number(row[c]) if (columns[c] or {}).get("type") == "number" else row[c])
                    for c in columns})
    return out


def _table_jsonl(field, data, public, problems, tolerated):
    return _jsonl(field, data, problems, tolerated)


def _table_json(field, data, public, problems, tolerated):
    value = _json(field, data, problems, tolerated, "one list of row objects")
    if value is not None and not isinstance(value, list):
        problems.append(words.file_problem(field, words.json_file_rule("one list of row objects"),
                                           "a JSON " + type(value).__name__.replace("dict", "object")))
        return None
    return value


_READERS = {
    ("values", ".csv"): _values_csv, ("values", ".json"): _values_json, ("values", ".npy"): _values_npy,
    ("set", ".json"): _set_json, ("set", ".jsonl"): _set_jsonl, ("set", ".txt"): _set_txt,
    ("table", ".csv"): _table_csv, ("table", ".jsonl"): _table_jsonl, ("table", ".json"): _table_json,
    ("text", ".md"): _text_file, ("text", ".txt"): _text_file,
    ("request", ".json"): _request_json,
}


# --- writing -----------------------------------------------------------------------------------------------

def write(field, value, public: dict) -> bytes:
    """The bytes of the file an agent would write for `value`. Raises `Unwritable`."""
    if field.type == "file":
        raw = file_bytes(value)
    else:
        suffix, gz = split_suffix(field.file_name)
        writer = _WRITERS.get((field.type, suffix))
        if writer is None:
            raise Unwritable(f"no writer for a {field.type} field in a {suffix} file")
        raw = writer(field, value, public)
        if gz:
            raw = gzip.compress(raw, mtime=0)
    return raw


def file_bytes(value) -> bytes:
    """The content of a `file` field held in memory: bytes, text, or the path of a file."""
    if isinstance(value, (bytes, bytearray)):
        return bytes(value)
    if isinstance(value, FileRef):
        return Path(value).read_bytes()
    if isinstance(value, str):
        return value.encode("utf-8")
    if isinstance(value, Path):
        return value.read_bytes()
    raise Unwritable("a file field's value is bytes, text or a path")


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    d = as_decimal(value)
    if d is not None:
        return number_text(d)
    return canonical_json(value)


def _csv_bytes(header, rows) -> bytes:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    return out.getvalue().encode("utf-8")


def _json_bytes(value) -> bytes:
    try:
        return (canonical_json(value) + "\n").encode("utf-8")
    except (TypeError, ValueError) as e:
        raise Unwritable(str(e)) from e


def _write_values_csv(field, value, public):
    lists = [list_name(k) for k in field.declaration.get("keys", ())]
    rows: list = []

    def walk(node, keys):
        if len(keys) == len(lists):
            rows.append(keys + [_cell(node)])
            return
        if not isinstance(node, dict):
            raise Unwritable("a values answer that is not nested by every key list")
        for k, v in node.items():
            walk(v, keys + [str(k)])
    walk(value, [])
    return _csv_bytes(lists + [field.name], rows)


def _write_values_npy(field, value, public):
    import numpy as np

    lists = [public_list(public, k) for k in field.declaration.get("keys", ())]
    keys = [[item_key(i) for i in items] for items in lists]

    def grid(node, depth):
        if depth == len(keys):
            d = as_decimal(node)
            if d is None:
                raise Unwritable("a value that is not a number")
            return float(d)
        if not isinstance(node, dict) or set(map(str, node)) != set(keys[depth]):
            raise Unwritable("an incomplete values answer")
        return [grid(node[k] if k in node else node[_numeric_key(node, k)], depth + 1) for k in keys[depth]]
    out = io.BytesIO()
    np.save(out, np.array(grid(value, 0), dtype=float), allow_pickle=False)
    return out.getvalue()


def _numeric_key(node: dict, key: str):
    for k in node:
        if str(k) == key:
            return k
    raise Unwritable("an incomplete values answer")


def _write_list_json(field, value, public):
    if not isinstance(value, list):
        raise Unwritable("not a list")
    return _json_bytes(value)


def _write_jsonl(field, value, public):
    if not isinstance(value, list):
        raise Unwritable("not a list")
    try:
        return "".join(canonical_json(v) + "\n" for v in value).encode("utf-8")
    except (TypeError, ValueError) as e:
        raise Unwritable(str(e)) from e


def _write_set_txt(field, value, public):
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() and "\n" not in v and "\r" not in v
                                              for v in value):
        raise Unwritable("a .txt set holds one text member per line")
    return "".join(v + "\n" for v in value).encode("utf-8")


def _write_text(field, value, public):
    if not isinstance(value, str):
        raise Unwritable("text")
    return value.encode("utf-8")


def _write_request(field, value, public):
    return _json_bytes(value)


def _write_table_csv(field, value, public):
    columns = list(_columns(field))
    if not isinstance(value, list) or not all(isinstance(r, dict) for r in value):
        raise Unwritable("a table is a list of row objects")
    if any(c not in r for r in value for c in columns):
        raise Unwritable("a CSV row has a cell for every column; a missing one reads as an empty cell")
    extra: list = []
    for r in value:
        extra += [k for k in r if k not in columns and k not in extra]
    header = columns + extra
    return _csv_bytes(header, [[_cell(r.get(c)) for c in header] for r in value])


_WRITERS = {
    ("values", ".csv"): _write_values_csv, ("values", ".json"): lambda f, v, p: _json_bytes(v),
    ("values", ".npy"): _write_values_npy,
    ("set", ".json"): _write_list_json, ("set", ".jsonl"): _write_jsonl, ("set", ".txt"): _write_set_txt,
    ("table", ".csv"): _write_table_csv, ("table", ".jsonl"): _write_jsonl, ("table", ".json"): _write_list_json,
    ("text", ".md"): _write_text, ("text", ".txt"): _write_text,
    ("request", ".json"): _write_request,
}
