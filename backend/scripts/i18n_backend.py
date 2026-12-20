"""Catalogus van de backend nakijken (app/vertalingen/<taal>.json): welke teksten uit de code er nog niet in staan, en
of de vertalingen dezelfde {plaatshouders} hebben als de bron.

    python3 scripts/i18n_backend.py            # rapport voor en
    python3 scripts/i18n_backend.py --taal en --nieuw nieuw.json
                                               # ontbrekende teksten als JSON ("bron": ""), om in te vullen

Wat telt als tekst: str-constanten en f-strings met een spatie of een woord met een hoofdletter, behalve docstrings,
logregels, SQL en sleutels van een dict. Teksten die er niet in horen (commando's, scripts, regexen) mogen ontbreken;
een vertaling gelijk aan de bron is ook niet nodig: wat ontbreekt, blijft Nederlands.
Een f-string wordt een sjabloon met {0}, {1}, ...; een tekst voor .format() houdt zijn eigen {naam}. In een
vertaling: {1|s} is 's' als {1} niet leeg is (meervoud: "dag{1}" met "en" wordt "day{1|s}")."""

import argparse
import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "app"
SKIP_FILES = {"demo.py", "i18n.py"}
LOGFUNCS = {"debug", "info", "warning", "warn", "error", "exception", "critical"}
WORD = re.compile(r"[A-Za-zÀ-ÿ]{2,}")
PLAATS = re.compile(r"(?<!\{)\{(\w+)(?:\|[^{}]*)?\}(?!\})")


def sjabloon(node) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        delen, i = [], 0
        for v in node.values:
            if isinstance(v, ast.Constant):
                delen.append(v.value.replace("{", "{{").replace("}", "}}"))
            else:
                delen.append("{%d}" % i)
                i += 1
        return "".join(delen)
    return None


def zichtbaar(s: str) -> bool:
    t = s.strip()
    if len(t) < 2 or not WORD.search(t) or "@@" in t or "$(" in t:
        return False
    if re.match(r"^[a-z0-9_.\-/:{}]+$", t) or re.match(r"^[A-Z_0-9]+$", t):
        return False
    if re.match(r"^(SELECT|INSERT|UPDATE|DELETE|WITH|CREATE|ALTER)\b", t):
        return False
    return " " in t or bool(re.match(r"^[A-ZÀ-ÿ][a-zà-ÿ\-]+[.!?:]?$", t))


def teksten() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for p in sorted(ROOT.rglob("*.py")):
        if p.name in SKIP_FILES:
            continue
        tree = ast.parse(p.read_text(encoding="utf-8"))
        skip = set()
        for n in ast.walk(tree):
            if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body \
                    and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant):
                skip.add(id(n.body[0].value))
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in LOGFUNCS \
                    and isinstance(n.func.value, ast.Name) and n.func.value.id in ("log", "logger", "logging"):
                skip.update(id(a) for a in ast.walk(n))
            if isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", None)) in ("text", "execute"):
                for a in n.args:
                    skip.update(id(b) for b in ast.walk(a))
            if isinstance(n, ast.JoinedStr):
                skip.update(id(v) for v in n.values)
            if isinstance(n, ast.Dict):
                skip.update(id(k) for k in n.keys if k is not None)
            if isinstance(n, ast.Subscript):
                skip.add(id(n.slice))
        for n in ast.walk(tree):
            if id(n) in skip:
                continue
            s = sjabloon(n)
            if s is not None and zichtbaar(s):
                out.setdefault(s, []).append(f"{p.relative_to(ROOT)}:{n.lineno}")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--taal", default="en")
    ap.add_argument("--nieuw", help="schrijf de ontbrekende teksten naar dit JSON-bestand")
    a = ap.parse_args()
    cat = json.loads((ROOT / "vertalingen" / f"{a.taal}.json").read_text(encoding="utf-8"))
    fout = 0
    for bron, vert in cat.items():
        if bron.startswith("_"):
            continue
        if sorted(set(PLAATS.findall(bron))) != sorted(set(PLAATS.findall(vert))):
            print(f"andere plaatshouders: {bron!r} → {vert!r}")
            fout += 1
    code = teksten()
    weg = {k: v for k, v in code.items() if k not in cat}
    print(f"{len(code)} teksten in de code, {len(code) - len(weg)} in {a.taal}.json, {len(weg)} niet "
          f"(commando's, scripts en namen horen er niet in).")
    if a.nieuw:
        Path(a.nieuw).write_text(json.dumps(dict.fromkeys(weg, ""), ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"→ {a.nieuw}")
    return 1 if fout else 0


if __name__ == "__main__":
    sys.exit(main())
