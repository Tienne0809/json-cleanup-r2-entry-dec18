#!/usr/bin/env python3
"""Perfectly clean dirty JSON into valid JSON.

Reads stdin (or a file), writes valid JSON to stdout (or -o FILE).
Tolerant single-pass parser (not regex rewriting, so string contents are
never corrupted). Handles, among others:

  trailing / missing / doubled commas, semicolons as separators
  single-quoted, backtick and smart-quoted strings; unquoted keys and
  unquoted string values; //, /* */ and # comments
  NaN / Infinity / -Infinity / undefined / None / True / False
  duplicate keys (last wins), control characters and raw newlines in
  strings, invalid escapes, lone surrogates, BOM, code fences, JSONP
  wrappers, leading/trailing prose, NDJSON / multiple top-level values
  hex/binary/octal numbers, leading +, .5, 5., 0123, 1_000, dates and
  versions left as strings, truncated input (missing closers/quotes),
  = and => instead of :, array holes, deeply nested structures

Output is always valid JSON and cleaning is idempotent:
clean(clean(x)) == clean(x). Empty input cleans to null.

Usage:
  python3 main.py [FILE] [--pretty | --indent N] [--sort-keys] [-o OUT]
  cat dirty.json | python3 main.py --pretty
"""
import json
import re
import sys

WS = " \t\r\n\v\f\ufeff\u00a0"
QUOTES = {'"': '"', "'": "'", "`": "`", "“": "”", "‘": "’"}
ESCAPES = {'"': '"', "'": "'", "`": "`", "\\": "\\", "/": "/",
           "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t",
           "v": "\v", "0": "\0", "a": "\a", "e": "\x1b"}
LITERALS = {"true": True, "false": False, "null": None, "none": None,
            "undefined": None, "nil": None, "nan": None,
            "infinity": None, "inf": None}
# A following "key": on the next line means a string was left unclosed.
NEXT_KEY = re.compile(r'\s*["\'][^"\']*["\']\s*[:=]')
NEXT_BARE_KEY = re.compile(r"\s+[A-Za-z_$][\w$-]*\s*[:=](?![=>])")
JSONP = re.compile(r"\s*[A-Za-z_$][\w$.]*\s*\((.*)\)\s*;?\s*$", re.S)
INF_NAN = re.compile(r"[+-]?(?:Infinity|inf|NaN)\b", re.I)
KEY_RE = re.compile(r"[\w$.\-@/]+")
ESC_NEEDED = re.compile(r'["\\\x00-\x1f]')
STRING_SPECIAL = {q: re.compile("[" + re.escape(q) + r"\\" +
                                ("\n" if q == '"' else "") + "]")
                  for q in ('"', "'", "`", "”", "’")}


