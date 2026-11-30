#!/usr/bin/env python3
"""Ask Claude to invent one new Reefy species, validate it, append it to creatures.json.

Usage:
  python3 generate_creature.py                 add one species
  python3 generate_creature.py --count 3       add three
  python3 generate_creature.py --dry-run FILE  validate the JSON object in FILE instead of calling the API
  python3 generate_creature.py --out PATH      write somewhere other than ./creatures.json
  python3 generate_creature.py --hybrid FILE   FILE holds {"a": spec, "b": spec}; add one offspring of the two
  python3 generate_creature.py --json          stdout carries only the final accepted spec as one JSON line

Needs ANTHROPIC_API_KEY in the environment (not for --dry-run). Standard library only.
"""
import argparse
import datetime
import json
import os
import re
import ssl
import sys
import urllib.error
import urllib.request

MODEL = "claude-fable-5-2"
API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2026-10-21"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_ATTEMPTS = 3
DEFAULT_OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "creatures.json")

BUILTINS = [
    ("moon", "Moon Lantern", "bell"),
    ("veil", "Veilmother", "bell"),
    ("halo", "Halo Comb", "comb"),
    ("rosary", "Glass Rosary", "siphon"),
    ("kite", "Night Kite", "ray"),
    ("patient", "The Patient One", "leviathan"),
    ("choir", "Ember Choir", "bell"),
    ("wheel", "Thornwheel", "wheel"),
]

COMMON_KEYS = ("id", "name", "latin", "note", "kind", "colors", "cross")

# field: ("num", lo, hi) | ("int", lo, hi) | ("enum", (values...))
KIND_FIELDS = {
    "bell": {
        "size": ("num", 0.025, 0.11),
        "aspect": ("num", 0.6, 1.1),
        "lobes": ("int", 4, 10),
        "tentacles": ("int", 4, 28),
        "tLen": ("num", 1.2, 5),
        "arms": ("int", 0, 4),
        "pattern": ("enum", ("rings", "veins", "spots")),
        "pulse": ("num", 0.1, 0.32),
    },
    "comb": {
        "size": ("num", 0.06, 0.1),
        "aspect": ("num", 0.4, 0.6),
        "rows": ("int", 5, 8),
        "tLen": ("num", 1.5, 3),
    },
    "siphon": {
        "size": ("num", 0.008, 0.014),
        "nodes": ("int", 24, 50),
        "spacing": ("num", 1.4, 2),
    },
    "ray": {
        "size": ("num", 0.2, 0.3),
        "span": ("num", 0.5, 0.75),
        "spots": ("int", 14, 30),
    },
    "wheel": {
        "size": ("num", 0.06, 0.1),
        "arms": ("int", 7, 13),
    },
    "leviathan": {
        "sizeW": ("num", 0.7, 0.95),
        "lights": ("int", 40, 70),
    },
}
OPTIONAL_FIELDS = {"bell": {"group": ("int", 3, 9)}}
GROUP_MAX_SIZE = 0.035

ID_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
LATIN_RE = re.compile(r"^[A-Z][a-z]+ [a-z]+$")

SCHEMA_TEXT = """Every species has these fields:
- id: lowercase kebab-case, unique
- name: 2-30 characters
- latin: an invented binomial ("Genus species", only letters), 5-40 characters
- note: one or two sentences of field-note prose, at most 170 characters
- kind: one of bell, comb, siphon, ray, wheel, leviathan
- colors: exactly two [r,g,b] arrays of integers 0-255; each colour needs at least one channel >= 150 so it glows on black
- cross: seconds to cross the screen, a number 35-80

Plus exactly the fields for its kind (no others):
- bell: size 0.025-0.11, aspect 0.6-1.1, lobes integer 4-10, tentacles integer 4-28, tLen 1.2-5, arms integer 0-4, pattern one of rings|veins|spots, pulse 0.1-0.32, and optionally group integer 3-9 (a swarm; if group is present size must be <= 0.035)
- comb: size 0.06-0.1, aspect 0.4-0.6, rows integer 5-8, tLen 1.5-3
- siphon: size 0.008-0.014, nodes integer 24-50, spacing 1.4-2
- ray: size 0.2-0.3, span 0.5-0.75, spots integer 14-30
- wheel: size 0.06-0.1, arms integer 7-13
- leviathan: sizeW 0.7-0.95, lights integer 40-70 (no size field)"""


class Fail(Exception):
    def __init__(self, message, code=1):
        super().__init__(message)
        self.code = code



