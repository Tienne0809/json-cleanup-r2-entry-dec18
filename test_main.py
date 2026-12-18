#!/usr/bin/env python3
"""Extensive battery for main.py: correctness, idempotence, CLI, speed."""
import json
import random
import string
import subprocess
import sys
import time

sys.path.insert(0, ".")
from main import clean, dumps

CASES = [
    # already-valid JSON must round-trip exactly (semantically)
    ('{"a":1,"b":[1,2,3],"c":{"d":null}}', {"a": 1, "b": [1, 2, 3], "c": {"d": None}}),
    ('[1,"two",true,false,null,1.5,-2e3]', [1, "two", True, False, None, 1.5, -2000.0]),
    ('"hello"', "hello"), ("42", 42), ("-0.5", -0.5), ("true", True),
    ("null", None), ("{}", {}), ("[]", []), ('{"":""}', {"": ""}),
    ('{"big":123456789012345678901234567890}', {"big": 123456789012345678901234567890}),
    ('{"u":"caf\\u00e9 \\u4e2d\\u6587"}', {"u": "café 中文"}),
    ('{"emoji":"\\ud83d\\ude00"}', {"emoji": "\U0001F600"}),
    # trailing / missing / doubled separators
    ('{"a":1,}', {"a": 1}), ("[1,2,3,]", [1, 2, 3]),
    ('{"a":1 "b":2}', {"a": 1, "b": 2}), ("[1 2 3]", [1, 2, 3]),
    ('{"a":1;;"b":2}', {"a": 1, "b": 2}), ("[1;2;3]", [1, 2, 3]),
    ('{"a":1,,"b":2}', {"a": 1, "b": 2}), ("[1,,3]", [1, None, 3]),
    ("[,1]", [None, 1]), ('{"a":1,,"b":2,}', {"a": 1, "b": 2}),
    ("[1,2]extra", [1, 2]),  # trailing prose word dropped w/ payload
    # quotes and keys
    ("{'a':1}", {"a": 1}), ("{a:1}", {"a": 1}), ("{$a_1:1}", {"$a_1": 1}),
    ("{a-b:1}", {"a-b": 1}), ("{a.b:1}", {"a.b": 1}),
    ('{"a":\'single\'}', {"a": "single"}),
    ("{'a':'don\\'t'}", {"a": "don't"}), ("{'a':'don't'}", {"a": "don't"}),
    ('{"a":"say "hi" ok"}', {"a": 'say "hi" ok'}),
    ("{`a`:`back`}", {"a": "back"}),
    ("{“a”:“smart”}", {"a": "smart"}), ("{‘a’:‘smart’}", {"a": "smart"}),
    ('{"a":hello}', {"a": "hello"}), ('{"a":hello world}', {"a": "hello world"}),
    ("[foo, bar]", ["foo", "bar"]), ("{a: hello world, b: 2}", {"a": "hello world", "b": 2}),
    ('{"a":hello "b":2}', {"a": "hello", "b": 2}),
    ("{a: hello\nb: 2}", {"a": "hello", "b": 2}),
    ('{"url":http://example.com/x?y=1}', {"url": "http://example.com/x?y=1"}),
    ("{123: 'numkey'}", {"123": "numkey"}),
    ("{true: 1, null: 2}", {"true": 1, "null": 2}),
    ('{"a"=1}', {"a": 1}), ('{"a"=>1}', {"a": 1}), ('{"a" 1}', {"a": 1}),
    ('{"a"}', {"a": None}), ('{"a":}', {"a": None}), ("{a, b:1}", {"a": None, "b": 1}),
    ('{"a":, "b":1}', {"a": None, "b": 1}),
    # comments
    ('{"a":1} // done', {"a": 1}), ('// head\n{"a":1}', {"a": 1}),
    ('{"a":/* mid */1}', {"a": 1}), ('/* multi\nline */ [1,2]', [1, 2]),
    ('{"a":1 # hash\n}', {"a": 1}), ('{"a":"// not comment"}', {"a": "// not comment"}),
    ('{"a":"/* nor this */"}', {"a": "/* nor this */"}),
    ('{"a":"#tag"}', {"a": "#tag"}), ('{"a":1} /* unclosed', {"a": 1}),
    # literals
    ('{"a":NaN}', {"a": None}), ('{"a":Infinity}', {"a": None}),
    ('{"a":-Infinity}', {"a": None}), ('{"a":+Infinity}', {"a": None}),
    ("[NaN, Infinity, -Infinity]", [None, None, None]),
    ('{"a":undefined}', {"a": None}), ('{"a":None}', {"a": None}),
    ('{"a":True,"b":False}', {"a": True, "b": False}),
    ('{"a":TRUE,"b":False,"c":NULL}', {"a": True, "b": False, "c": None}),
    ('{"a":nil}', {"a": None}),
    # numbers
    ('{"a":.5}', {"a": 0.5}), ('{"a":5.}', {"a": 5.0}),
    ('{"a":+5}', {"a": 5}), ('{"a":0123}', {"a": 123}),
    ('{"a":0xFF}', {"a": 255}), ('{"a":-0x10}', {"a": -16}),
    ('{"a":0b101}', {"a": 5}), ('{"a":0o17}', {"a": 15}),
    ('{"a":1_000_000}', {"a": 1000000}), ('{"a":1e999}', {"a": None}),
    ('{"a":-0}', {"a": 0}), ('{"a":1.50}', {"a": 1.5}),
    ('{"d":2024-01-01}', {"d": "2024-01-01"}),
    ('{"v":1.2.3}', {"v": "1.2.3"}), ('{"p":50%}', {"p": "50%"}),
    ('{"s":12px}', {"s": "12px"}),
    # duplicate keys: last wins
    ('{"a":1,"a":2}', {"a": 2}), ('{"a":1,"b":9,"a":3}', {"a": 3, "b": 9}),
    # strings: control chars, escapes, raw newlines
    ('{"a":"line1\nline2"}', {"a": "line1\nline2"}),
    ('{"a":"tab\there"}', {"a": "tab\there"}),
    ('{"a":"bell\x07"}', {"a": "bell\x07"}),
    ('{"a":"C:\\\\Users\\\\name"}', {"a": r"C:\Users\name"}),
    (r'{"a":"C:\Users\name"}', {"a": "C:\\Users\name"}),  # unknown \U kept; \n is newline
    (r'{"a":"\x41\x42"}', {"a": "AB"}),
    ('{"a":"lone \\ud800 surrogate"}', {"a": "lone \ufffd surrogate"}),
    ('{"a":"bad \\q escape"}', {"a": "bad \\q escape"}),
    ('{"a":"trailing space "}', {"a": "trailing space "}),
    ('{"a":"comma, brace} bracket] inside"}', {"a": "comma, brace} bracket] inside"}),
    ('{"a":"quote \\" inside"}', {"a": 'quote " inside'}),
    # truncated input
    ('{"a":1', {"a": 1}), ('{"a":[1,2', {"a": [1, 2]}),
    ('{"a":"unclosed', {"a": "unclosed"}), ("[1,2,3", [1, 2, 3]),
    ('{"a":', {"a": None}), ('{"a"', {"a": None}), ("{", {}), ("[", []),
    ('{"a":1,"b"', {"a": 1, "b": None}),
    ('{"a":"x"\n"b":"y"}', {"a": "x", "b": "y"}),
    ('{"a":"x\n"b":"y"}', {"a": "x", "b": "y"}),  # unclosed before next key
    # wrappers / prose / multiple values
    ('```json\n{"a":1}\n```', {"a": 1}), ('```\n[1,2]\n```', [1, 2]),
    ('callback({"a":1});', {"a": 1}), ('app.cb([1,2])', [1, 2]),
    ('Here is the data: {"a":1} hope that helps', {"a": 1}),
    ('{"a":1}\n{"b":2}', [{"a": 1}, {"b": 2}]),  # NDJSON
    ("1\n2\n3", [1, 2, 3]), ('\ufeff{"a":1}', {"a": 1}),
    ("", None), ("   \n\t ", None), ("// only a comment", None),
    # nesting and mixed dirt
    ("{a:[{b:1,},{c:'x',}],d:{e:[NaN,undefined,],},}",
     {"a": [{"b": 1}, {"c": "x"}], "d": {"e": [None, None]}}),
    ("{'users': [{'name': 'Ann', 'age': 30,}, {'name': 'Bob'}]}",
     {"users": [{"name": "Ann", "age": 30}, {"name": "Bob"}]}),
    ('{"a":[1,[2,[3,[4]]]]}', {"a": [1, [2, [3, [4]]]]}),
    ("[[[[1]]]]", [[[[1]]]]), ('{"a":{}}', {"a": {}}),
    ("[{},[],null]", [{}, [], None]),
    ('{"a":1]}', {"a": 1}), ("[1,2}]", [1, 2]),  # mismatched closers
    ("  \n\t { \"a\" : 1 } \n ", {"a": 1}),
]


