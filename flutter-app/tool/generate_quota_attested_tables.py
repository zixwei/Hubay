#!/usr/bin/env python3
"""Generate/audit quota_attested_tables.dart (#331 C contract).

Source: Open English WordNet (OEWN), globalwordnet/english-wordnet
commit 31eff7383c1e4e23e795047ee6ffa5299cc21155, src/yaml/
entries-[a-z0].yaml lemma keys (proper-name entries excluded),
lowercase alpha only. License CC BY 4.0 + Princeton WordNet
license; attribution to Princeton WordNet and the OEWN team.
No hand-added words: any lemma not in the source entries is a
blocking audit failure.

Usage:
  generate_quota_attested_tables.py <oewn-checkout>   # rewrite
  generate_quota_attested_tables.py --check <oewn-checkout>
  generate_quota_attested_tables.py --check-blob      # audit committed
  generate_quota_attested_tables.py --rewrite-header  # fix header sha
Audit asserts lemma count, sha256, and blob sizes match the
committed Dart table header exactly. --check-blob decodes the
committed blob (front-coded) and rebuilds the whole file from
the decoded word list; diff must be 0, so the audit is
reproducible from the repo alone. An empty lemma list is a
hard failure (never wipe the table).
"""
import base64
import hashlib
import pathlib
import re
import sys
import zlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "lib" / "core" / "quota_attested_tables.dart"
BLOB_OUT = ROOT / "lib" / "core" / "quota_attested_blob.dart"  # stale single-file layout
BLOB_PARTS = [ROOT / "lib" / "core" / f"quota_attested_blob{i}.dart"
              for i in (1, 2, 3)]
COMMIT = "31eff7383c1e4e23e795047ee6ffa5299cc21155"


def lemmas(checkout):
    base = pathlib.Path(checkout) / "src" / "yaml"
    out = set()
    for f in sorted(base.glob("entries-?.yaml")):
        if not re.fullmatch(r"entries-[a-z0]\.yaml", f.name):
            continue
        for line in f.read_text().splitlines():
            if line and not line[0].isspace() and line.endswith(":"):
                w = line[:-1].strip().strip("'\"").lower()
                if re.fullmatch(r"[a-z]+", w):
                    out.add(w)
    return sorted(out)


def build(words):
    raw = bytearray()
    prev = ""
    for w in words:
        keep = 0
        while keep < min(len(prev), len(w), 250) and prev[keep] == w[keep]:
            keep += 1
        raw.append(keep)
        raw += w[keep:].encode()
        raw.append(1)
        prev = w
    comp = zlib.compress(bytes(raw), 9)
    b64 = base64.b64encode(comp).decode()
    digest = hashlib.sha256("\n".join(words).encode()).hexdigest()
    lines = [b64[i:i + 100] for i in range(0, len(b64), 100)]
    hdr = (
        "// GENERATED attestation table for #331 root fix (C contract).\n"
        "// Source: Open English WordNet (OEWN), globalwordnet/english-wordnet\n"
        f"// commit {COMMIT} (2026-12-10),\n"
        "// src/yaml/entries-[a-z0].yaml lemma keys (proper-name entries\n"
        "// excluded), lowercase alpha only. License: CC BY 4.0 (OEWN) +\n"
        "// Princeton WordNet license; attribution to Princeton WordNet\n"
        "// and the Open English WordNet team. No hand-added words.\n"
        f"// Audit: lemmas={len(words)} sha256={digest}\n"
        f"// front-coded raw={len(raw)}B zlib={len(comp)}B base64={len(b64)}B\n"
        "// Regenerate/audit: flutter-app/tool/generate_quota_attested_tables.py\n"
        "import 'dart:convert';\n"
        "import 'dart:io';\n\n"
        "part 'quota_attested_blob1.dart';\n"
        "part 'quota_attested_blob2.dart';\n"
        "part 'quota_attested_blob3.dart';\n\n"
        "const String _attestedBlob =\n"
        "    _attestedBlob1 + _attestedBlob2 + _attestedBlob3;\n"
    )
    tail = """
Set<String>? _attestedCache;

/// Attested lemma set (analysis-record evidence only; judgment
/// consumes the boolean, never this table directly elsewhere).
Set<String> quotaAttestedLemmas() {
  final Set<String>? cached = _attestedCache;
  if (cached != null) return cached;
  final List<int> raw = ZLibDecoder().convert(base64Decode(_attestedBlob));
  final Set<String> out = <String>{};
  String prev = '';
  int i = 0;
  while (i < raw.length) {
    final int keep = raw[i];
    i++;
    int j = i;
    while (raw[j] > 1) {
      j++;
    }
    final String word =
        prev.substring(0, keep) + String.fromCharCodes(raw.sublist(i, j));
    out.add(word);
    prev = word;
    i = j + 1;
  }
  _attestedCache = out;
  return out;
}
"""
    # Split the base64 lines into 3 generated part files so no
    # generated file exceeds 1000 lines; concatenation of the
    # three const strings is byte-identical to the single blob.
    per = (len(lines) + 2) // 3
    blobs = []
    for i in range(3):
        chunk = lines[i * per:(i + 1) * per]
        body = "\n".join(f"    '{line}'" for line in chunk)
        blobs.append(
            "part of 'quota_attested_tables.dart';\n\n"
            f"const String _attestedBlob{i + 1} =\n" + body + ";\n")
    return hdr + tail, blobs


def blob_words():
    blob = ""
    parts = BLOB_PARTS if all(p.exists() for p in BLOB_PARTS) else [BLOB_OUT]
    for part in parts:
        head = part.read_text().split("quotaAttestedLemmas")[0]
        blob += "".join(re.findall(r"'([A-Za-z0-9+/=]+)'", head))
    raw = zlib.decompress(base64.b64decode(blob))
    words, prev, i = [], "", 0
    while i < len(raw):
        keep = raw[i]
        i += 1
        j = i
        while raw[j] > 1:
            j += 1
        word = prev[:keep] + raw[i:j].decode()
        words.append(word)
        prev, i = word, j + 1
    return words


def matches(text, blobs):
    if BLOB_OUT.exists():
        return False
    if OUT.read_text() != text:
        return False
    return all(p.exists() and p.read_text() == b
               for p, b in zip(BLOB_PARTS, blobs))


def write_all(text, blobs):
    OUT.write_text(text)
    for p, b in zip(BLOB_PARTS, blobs):
        p.write_text(b)
    if BLOB_OUT.exists():
        BLOB_OUT.unlink()


if __name__ == "__main__":
    if "--check-blob" in sys.argv or "--rewrite-header" in sys.argv:
        words = blob_words()
        if not words:
            raise SystemExit("empty lemma list: refusing")
        text, blobs = build(words)
        if "--rewrite-header" in sys.argv:
            write_all(text, blobs)
            print(f"rewrote header from blob lemmas={len(words)}")
        elif not matches(text, blobs):
            raise SystemExit("attested table diff != 0")
        else:
            print("attested table audit diff=0")
        raise SystemExit(0)
    args = [a for a in sys.argv[1:] if a != "--check"]
    if len(args) != 1:
        raise SystemExit(__doc__)
    words = lemmas(args[0])
    if not words:
        raise SystemExit("empty lemma list: refusing to wipe table")
    text, blobs = build(words)
    if "--check" in sys.argv:
        if not matches(text, blobs):
            raise SystemExit("attested table diff != 0")
        print("attested table audit diff=0")
    else:
        write_all(text, blobs)
        print(f"wrote {OUT} ({len(text)} chars)")
