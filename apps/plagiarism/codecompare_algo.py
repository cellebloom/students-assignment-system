"""Stage 2: fingerprinting, similarity scoring and fragment evidence.

Pure functions on top of :mod:`apps.plagiarism.codeengine` tokenization.

Scoring formula (documented for the teacher-facing report)
==========================================================
* Each eligible submission is reduced to a set of k-gram fingerprints of its
  comparable token values (identifiers/keywords/numbers as-is, strings as a
  single ``<STR>`` marker). Winnowing (window w) selects a bounded subset of
  hashes per document so fingerprint volume stays roughly linear.
* ``score = |left ∩ right| / max(|left|, |right|)`` — a containment-style
  ratio. Containment (instead of plain Jaccard) is used so a copied block
  inside a much larger program still scores high; Jaccard is reported as a
  secondary metric.
* ``score`` is an *indicator of shared code*, not proof of plagiarism: similar
  code may come from templates, common solutions or independent development.

Calibration status: the default threshold (0.5) is provisional. It must be
tuned with representative coursework samples before being treated as
meaningful; teachers can adjust it per task.
"""

import hashlib
from dataclasses import dataclass, field


GRAM_K = 5          # tokens per n-gram
WINDOW_W = 8        # winnowing window (hashes)
MAX_FRAGMENTS = 8   # matched fragments kept per pair
# Documents with fewer comparable tokens than MIN_GRAMS cannot form any k-gram;
# they are treated as too small to fingerprint (score 0 with an explanation).
MIN_GRAMS = GRAM_K


@dataclass
class CodeFingerprints:
    """Fingerprint set for one submission version."""

    version_id: int
    language: str
    token_count: int
    fingerprints: dict = field(default_factory=dict)   # hash -> first gram index
    grams: list = field(default_factory=list)          # ordered gram tuples
    lines: list = field(default_factory=list)          # line per gram start


def _gram_hashes(values, k=GRAM_K):
    """Yield (index, hash, gram) for every k-gram of the token values."""
    if len(values) < k:
        return
    for i in range(len(values) - k + 1):
        gram = tuple(values[i:i + k])
        digest = hashlib.sha256(" ".join(gram).encode("utf-8")).digest()
        yield i, int.from_bytes(digest[:8], "big"), gram


def build_fingerprints(version_id, language, values,
                       k=GRAM_K, window=WINDOW_W) -> CodeFingerprints:
    """Token values -> winnowing fingerprint set (hash -> first gram index).

    Short documents (fewer than k tokens) produce an empty fingerprint set;
    callers must treat an empty set as "too small to fingerprint" rather than
    "no similarity".
    """
    fingerprints = {}
    grams = []
    lines = []
    window_hashes = []          # (hash, index, gram) for current window
    for index, digest, gram in _gram_hashes(values, k):
        grams.append(gram)
        window_hashes.append((digest, index, gram))
        if len(window_hashes) < window:
            continue
        # Winnowing: keep the minimum hash of the window (rightmost on ties).
        best = min(window_hashes, key=lambda item: (item[0], -item[1]))
        fingerprints.setdefault(best[0], best[1])
        window_hashes = window_hashes[1:]
    # Flush the trailing window(s).
    while window_hashes:
        best = min(window_hashes, key=lambda item: (item[0], -item[1]))
        fingerprints.setdefault(best[0], best[1])
        window_hashes = window_hashes[1:]
    return CodeFingerprints(
        version_id=version_id,
        language=language,
        token_count=len(values),
        fingerprints=fingerprints,
        grams=grams,
        lines=lines,
    )


def similarity(left: CodeFingerprints, right: CodeFingerprints):
    """Return (containment, jaccard, shared_hash_set).

    containment = shared / max(|left|, |right|)  (primary score)
    jaccard     = shared / |union|               (secondary metric)
    """
    left_keys = set(left.fingerprints)
    right_keys = set(right.fingerprints)
    if not left_keys or not right_keys:
        return 0.0, 0.0, set()
    shared = left_keys & right_keys
    containment = len(shared) / max(len(left_keys), len(right_keys))
    jaccard = len(shared) / len(left_keys | right_keys)
    return containment, jaccard, shared


def _grams_at(fp: CodeFingerprints, shared_hashes):
    """Index positions in fp.grams whose hash is in shared_hashes."""
    positions = []
    seen = set()
    for index, digest, gram in _gram_hashes(_flatten_grams(fp.grams)):
        if digest in shared_hashes and digest not in seen:
            seen.add(digest)
            positions.append((index, digest))
    return positions


def _flatten_grams(grams):
    """Rebuild the flat token-value list from stored grams (k-consecutive)."""
    if not grams:
        return []
    flat = list(grams[0])
    for gram in grams[1:]:
        flat.append(gram[-1])
    return flat


def matched_fragments(left_tokens, right_tokens, left_fp, right_fp,
                      shared_hashes, max_fragments=MAX_FRAGMENTS):
    """Locate shared token runs and map them back to source lines.

    Returns a list of dicts with token-index ranges and 1-based line numbers
    for both sides, longest first. Uses difflib on the comparable token values
    to find contiguous matching blocks, filtered to grams present in the
    shared fingerprint set.
    """
    import difflib

    left_values = [t.value if t.kind != "str" else "<STR>"
                   for t in left_tokens]
    right_values = [t.value if t.kind != "str" else "<STR>"
                    for t in right_tokens]
    matcher = difflib.SequenceMatcher(None, left_values, right_values, autojunk=False)
    fragments = []
    for block in matcher.get_matching_blocks():
        if block.size < GRAM_K:
            continue
        left_lines = (left_tokens[block.a].line, left_tokens[block.a + block.size - 1].line)
        right_lines = (right_tokens[block.b].line, right_tokens[block.b + block.size - 1].line)
        fragments.append({
            "left_start_line": left_lines[0],
            "left_end_line": left_lines[1],
            "right_start_line": right_lines[0],
            "right_end_line": right_lines[1],
            "token_count": block.size,
            "left_preview": " ".join(left_values[block.a:block.a + min(block.size, 12)]),
            "right_preview": " ".join(right_values[block.b:block.b + min(block.size, 12)]),
        })
        if len(fragments) >= max_fragments:
            break
    fragments.sort(key=lambda f: f["token_count"], reverse=True)
    return fragments