def main():
    passed = failed = 0
    failures = []
    for raw, expected in CASES:
        try:
            got = clean(raw)
            out = dumps(got)
            reparsed = json.loads(out)  # output must be valid JSON
            again = dumps(clean(out))   # and idempotent
            ok = got == expected and reparsed == expected and again == out
        except Exception as exc:  # noqa: BLE001
            ok, got = False, f"EXC {exc!r}"
        if ok:
            passed += 1
        else:
            failed += 1
            failures.append((raw, expected, got))
    for raw, exp, got in failures:
        print(f"FAIL {raw!r}\n  want {exp!r}\n  got  {got!r}")
    print(f"cases: {passed}/{passed + failed} passed")

    # Deep nesting: iterative parser + serializer, no recursion limit.
    depth = 5000
    deep = "[" * depth + "1" + "]" * depth
    out = dumps(clean(deep))
    assert out == deep, "deep nesting round-trip"
    deep_obj = '{"a":' * 2000 + "1" + "}" * 2000
    assert dumps(clean(deep_obj)) == deep_obj
    print(f"deep nesting: {depth} levels OK")

    # Pretty / sort-keys serializers stay valid.
    val = clean("{b:1,a:[1,{d:4,c:3}]}")
    assert json.loads(dumps(val, indent=2)) == val
    assert dumps(val, sort_keys=True) == '{"a":[1,{"c":3,"d":4}],"b":1}'
    print("pretty/sort-keys OK")

    # Fuzz: random mutations of valid JSON must always yield valid,
    # idempotent JSON and never raise.
    rng = random.Random(20261218)
    base = json.dumps({"name": "Ann O'Brien", "tags": ["x,y", "a}b", "c//d"],
                       "n": [1, 2.5, None, True], "nested": {"k": "v:1"}})
    alphabet = string.printable
    fuzz_n = 3000
    for _ in range(fuzz_n):
        s = list(base)
        for _ in range(rng.randint(1, 6)):
            op = rng.random()
            if not s:
                break
            pos = rng.randrange(len(s))
            if op < 0.4:
                s[pos] = rng.choice(alphabet)
            elif op < 0.7:
                del s[pos]
            else:
                s.insert(pos, rng.choice(alphabet))
        out = dumps(clean("".join(s)))
        json.loads(out)
        assert dumps(clean(out)) == out, f"not idempotent: {out!r}"
    # Pure garbage too.
    for _ in range(1000):
        s = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 80)))
        out = dumps(clean(s))
        json.loads(out)
        assert dumps(clean(out)) == out
    print(f"fuzz: {fuzz_n + 1000} mutated/garbage inputs -> valid idempotent JSON")

    # CLI end-to-end via stdin, file arg, --pretty.
    proc = subprocess.run([sys.executable, "main.py", "--pretty"],
                          input=b"{a:1, b:'x',}", capture_output=True)
    assert proc.returncode == 0 and json.loads(proc.stdout) == {"a": 1, "b": "x"}
    proc = subprocess.run([sys.executable, "main.py", "/nonexistent.json"],
                          capture_output=True)
    assert proc.returncode == 2
    print("CLI OK")

    # Speed: ~5 MB of dirty JSON.
    row = "{id:%d,name:'user %d',tags:['a','b',],score:NaN,ok:True,},"
    big = "[" + "".join(row % (i, i) for i in range(60000)) + "]"
    t0 = time.perf_counter()
    val = clean(big)
    out = dumps(val)
    dt = time.perf_counter() - t0
    assert len(val) == 60000 and json.loads(out)[59999]["id"] == 59999
    print(f"speed: {len(big) / 1e6:.2f} MB dirty JSON cleaned+written "
          f"in {dt:.2f}s ({len(big) / 1e6 / dt:.2f} MB/s)")

    if failed:
        print("RESULT: FAIL")
        return 1
    print("RESULT: ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