class Parser:
    __slots__ = ("s", "n", "i")

    def __init__(self, s):
        self.s, self.n, self.i = s, len(s), 0

    # -- low level -----------------------------------------------------
    def skip(self):
        """Skip whitespace and //, /* */, # comments."""
        s, n, i = self.s, self.n, self.i
        while i < n:
            c = s[i]
            if c in WS:
                i += 1
            elif c == "#" :
                j = s.find("\n", i)
                i = n if j < 0 else j + 1
            elif c == "/" and i + 1 < n and s[i + 1] == "/":
                j = s.find("\n", i)
                i = n if j < 0 else j + 1
            elif c == "/" and i + 1 < n and s[i + 1] == "*":
                j = s.find("*/", i + 2)
                i = n if j < 0 else j + 2
            else:
                break
        self.i = i

    def peek(self):
        i = self.i
        if i < self.n:
            c = self.s[i]
            if c not in WS and c not in "#/":
                return c
        self.skip()
        return self.s[self.i] if self.i < self.n else ""

    # -- strings -------------------------------------------------------
    def string(self):
        s, n = self.s, self.n
        close = QUOTES[s[self.i]]
        i = self.i + 1
        out = []
        special = STRING_SPECIAL[close]
        while i < n:
            m = special.search(s, i)
            if m is None:
                out.append(s[i:])
                i = n
                break
            if m.start() > i:
                out.append(s[i:m.start()])
                i = m.start()
            c = s[i]
            if c == "\\" and i + 1 < n:
                e = s[i + 1]
                if e == "u":
                    hex4 = s[i + 2:i + 6]
                    if len(hex4) == 4 and all(ch in "0123456789abcdefABCDEF"
                                              for ch in hex4):
                        code = int(hex4, 16)
                        i += 6
                        if 0xD800 <= code <= 0xDBFF:  # high surrogate
                            if s[i:i + 2] == "\\u":
                                h2 = s[i + 2:i + 6]
                                if len(h2) == 4 and all(
                                        ch in "0123456789abcdefABCDEF"
                                        for ch in h2):
                                    lo = int(h2, 16)
                                    if 0xDC00 <= lo <= 0xDFFF:
                                        code = (0x10000 + ((code - 0xD800) << 10)
                                                + (lo - 0xDC00))
                                        i += 6
                                    else:
                                        code = 0xFFFD
                                else:
                                    code = 0xFFFD
                            else:
                                code = 0xFFFD
                        elif 0xDC00 <= code <= 0xDFFF:  # lone low surrogate
                            code = 0xFFFD
                        out.append(chr(code))
                    else:  # e.g. a Windows path C:\Users -- keep verbatim
                        out.append("\\u")
                        i += 2
                elif e == "x":
                    hex2 = s[i + 2:i + 4]
                    if len(hex2) == 2 and all(ch in "0123456789abcdefABCDEF"
                                              for ch in hex2):
                        out.append(chr(int(hex2, 16)))
                        i += 4
                    else:
                        out.append("\\x")
                        i += 2
                elif e in ESCAPES:
                    out.append(ESCAPES[e])
                    i += 2
                elif e in "\r\n":  # line continuation
                    i += 2
                    if e == "\r" and i < n and s[i] == "\n":
                        i += 1
                else:  # unknown escape: keep backslash (paths, regexes)
                    out.append("\\" + e)
                    i += 2
            elif c == close:
                # A quote followed by a letter is content, not the end:
                # 'don't', "say "hi" ok". A quote followed by structure,
                # whitespace-then-structure, or EOF really closes.
                j = i + 1
                while j < n and s[j] in " \t":
                    j += 1
                nxt = s[j] if j < n else ""
                if nxt == "" or nxt in ",}]):;=\r\n\"'`“‘[{0123456789-+#/" \
                        or (close != '"' and nxt in WS):
                    i += 1
                    break
                out.append(c)
                i += 1
            elif c == "\n" and close == '"':
                # Raw newline: part of the string, unless the next line
                # clearly starts a new key / closes a container, which
                # means this string was simply never closed.
                k = i + 1
                while k < n and s[k] in " \t":
                    k += 1
                if NEXT_KEY.match(s, i + 1) or s[k:k + 1] in ("}", "]"):
                    break
                out.append("\n")
                i += 1
            else:
                out.append(c)  # control chars kept; serializer escapes
                i += 1
        self.i = i
        return "".join(out)

    # -- numbers and barewords -----------------------------------------
    def atom(self):
        """Parse a number, literal, or unquoted string value."""
        s, n, i = self.s, self.n, self.i
        start = i
        c0 = s[i]
        # Signed Infinity / NaN
        m = INF_NAN.match(s, i) if c0 in "+-iInN" else None
        if m:
            self.i = m.end()
            return None
        c = s[i]
        if c.isdigit() or (c in "+-." and i + 1 < n
                           and (s[i + 1].isdigit()
                                or (s[i + 1] == "." and i + 2 < n
                                    and s[i + 2].isdigit()))):
            j = i
            if s[j] in "+-":
                j += 1
            # 0x / 0b / 0o integers
            if s[j:j + 1] == "0" and j + 1 < n and s[j + 1] in "xXbBoO":
                kind = s[j + 1].lower()
                digits = {"x": "0123456789abcdefABCDEF_",
                          "b": "01_", "o": "01234567_"}[kind]
                k = j + 2
                while k < n and s[k] in digits:
                    k += 1
                if k > j + 2 and not (k < n and (s[k].isalnum() or s[k] in "_-.")):
                    self.i = k
                    val = int(s[j + 2:k].replace("_", ""),
                              {"x": 16, "b": 2, "o": 8}[kind])
                    return -val if s[i] == "-" else val
            k = j
            while k < n and (s[k].isdigit() or s[k] == "_"):
                k += 1
            is_float = False
            if k < n and s[k] == "." and not (k + 1 < n and s[k + 1] == "."):
                # Fraction, unless this is a version like 1.2.3 (a second
                # dot after the fraction) -- handled by suffix check below.
                is_float = True
                k += 1
                while k < n and (s[k].isdigit() or s[k] == "_"):
                    k += 1
            if k < n and s[k] in "eE":
                e = k + 1
                if e < n and s[e] in "+-":
                    e += 1
                if e < n and s[e].isdigit():
                    is_float = True
                    k = e
                    while k < n and (s[k].isdigit() or s[k] == "_"):
                        k += 1
            if k < n and (s[k].isalpha() or s[k] in "_%-."):
                # 2024-01-01, 1.2.3, 12px, 50% : one string token.
                return self.bareword()
            self.i = k
            text = s[start:k].replace("_", "")
            try:
                if is_float:
                    val = float(text)
                    return val if val == val and abs(val) != float("inf") else None
                return int(text, 10)  # also normalises 0123, +5, -0
            except ValueError:
                return text
        return self.bareword()

    def bareword(self):
        """Unquoted string: runs to a delimiter, may contain spaces.

        Stops before a quote/bracket, a newline, or a following
        `key:` so missing commas still split correctly.
        """
        s, n, i = self.s, self.n, self.i
        j = i
        while j < n:
            c = s[j]
            if c in ",}];\r\n\"'`“‘{[":
                break
            if c == " " or c == "\t":
                if NEXT_BARE_KEY.match(s, j):
                    break
                # Stop if only delimiters follow the spaces.
                k = j
                while k < n and s[k] in " \t":
                    k += 1
                if k >= n or s[k] in ",}];\r\n\"'`“‘{[" or \
                        (s[k] == "/" and k + 1 < n and s[k + 1] in "/*"):
                    j = k
                    break
            j += 1
        text = s[i:j].strip()
        self.i = j
        if not text:  # stray character: consume one so we always progress
            self.i = i + 1
            return s[i]
        low = text.lower()
        if low in LITERALS:
            return LITERALS[low]
        return text

    def key(self):
        """Object key: quoted, bareword, or number -- always a string."""
        c = self.peek()
        if c in QUOTES:
            return self.string()
        m = KEY_RE.match(self.s, self.i)
        if m is None:  # unknown char: consume it as the key
            self.i += 1
            return c
        self.i = m.end()
        return m.group()

    # -- main iterative parser ------------------------------------------
    def parse_all(self):
        """Parse every top-level value; tolerant of stray separators."""
        values = []
        while True:
            c = self.peek()
            if c == "":
                return values
            if c in ",;}]":
                self.i += 1
                continue
            values.append(self.value())

    def value(self):
        """Parse one value iteratively (explicit stack: no depth limit).

        Frame: [kind, container, pending_key, state]
        obj states: 'key' -> 'sep' -> 'value' -> 'after'
        arr states: 'value' -> 'after'
        """
        stack = []
        result = None
        have = False
        while True:
            if have:
                if not stack:
                    return result
                kind, box, pending, _ = stack[-1]
                if kind == "arr":
                    box.append(result)
                else:
                    box[pending] = result  # duplicate keys: last wins
                stack[-1][3] = "after"
                have = False
                continue
            if not stack:
                c = self.peek()
                if c == "{":
                    self.i += 1
                    stack.append(["obj", {}, None, "key"])
                elif c == "[":
                    self.i += 1
                    stack.append(["arr", [], None, "value"])
                elif c in QUOTES:
                    result, have = self.string(), True
                elif c == "":
                    result, have = None, True
                else:
                    result, have = self.atom(), True
                continue
            frame = stack[-1]
            kind, box, pending, state = frame
            c = self.peek()
            if state == "after":
                if c in ",;":
                    self.i += 1
                    frame[3] = "key" if kind == "obj" else "value"
                elif c == ("}" if kind == "obj" else "]"):
                    self.i += 1
                    result, have = box, True
                    stack.pop()
                elif c == "" or c in "}]":
                    # Truncated, or mismatched closer: close this frame
                    # without consuming a closer that belongs to a parent.
                    if c == "" or (stack and len(stack) == 1):
                        if c:
                            self.i += 1
                    result, have = box, True
                    stack.pop()
                else:  # missing comma: next element/key starts here
                    frame[3] = "key" if kind == "obj" else "value"
                continue
            if kind == "arr":  # state == 'value'
                if c == "]":
                    self.i += 1
                    result, have = box, True
                    stack.pop()
                elif c == "":
                    result, have = box, True
                    stack.pop()
                elif c in ",;":  # hole: [1,,3] / [,1]
                    self.i += 1
                    box.append(None)
                elif c == "{":
                    self.i += 1
                    stack.append(["obj", {}, None, "key"])
                elif c == "[":
                    self.i += 1
                    stack.append(["arr", [], None, "value"])
                elif c in QUOTES:
                    box.append(self.string())
                    frame[3] = "after"
                else:
                    box.append(self.atom())
                    frame[3] = "after"
                continue
            # object states
            if state == "key":
                if c == "}":
                    self.i += 1
                    result, have = box, True
                    stack.pop()
                elif c == "":
                    result, have = box, True
                    stack.pop()
                elif c in ",;":
                    self.i += 1  # stray / doubled comma
                elif c == ":":
                    self.i += 1  # {:1} -- value with no key: drop pair
                    frame[2] = ""
                    frame[3] = "value"
                else:
                    frame[2] = self.key()
                    frame[3] = "sep"
                continue
            if state == "sep":
                if c == ":":
                    self.i += 1
                    frame[3] = "value"
                elif c == "=":
                    self.i += 1
                    if self.s[self.i:self.i + 1] == ">":
                        self.i += 1
                    frame[3] = "value"
                elif c in ",;":
                    self.i += 1
                    box[pending] = None  # {a, b:1}
                    frame[3] = "key"
                elif c == "}":
                    self.i += 1
                    box[pending] = None
                    result, have = box, True
                    stack.pop()
                elif c == "":
                    box[pending] = None
                    result, have = box, True
                    stack.pop()
                else:  # missing colon: {a 1}
                    frame[3] = "value"
                continue
            # state == 'value' inside object
            if c in ",;":
                self.i += 1
                box[pending] = None  # {a:, b:1}
                frame[3] = "key"
            elif c == "}":
                self.i += 1
                box[pending] = None
                result, have = box, True
                stack.pop()
            elif c == "":
                box[pending] = None
                result, have = box, True
                stack.pop()
            elif c == "{":
                self.i += 1
                stack.append(["obj", {}, None, "key"])
            elif c == "[":
                self.i += 1
                stack.append(["arr", [], None, "value"])
            elif c in QUOTES:
                box[pending] = self.string()
                frame[3] = "after"
            else:
                box[pending] = self.atom()
                frame[3] = "after"


