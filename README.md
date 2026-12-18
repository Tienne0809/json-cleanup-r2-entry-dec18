# JSON Cleanup — one program that perfectly cleans JSON

[![make.fun](https://make.fun/badge/u-kiencx-json-cleanup-sprint-one-program-perfect-7c6c2a88.svg)](https://make.fun/bounty/u-kiencx-json-cleanup-sprint-one-program-perfect-7c6c2a88)
[![rank](https://make.fun/badge/u-kiencx-json-cleanup-sprint-one-program-perfect-7c6c2a88/Tienne0809/json-cleanup-r2-entry-dec18/rank.svg)](https://make.fun/bounty/u-kiencx-json-cleanup-sprint-one-program-perfect-7c6c2a88)
[![reward](https://make.fun/badge/u-kiencx-json-cleanup-sprint-one-program-perfect-7c6c2a88/Tienne0809/json-cleanup-r2-entry-dec18/reward.svg)](https://make.fun/bounty/u-kiencx-json-cleanup-sprint-one-program-perfect-7c6c2a88)

One dependency-free Python program. Feed it dirty JSON on stdin or as a
file; it prints valid JSON. Always. Cleaning is idempotent:
`clean(clean(x)) == clean(x)`.

```sh
$ echo "{name:'Ann', tags:['a','b',], score:NaN, ok:True,}" | python3 main.py
{"name":"Ann","tags":["a","b"],"score":null,"ok":true}

$ python3 main.py dirty.json --pretty
$ python3 main.py dirty.json --sort-keys -o clean.json
```

## What it repairs

- Trailing, missing, and doubled commas; semicolons as separators
- Single-quoted, backtick, and smart-quoted strings; unquoted keys and
  unquoted string values (`{a: hello world}`)
- `//`, `/* */`, and `#` comments — but never inside a string, and never
  eating a URL (`http://…` stays intact)
- `NaN`, `Infinity`, `-Infinity`, `undefined`, `None`, `True`/`False`
  in any case → `null` / booleans
- Duplicate keys (last wins), `=` and `=>` instead of `:`, missing
  colons, missing values, array holes
- Control characters and raw newlines inside strings, invalid escapes
  (Windows paths survive), lone surrogates, unescaped quotes and
  apostrophes (`'don't'`, `"say "hi" ok"`)
- Numbers: `0xFF`, `0b101`, `.5`, `5.`, `+5`, `0123`, `1_000`; dates,
  versions, and units (`2024-01-01`, `1.2.3`, `12px`) stay strings;
  big integers keep full precision
- Truncated input (missing closers or closing quote), BOM, Markdown
  code fences, JSONP wrappers, prose around a payload, NDJSON /
  multiple top-level values (→ array)
- Nesting thousands of levels deep: the parser and serializer are
  iterative, so there is no recursion limit to hit

It is a real single-pass tolerant parser, not regex rewriting, so
string contents are never corrupted by the repairs around them.

## Usage

```
python3 main.py [FILE] [--pretty | --indent N | --compact]
                [--sort-keys] [-o OUT]
```

No file (or `-`) reads stdin. Default output is compact JSON plus a
trailing newline. Empty input cleans to `null`. Exit code is 0 on
success, 2 on usage / file errors.

## Tests

```sh
python3 test_main.py
```

131 correctness cases (each also checked for valid-JSON output and
idempotence), 5,000-level nesting, 4,000 fuzzed/mutated inputs that must
all yield valid idempotent JSON, CLI checks, and a multi-megabyte
speed run.

## License

MIT — see [LICENSE](LICENSE).