def _tls_context():
    """Verified TLS. python.org builds on macOS ship with an empty CA store,
    so fall back to the system bundle rather than failing or skipping checks."""
    ctx = ssl.create_default_context()
    if not ctx.cert_store_stats().get("x509_ca") and os.path.exists("/etc/ssl/cert.pem"):
        ctx.load_verify_locations("/etc/ssl/cert.pem")
    return ctx


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _check_field(key, rule, value, errors):
    if rule[0] == "enum":
        if value not in rule[1]:
            errors.append("%s must be one of %s, got %r" % (key, "|".join(rule[1]), value))
        return
    _, lo, hi = rule
    if rule[0] == "int" and not _is_int(value):
        errors.append("%s must be an integer %s-%s, got %r" % (key, lo, hi, value))
    elif rule[0] == "num" and not _is_num(value):
        errors.append("%s must be a number %s-%s, got %r" % (key, lo, hi, value))
    elif not (lo <= value <= hi):
        errors.append("%s must be within %s-%s, got %r" % (key, lo, hi, value))


def validate(spec, taken_ids, taken_names):
    """Return a list of problems; empty means the spec is drawable."""
    if not isinstance(spec, dict):
        return ["spec must be a JSON object"]
    errors = []
    kind = spec.get("kind")
    if kind not in KIND_FIELDS:
        errors.append("kind must be one of %s, got %r" % (", ".join(KIND_FIELDS), kind))
        required, optional = {}, {}
    else:
        required, optional = KIND_FIELDS[kind], OPTIONAL_FIELDS.get(kind, {})

    allowed = set(COMMON_KEYS) | set(required) | set(optional)
    if kind in KIND_FIELDS:
        for key in sorted(set(spec) - allowed):
            errors.append("unknown key %r for kind %s" % (key, kind))
    for key in list(COMMON_KEYS) + list(required):
        if key not in spec:
            errors.append("missing key %r" % key)

    sid = spec.get("id")
    if "id" in spec:
        if not isinstance(sid, str) or not ID_RE.match(sid) or len(sid) > 40:
            errors.append("id must be lowercase kebab-case (max 40 chars), got %r" % (sid,))
        elif sid in taken_ids:
            errors.append("id %r is already taken" % sid)

    name = spec.get("name")
    if "name" in spec:
        if not isinstance(name, str) or not (2 <= len(name) <= 30) or name != name.strip():
            errors.append("name must be a string of 2-30 chars, got %r" % (name,))
        elif name.lower() in taken_names:
            errors.append("name %r is already taken" % name)

    latin = spec.get("latin")
    if "latin" in spec:
        if not isinstance(latin, str) or not (5 <= len(latin) <= 40) or not LATIN_RE.match(latin):
            errors.append('latin must be a binomial like "Genus species", 5-40 chars, got %r' % (latin,))

    note = spec.get("note")
    if "note" in spec:
        if not isinstance(note, str) or not note.strip() or note != note.strip():
            errors.append("note must be a non-empty string")
        elif len(note) > 170:
            errors.append("note must be at most 170 chars, got %d" % len(note))
        elif "\n" in note:
            errors.append("note must be a single line")

    if "colors" in spec:
        colors = spec["colors"]
        if not isinstance(colors, list) or len(colors) != 2:
            errors.append("colors must be exactly two [r,g,b] arrays")
        else:
            for i, c in enumerate(colors):
                if (not isinstance(c, list) or len(c) != 3
                        or not all(_is_int(ch) and 0 <= ch <= 255 for ch in c)):
                    errors.append("colors[%d] must be three integers 0-255, got %r" % (i, c))
                elif max(c) < 150:
                    errors.append("colors[%d] needs at least one channel >= 150, got %r" % (i, c))

    if "cross" in spec:
        _check_field("cross", ("num", 35, 80), spec["cross"], errors)

    for key, rule in required.items():
        if key in spec:
            _check_field(key, rule, spec[key], errors)
    for key, rule in optional.items():
        if key in spec:
            _check_field(key, rule, spec[key], errors)

    if kind == "bell" and "group" in spec and _is_num(spec.get("size")) and spec["size"] > GROUP_MAX_SIZE:
        errors.append("size must be <= %s when group is present, got %r" % (GROUP_MAX_SIZE, spec["size"]))
    return errors


def load_creatures(path):
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        raise Fail("cannot read %s: %s" % (path, e))
    if not isinstance(data, list) or not all(isinstance(c, dict) for c in data):
        raise Fail("%s is not a JSON array of objects; refusing to touch it" % path)
    return data


