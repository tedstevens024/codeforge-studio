"""Writes json_cases.json: what CPython's json.loads(bytes) does with each input (value, or the
JSONDecodeError message and position, or another exception), for codeforge-web's tests.

Run: python rust/codeforge-web/tests/gen_json_cases.py
"""
import base64
import json
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent

texts = [
    "", " ", "  \t\n", "{", "}", "[", "]", "[1,", "[1,]", "[,1]", "[1 2]", "{}", "[]", " {} ", "{} x", "[] []",
    "null", "nul", "true", "tru", "false", "fals", "NaN", "Na", "Infinity", "-Infinity", "-Infinit", "-", "--1",
    "0", "-0", "00", "01", "1.", "1.5", ".5", "1e5", "1E+5", "1e", "1e+", "1.5e-3x", "123456789012345678901234567890",
    "-0.0", "1e400", "-1e400", "3.141592653589793", "0.1", "1e-7", "1e16", "1e15", "2.5e-5",
    '"', '"a', '"a"', '"\\', '"\\"', '"\\n\\t\\r\\b\\f\\/\\\\\\""', '"\\x"', '"\\u"', '"\\u12"', '"\\u12"x',
    '"\\u123"', '"\\u1234"', '"\\uzzzz"', '"\\ud800"', '"\\ud800\\udc00"', '"\\ud800\\u0041"', '"\\ud800\\uzzzz"',
    '"\\udc00"', '"\\ud83d\\ude00"', '"a\nb"', '"a\tb"', '"\x1f"', '"\x7f"', '"é"', '"日本"',
    '{"a"}', '{"a":}', '{"a":1', '{"a":1,}', '{"a" 1}', '{"a":1 "b":2}', '{1:2}', "{'a':1}", '{"a":1,"a":2}',
    '{"b":1,"a":2,"b":3}', '{"a":[1,{"b":null}]}', '[1,[2,[3]]]', '[[[', '{"a":{"b":', ' [ 1 , 2 ] ',
    '{"workspace_id":"zz",}', '{"a":1} x', '\ufeff{}', '{"a": tru}', '[1,2', '[1,2,', '["a",', '{"a":"b",',
]
cases = []
for t in texts:
    cases.append(t.encode("utf-8", "surrogatepass"))
cases += [
    b"\xef\xbb\xbf{\"a\":1}", b"\xff", b"\"\xff\"", b"\"\xed\xa0\x80\"", b"\xc3", b"\xe2\x82",
    "{\"a\":1}".encode("utf-16"), "{\"a\":1}".encode("utf-16-le"), "{\"a\":1}".encode("utf-16-be"),
    "{\"a\":1}".encode("utf-32"), "[]".encode("utf-16-le"), "1".encode("utf-16-le"), b"\x00\x00\x00\x31",
    b"\x31\x00\x00\x00", b"\x00", b"\x01",
]
rng = random.Random(7)
alphabet = list('{}[]":,0123456789-+.eEtrufalsnNIy \\u\n\tabé')
for _ in range(400):
    cases.append("".join(rng.choice(alphabet) for _ in range(rng.randint(1, 12))).encode("utf-8"))


def enc(v):
    return json.dumps(v, ensure_ascii=True, allow_nan=True)


out = []
for b in cases:
    try:
        v = json.loads(b)
        out.append({"in": base64.b64encode(b).decode(), "ok": enc(v)})
    except json.JSONDecodeError as e:
        out.append({"in": base64.b64encode(b).decode(), "err": e.msg, "pos": e.pos})
    except Exception as e:  # noqa: BLE001
        out.append({"in": base64.b64encode(b).decode(), "other": type(e).__name__})

floats = [0.0, -0.0, 0.1, 1.0, 1e16, 1e15, 123456.789, 1e-4, 9.99e-5, 1e-7, 2.5e-5, 1.7976931348623157e308, 5e-324, -3.5, 1e22, 0.3]
(HERE / "json_cases.json").write_text(json.dumps({"loads": out, "floats": [[f, repr(f)] for f in floats]}, indent=1), encoding="utf-8")
print(len(out), "cases")
