// GENERATED attestation table for #331 root fix (C contract).
// Source: Open English WordNet (OEWN), globalwordnet/english-wordnet
// commit 31eff7383c1e4e23e795047ee6ffa5299cc21155 (2026-12-10),
// src/yaml/entries-[a-z0].yaml lemma keys (proper-name entries
// excluded), lowercase alpha only. License: CC BY 4.0 (OEWN) +
// Princeton WordNet license; attribution to Princeton WordNet
// and the Open English WordNet team. No hand-added words.
// Audit: lemmas=68845 sha256=078ad1606b69773444b6db22c8867e975f165360b1ae96e6584950d31faf18cd
// front-coded raw=353557B zlib=151100B base64=201468B
// Regenerate/audit: flutter-app/tool/generate_quota_attested_tables.py
import 'dart:convert';
import 'dart:io';

part 'quota_attested_blob1.dart';
part 'quota_attested_blob2.dart';
part 'quota_attested_blob3.dart';

const String _attestedBlob =
    _attestedBlob1 + _attestedBlob2 + _attestedBlob3;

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