def save_creatures(path, creatures):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(creatures, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


def taken(creatures):
    ids = {b[0] for b in BUILTINS} | {c.get("id") for c in creatures}
    names = {b[1].lower() for b in BUILTINS} | {str(c.get("name", "")).lower() for c in creatures}
    return ids, names


def load_parents(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        raise Fail("cannot read %s: %s" % (path, e), 2)
    if not isinstance(data, dict):
        raise Fail('%s must be a JSON object {"a": spec, "b": spec}' % path, 2)
    parents = []
    for key in ("a", "b"):
        spec = data.get(key)
        if not isinstance(spec, dict) or spec.get("kind") not in KIND_FIELDS:
            raise Fail("%s: parent %r must be a species object with a known kind" % (path, key), 2)
        allowed = set(COMMON_KEYS) | set(KIND_FIELDS[spec["kind"]]) | set(OPTIONAL_FIELDS.get(spec["kind"], {}))
        parents.append({k: v for k, v in spec.items() if k in allowed})
    return parents


def hybrid_errors(spec, parents):
    kinds = [p["kind"] for p in parents]
    if isinstance(spec, dict) and spec.get("kind") in KIND_FIELDS and spec["kind"] not in kinds:
        return ["kind must be the kind of one parent (%s), got %r" % (" or ".join(kinds), spec["kind"])]
    return []


def build_prompt(creatures, feedback, parents=None):
    existing = ["- %s (%s), id %s" % (n, k, i) for i, n, k in BUILTINS]
    existing += ["- %s (%s), id %s" % (c.get("name"), c.get("kind"), c.get("id")) for c in creatures]
    prompt = (
        "Reefy is a wallpaper of the deep sea: a black screen where bioluminescent animals drift past, "
        "each with a short field note written by someone who has watched it for a long time and still "
        "does not understand it. Once a day a new imaginary species joins. A fixed renderer draws whatever "
        "spec it is given, so the spec has to fit this schema exactly; anything outside it is rejected by code.\n\n"
        + SCHEMA_TEXT
        + "\n\nSpecies that already exist (do not reuse their ids or names, and do not echo their ideas):\n"
        + "\n".join(existing)
    )
    if parents:
        prompt += (
            "\n\nTwo of these animals have crossed. The parents are:\n"
            + "\n".join(json.dumps(p, ensure_ascii=False) for p in parents)
            + "\n\nInvent the one offspring species. Anyone who knows both parents should recognise them in it: "
            "its kind must be the kind of one parent (%s), its two colours should mix the parents' colours, and "
            "its shape numbers should sit between or combine the parents' wherever the kinds share a field, "
            "leaning toward the other parent's character where they do not. Give it a new name, a new Latin "
            "binomial, a new id, and a short, strange, specific field note in plain declarative prose that hints "
            "at both parents without naming them. For tone: \"Turns once a minute, exactly. Nobody has worked "
            "out what it is winding.\"\n\n" % " or ".join(p["kind"] for p in parents)
        )
    else:
        prompt += (
            "\n\nInvent one new species. Give it an evocative name and a short, strange, specific field note "
            "in plain declarative prose. For tone: \"Turns once a minute, exactly. Nobody has worked out what "
            "it is winding.\" Favour a kind and a colouring that the list above is short on, and let the numbers "
            "follow from the animal you have in mind rather than sitting mid-range.\n\n"
        )
    prompt += "Reply with the JSON object only: no code fence, no commentary."
    if feedback:
        prompt += (
            "\n\nA previous attempt was rejected by the validator. Its output was:\n"
            + feedback[0]
            + "\nThe problems were:\n"
            + "\n".join("- " + e for e in feedback[1])
            + "\nSend a corrected spec."
        )
    return prompt


def call_claude(api_key, prompt):
    """One Messages API request. Returns (text, model_that_answered)."""
    body = {
        "model": MODEL,
        "max_tokens": 16000,
        "output_config": {"effort": "low"},
        # Fable can decline a request (stop_reason "refusal"); let the API reroute it.
        "fallbacks": "default",
        "messages": [{"role": "user", "content": prompt}],
    }
    req = urllib.request.Request(
        API_URL,
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={
            "content-type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": API_VERSION,
            "anthropic-beta": FALLBACK_BETA,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=300, context=_tls_context()) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")
        try:
            detail = json.loads(detail)["error"]["message"]
        except (ValueError, KeyError, TypeError):
            detail = detail[:300]
        raise Fail("Claude API returned HTTP %d: %s" % (e.code, detail), 3)
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise Fail("Claude API request failed: %s" % e, 3)

    stop = data.get("stop_reason")
    if stop == "refusal":
        raise Fail("Claude declined the request (stop_reason refusal)", 3)
    if stop == "max_tokens":
        raise Fail("Claude's reply was cut off at max_tokens", 3)
    text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    return text, data.get("model") or MODEL


def first_json_object(text):
    decoder = json.JSONDecoder()
    start = text.find("{")
    while start != -1:
        try:
            obj, _ = decoder.raw_decode(text, start)
            if isinstance(obj, dict):
                return obj
        except ValueError:
            pass
        start = text.find("{", start + 1)
    return None


def finish(spec, by):
    spec = dict(spec)
    spec["born"] = datetime.date.today().isoformat()
    spec["by"] = by
    return spec


DRIFT_KINDS = ("joke", "tip")


def drift_request(path):
    """Return the line count if FILE is a drift-note request ({"task": "drift"}), else None."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            obj = json.load(f)
    except (OSError, ValueError):
        return None
    if isinstance(obj, dict) and obj.get("task") == "drift":
        n = obj.get("count", 12)
        return n if _is_int(n) and 6 <= n <= 24 else 12
    return None


def species_request(path):
    """True if FILE asks for an ordinary new species ({"task": "species"})."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            obj = json.load(f)
    except (OSError, ValueError):
        return False
    return isinstance(obj, dict) and obj.get("task") == "species"


def validate_drift(obj, want):
    lines = obj.get("lines") if isinstance(obj, dict) else None
    if not isinstance(lines, list):
        return ["reply must be an object with a 'lines' array"], []
    errors, good, seen = [], [], set()
    for i, ln in enumerate(lines):
        if not isinstance(ln, dict) or set(ln) != {"kind", "text"}:
            errors.append("lines[%d] must have exactly the keys kind and text" % i)
            continue
        kind, text = ln["kind"], ln["text"]
        if kind not in DRIFT_KINDS:
            errors.append("lines[%d].kind must be joke or tip, got %r" % (i, kind))
        if not isinstance(text, str) or not 12 <= len(text.strip()) <= 120 or "\n" in text:
            errors.append("lines[%d].text must be one line of 12-120 characters" % i)
            continue
        if any(ord(ch) > 0x2FFF for ch in text):
            errors.append("lines[%d].text must not contain emoji or symbols" % i)
        key = text.strip().lower()
        if key in seen:
            errors.append("lines[%d] repeats an earlier line" % i)
        seen.add(key)
        good.append({"kind": kind, "text": text.strip()})
    if len(lines) != want:
        errors.append("need exactly %d lines, got %d" % (want, len(lines)))
    for k in DRIFT_KINDS:
        if sum(1 for g in good if g["kind"] == k) < want // 3:
            errors.append("need at least %d lines of kind %s" % (want // 3, k))
    return errors, good


def drift_prompt(want, feedback):
    prompt = (
        "You write the short lines that fade in on Reefy, a deep-sea wallpaper that sits behind "
        "someone's desktop while they work at a computer all day.\n\n"
        "Write %d new lines: roughly half jokes and half tips.\n"
        "- A joke is one dry, gentle line where sea life meets desk work or software. "
        "Examples of the tone: \"It works on my reef.\" / \"The clam was asked for a status update. "
        "It declined to open up.\" / \"A barnacle has one career plan: find a good spot and commit.\"\n"
        "- A tip is one small, kind, practical nudge for a person at a desk (rest the eyes, drink water, "
        "posture, taking a break, getting unstuck), ideally with a touch of the sea. Examples: "
        "\"Save your work. The sea keeps nothing.\" / \"If you have read the same line three times, stand up.\"\n"
        "Rules: each line 12-120 characters, a single line, no emoji, no hashtags, nothing mean, "
        "no medical claims, do not reuse the examples.\n\n"
        'Reply with JSON only, no code fence: {"lines": [{"kind": "joke" or "tip", "text": "..."}, ...]}'
    ) % want
    if feedback:
        prompt += (
            "\n\nA previous attempt was rejected by the validator. Its output was:\n" + feedback[0]
            + "\nThe problems were:\n" + "\n".join("- " + e for e in feedback[1]) + "\nSend a corrected reply."
        )
    return prompt


def generate_drift(api_key, want):
    feedback = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        text, model = call_claude(api_key, drift_prompt(want, feedback))
        obj = first_json_object(text)
        errors, good = (["reply contained no JSON object"], []) if obj is None else validate_drift(obj, want)
        if not errors:
            return {"born": datetime.date.today().isoformat(), "by": model, "lines": good}
        print("attempt %d/%d rejected: %s" % (attempt, MAX_ATTEMPTS, "; ".join(errors)), file=sys.stderr)
        feedback = (text.strip()[:2500], errors)
    raise Fail("gave up after %d sets of drift notes failed validation" % MAX_ATTEMPTS, 4)


def run_drift(args, want, human):
    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        raise Fail("ANTHROPIC_API_KEY is not set; export it and run again", 2)
    result = generate_drift(api_key, want)
    path = os.path.join(os.path.dirname(os.path.abspath(args.out)), "drift.json")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    for ln in result["lines"]:
        print("[%s] %s" % (ln["kind"], ln["text"]), file=human)
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    return 0


def generate_one(api_key, creatures, parents=None):
    ids, names = taken(creatures)
    feedback = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        text, model = call_claude(api_key, build_prompt(creatures, feedback, parents))
        spec = first_json_object(text)
        errors = ["reply contained no JSON object"] if spec is None else validate(spec, ids, names)
        if parents and spec is not None:
            errors += hybrid_errors(spec, parents)
        if not errors:
            return finish(spec, model)
        print("attempt %d/%d rejected: %s" % (attempt, MAX_ATTEMPTS, "; ".join(errors)), file=sys.stderr)
        feedback = (text.strip()[:1500], errors)
    raise Fail("gave up after %d specs failed validation" % MAX_ATTEMPTS, 4)


def main():
    ap = argparse.ArgumentParser(description="Add a Claude-invented species to creatures.json")
    ap.add_argument("--count", type=int, default=1, help="how many species to add (default 1)")
    ap.add_argument("--dry-run", metavar="FILE", help="skip the API; validate and add the JSON object in FILE")
    ap.add_argument("--out", metavar="PATH", default=DEFAULT_OUT, help="creatures.json path")
    ap.add_argument("--hybrid", metavar="FILE", help='JSON {"a": spec, "b": spec}; invent their offspring')
    ap.add_argument("--drift", action="store_true",
                    help="write today's jokes and tips to drift.json instead of adding a species")
    ap.add_argument("--json", action="store_true",
                    help="print only the final accepted spec as one JSON line on stdout")
    args = ap.parse_args()
    human = sys.stderr if args.json else sys.stdout

    try:
        if args.count < 1:
            raise Fail("--count must be at least 1", 2)
        want = 12 if args.drift else (drift_request(args.hybrid) if args.hybrid else None)
        if want:
            return run_drift(args, want, human)
        parents = load_parents(args.hybrid) if args.hybrid and not species_request(args.hybrid) else None
        creatures = load_creatures(args.out)

        if args.dry_run:
            try:
                with open(args.dry_run, "r", encoding="utf-8") as f:
                    spec = json.load(f)
            except (OSError, ValueError) as e:
                raise Fail("cannot read %s: %s" % (args.dry_run, e), 2)
            errors = validate(spec, *taken(creatures))
            if parents:
                errors += hybrid_errors(spec, parents)
            if errors:
                raise Fail("invalid spec in %s:\n  - %s" % (args.dry_run, "\n  - ".join(errors)), 4)
            added = [finish(spec, "dry-run")]
            creatures.append(added[0])
            save_creatures(args.out, creatures)
        else:
            api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
            if not api_key:
                raise Fail("ANTHROPIC_API_KEY is not set; export it and run again", 2)
            added = []
            for _ in range(args.count):
                creature = generate_one(api_key, creatures, parents)
                creatures.append(creature)
                save_creatures(args.out, creatures)  # save each one so a later failure loses nothing
                added.append(creature)
                print("%s (%s, %s)\n  %s" % (creature["name"], creature["latin"], creature["kind"], creature["note"]),
                      file=human)
            if args.json:
                print(json.dumps(added[-1], ensure_ascii=False))
            return 0

        for creature in added:
            print("%s (%s, %s)\n  %s" % (creature["name"], creature["latin"], creature["kind"], creature["note"]),
                  file=human)
        if args.json:
            print(json.dumps(added[-1], ensure_ascii=False))
        return 0
    except Fail as e:
        print("error: %s" % e, file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.exit(main())
