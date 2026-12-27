"""Stage 2 performance benchmark (read-only measurement utility, no DB writes).

Generates N synthetic Python submissions, tokenizes, fingerprints and compares
them, reporting timings and counts. Run via:
    .venv\\Scripts\\python.exe apps\\plagiarism\\benchmark_codecompare.py
"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")
import django  # noqa: E402

django.setup()

from apps.plagiarism import codeengine, codecompare_algo  # noqa: E402


def make_submission(seed: int, lines: int = 120) -> str:
    parts = ["import os", "import sys", ""]
    for i in range(lines):
        parts.append(f"def func_{seed}_{i}(alpha, beta):")
        parts.append(f"    total_{i} = alpha * {i} + beta")
        parts.append(f"    if total_{i} > {i * 7}:")
        parts.append(f"        print('value', total_{i})")
        parts.append(f"    return total_{i}")
        parts.append("")
    return "\n".join(parts)


def run(num_submissions: int = 20):
    sources = [make_submission(seed) for seed in range(num_submissions)]
    if num_submissions >= 2:
        sources[1] = sources[0]  # one duplicate
    total_bytes = sum(len(s.encode("utf-8")) for s in sources)

    t0 = time.monotonic()
    packs = []
    for i, source in enumerate(sources):
        tokens = codeengine.tokenize_code(source, "python")
        values = codeengine.comparable_values(tokens)
        packs.append((i, tokens, values))
    tokenize_time = time.monotonic() - t0
    token_count = sum(len(values) for _, _, values in packs)

    t1 = time.monotonic()
    fps = [codecompare_algo.build_fingerprints(i, "python", values)
           for _, _, values in packs]
    fingerprint_time = time.monotonic() - t1

    pairs = 0
    flagged = 0
    t2 = time.monotonic()
    for i in range(len(fps)):
        for j in range(i + 1, len(fps)):
            containment, _, _ = codecompare_algo.similarity(fps[i], fps[j])
            pairs += 1
            if containment >= 0.5:
                flagged += 1
    compare_time = time.monotonic() - t2
    total_time = time.monotonic() - t0

    print(f"submissions        : {num_submissions}")
    print(f"total source bytes : {total_bytes}")
    print(f"total tokens       : {token_count}")
    print(f"pairwise pairs     : {pairs}")
    print(f"tokenize time      : {tokenize_time:.2f}s")
    print(f"fingerprint time   : {fingerprint_time:.2f}s")
    print(f"compare time       : {compare_time:.2f}s")
    print(f"total time         : {total_time:.2f}s")
    print(f"flagged pairs      : {flagged}")


if __name__ == "__main__":
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    run(count)