def clean(text):
    """Return the cleaned Python value for any dirty-JSON text."""
    if isinstance(text, bytes):
        text = text.decode("utf-8-sig", "replace")
    text = text.strip("\ufeff \t\r\n")
    if not text:
        return None
    # Markdown code fence
    if text.startswith("```"):
        lines = text.splitlines()
        lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
        if not text:
            return None
    # JSONP wrapper: callback({...});
    if text[0].isalpha() or text[0] in "_$":
        m = JSONP.match(text)
        if m and m.group(1).strip()[:1] in "{[\"'0123456789":
            text = m.group(1)
    values = Parser(text).parse_all()
    if not values:
        return None
    if len(values) == 1:
        return values[0]
    containers = [v for v in values if isinstance(v, (dict, list))]
    others = [v for v in values if not isinstance(v, (dict, list))]
    # Prose around one real payload: keep the payload. Several payloads
    # (NDJSON etc.): keep them all as an array.
    if len(containers) == 1 and all(isinstance(v, str) for v in others):
        return containers[0]
    if containers and all(isinstance(v, str) for v in others) \
            and len(containers) == len(values) - len(others) \
            and any(len(v) > 40 for v in others):
        return containers if len(containers) > 1 else containers[0]
    return values


def esc(text):
    """Quote a string; fast path when nothing needs escaping."""
    if ESC_NEEDED.search(text) is None:
        return '"' + text + '"'
    return json.dumps(text, ensure_ascii=False)


def dumps(value, indent=None, sort_keys=False):
    """Iterative JSON serializer: valid output at any nesting depth."""
    out = []
    stack = [(value, 0)]  # items: (value, depth) or literal str starting \x00
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            out.append(item[1:])
            continue
        val, depth = item
        if val is None:
            out.append("null")
        elif val is True:
            out.append("true")
        elif val is False:
            out.append("false")
        elif isinstance(val, float):
            out.append("null" if val != val or abs(val) == float("inf")
                       else repr(val))
        elif isinstance(val, int):
            out.append(str(val))
        elif isinstance(val, str):
            out.append(esc(val))
        elif isinstance(val, list):
            if not val:
                out.append("[]")
            elif indent is None:
                stack.append("\x00]")
                for idx in range(len(val) - 1, -1, -1):
                    stack.append((val[idx], depth + 1))
                    if idx:
                        stack.append("\x00,")
                out.append("[")
            else:
                pad = " " * (indent * (depth + 1))
                stack.append("\x00\n" + " " * (indent * depth) + "]")
                for idx in range(len(val) - 1, -1, -1):
                    stack.append((val[idx], depth + 1))
                    stack.append("\x00" + (",\n" if idx else "\n") + pad)
                out.append("[")
        elif isinstance(val, dict):
            if not val:
                out.append("{}")
            else:
                items = sorted(val.items()) if sort_keys else list(val.items())
                if indent is None:
                    stack.append("\x00}")
                    for idx in range(len(items) - 1, -1, -1):
                        k, v = items[idx]
                        stack.append((v, depth + 1))
                        stack.append("\x00" + ("," if idx else "")
                                     + esc(k) + ":")
                    out.append("{")
                else:
                    pad = " " * (indent * (depth + 1))
                    stack.append("\x00\n" + " " * (indent * depth) + "}")
                    for idx in range(len(items) - 1, -1, -1):
                        k, v = items[idx]
                        stack.append((v, depth + 1))
                        stack.append("\x00" + (",\n" if idx else "\n") + pad
                                     + esc(k) + ": ")
                    out.append("{")
        else:
            out.append(json.dumps(str(val), ensure_ascii=False))
    return "".join(out)

def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    indent, sort_keys, path, out_path = None, False, None, None
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg in ("-h", "--help"):
            print(__doc__)
            return 0
        elif arg == "--pretty":
            indent = 2
        elif arg == "--compact":
            indent = None
        elif arg == "--sort-keys":
            sort_keys = True
        elif arg == "--indent":
            i += 1
            if i >= len(argv):
                print("error: --indent needs a number", file=sys.stderr)
                return 2
            try:
                indent = max(0, int(argv[i]))
            except ValueError:
                print("error: --indent needs a number", file=sys.stderr)
                return 2
        elif arg.startswith("--indent="):
            try:
                indent = max(0, int(arg.split("=", 1)[1]))
            except ValueError:
                print("error: --indent needs a number", file=sys.stderr)
                return 2
        elif arg in ("-o", "--output"):
            i += 1
            if i >= len(argv):
                print("error: -o needs a file", file=sys.stderr)
                return 2
            out_path = argv[i]
        elif arg.startswith("-") and arg != "-":
            print(f"error: unknown option {arg} (try --help)", file=sys.stderr)
            return 2
        elif path is None:
            path = arg
        else:
            print("error: only one input file", file=sys.stderr)
            return 2
        i += 1
    try:
        if path and path != "-":
            with open(path, "rb") as fh:
                raw = fh.read()
        else:
            raw = sys.stdin.buffer.read()
    except OSError as exc:
        print(f"error: cannot read input: {exc}", file=sys.stderr)
        return 2
    text = dumps(clean(raw), indent=indent, sort_keys=sort_keys) + "\n"
    try:
        if out_path:
            with open(out_path, "w", encoding="utf-8") as fh:
                fh.write(text)
        else:
            sys.stdout.buffer.write(text.encode("utf-8", "replace"))
    except OSError as exc:
        print(f"error: cannot write output: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
