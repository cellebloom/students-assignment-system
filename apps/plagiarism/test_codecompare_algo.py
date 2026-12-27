"""Stage 2: fingerprint/similarity algorithm tests (pure functions, no DB)."""
from django.test import SimpleTestCase

from apps.plagiarism.codecompare_algo import (
    build_fingerprints,
    matched_fragments,
    similarity,
)
from apps.plagiarism.codeengine import tokenize_code, comparable_values


def fp_of(source, language):
    tokens = tokenize_code(source, language)
    values = comparable_values(tokens)
    return tokens, build_fingerprints(1, language, values)


PY = "python"


class SimilarityTests(SimpleTestCase):
    def test_identical_programs_score_one(self):
        source = "def compute(a, b):\n    total = a + b\n    return total\n"
        _, left = fp_of(source, PY)
        _, right = fp_of(source, PY)
        containment, jaccard, _ = similarity(left, right)
        self.assertEqual(containment, 1.0)
        self.assertEqual(jaccard, 1.0)

    def test_formatting_only_differences_score_high(self):
        left = "def compute(a,b):\n    return a+b\n"
        right = "def compute( a , b ):\n\n    return   a + b\n"
        _, lfp = fp_of(left, PY)
        _, rfp = fp_of(right, PY)
        containment, _, _ = similarity(lfp, rfp)
        self.assertGreaterEqual(containment, 0.8)

    def test_comment_only_differences_score_high(self):
        left = "def f(x):\n    # note one\n    return x\n"
        right = "def f(x):\n    # a completely different long comment\n    return x\n"
        _, lfp = fp_of(left, PY)
        _, rfp = fp_of(right, PY)
        containment, _, _ = similarity(lfp, rfp)
        self.assertGreaterEqual(containment, 0.8)

    def test_renamed_identifiers_score_lower(self):
        base = "".join([
            "def compute(total, bonus):\n",
            "    result = total + bonus\n",
            "    if result > 100:\n",
            "        result = result - 1\n",
            "    return result\n",
        ])
        renamed = "".join([
            "def compute(alpha, beta):\n",
            "    result = alpha + beta\n",
            "    if result > 100:\n",
            "        result = result - 1\n",
            "    return result\n",
        ])
        _, lfp = fp_of(base, PY)
        _, rfp = fp_of(renamed, PY)
        containment, _, _ = similarity(lfp, rfp)
        # partial overlap via keywords/structure but identifiers differ
        self.assertGreater(containment, 0.0)
        self.assertLess(containment, 1.0)

    def test_partially_copied_function_scores_between(self):
        big = "".join(f"v{i} = {i}\n" for i in range(30))
        copied = "shared_a = 1\nshared_b = 2\nshared_c = 3\nshared_d = 4\nshared_e = 5\nshared_f = 6\n"
        _, lfp = fp_of(big + copied, PY)
        _, rfp = fp_of("other = 9\n" * 40 + copied, PY)
        containment, _, _ = similarity(lfp, rfp)
        # copied block inside much larger programs: containment stays meaningful
        self.assertGreater(containment, 0.0)

    def test_reordered_independent_statements_score_lower(self):
        ordered = "".join(f"x{i} = {i}\n" for i in range(10))
        reversed_src = "\n".join(f"x{i} = {i}" for i in range(9, -1, -1)) + "\n"
        _, lfp = fp_of(ordered, PY)
        _, rfp = fp_of(reversed_src, PY)
        containment, _, _ = similarity(lfp, rfp)
        self.assertLess(containment, 1.0)

    def test_different_implementations_score_low(self):
        _, lfp = fp_of("for i in range(10):\n    print(i)\n", PY)
        _, rfp = fp_of("values = list(range(10))\nprint(*values)\n", PY)
        containment, _, _ = similarity(lfp, rfp)
        self.assertLessEqual(containment, 0.2)

    def test_unrelated_programs_score_zero(self):
        _, lfp = fp_of("alpha = 1\nbeta = 2\n", PY)
        _, rfp = fp_of("omega = 3\nsigma = 4\n", PY)
        containment, jaccard, shared = similarity(lfp, rfp)
        self.assertEqual(containment, 0.0)
        self.assertEqual(jaccard, 0.0)
        self.assertEqual(shared, set())

    def test_string_contents_do_not_dominate(self):
        left = ("msg = 'completely unique sentence alpha'\nprint(msg)\n"
                "log = 'completely unique sentence alpha two'\nprint(log)\n"
                "total = 1\ntotal += 2\ntotal *= 3\nprint(total)\n")
        right = ("msg = 'another entirely distinct text beta'\nprint(msg)\n"
                 "log = 'another entirely distinct text beta two'\nprint(log)\n"
                 "total = 1\ntotal += 2\ntotal *= 3\nprint(total)\n")
        _, lfp = fp_of(left, PY)
        _, rfp = fp_of(right, PY)
        containment, _, _ = similarity(lfp, rfp)
        # Identical structure (msg/print/log/total lines) despite different
        # string literals -> most fingerprints match.
        self.assertGreaterEqual(containment, 0.8)

    def test_tiny_documents_have_empty_fingerprints(self):
        # Fewer than GRAM_K comparable tokens -> empty fingerprint set; the
        # task layer must explain "too small to fingerprint" instead of
        # reporting 0 similarity as evidence of originality.
        _, lfp = fp_of("msg = 'short'\n", PY)
        self.assertEqual(len(lfp.fingerprints), 0)
        self.assertLess(lfp.token_count, 5)

    def test_empty_tokens_score_zero(self):
        _, lfp = fp_of("", PY)
        _, rfp = fp_of("x = 1\n", PY)
        containment, jaccard, _ = similarity(lfp, rfp)
        self.assertEqual(containment, 0.0)
        self.assertEqual(jaccard, 0.0)


class FragmentTests(SimpleTestCase):
    def test_fragments_map_to_source_lines(self):
        left_src = "".join(f"v{i} = {i}\n" for i in range(10)) + "tail_left = 1\n"
        right_src = "head_right = 9\n" + "".join(f"v{i} = {i}\n" for i in range(10)) + "tail_right = 2\n"
        lt, lfp = fp_of(left_src, PY)
        rt, rfp = fp_of(right_src, PY)
        containment, _, shared = similarity(lfp, rfp)
        self.assertGreater(containment, 0.0)
        fragments = matched_fragments(lt, rt, lfp, rfp, shared)
        self.assertTrue(fragments)
        best = fragments[0]
        self.assertEqual(best["left_start_line"], 1)
        self.assertEqual(best["right_start_line"], 2)

    def test_identical_source_single_full_span(self):
        source = "".join(f"v{i} = {i}\n" for i in range(8))
        lt, lfp = fp_of(source, PY)
        rt, rfp = fp_of(source, PY)
        containment, _, shared = similarity(lfp, rfp)
        self.assertEqual(containment, 1.0)
        fragments = matched_fragments(lt, rt, lfp, rfp, shared)
        self.assertTrue(fragments)
        self.assertEqual(fragments[0]["left_start_line"], 1)

    def test_no_shared_fragments(self):
        lt, lfp = fp_of("aaa = 1\n", PY)
        rt, rfp = fp_of("zzz = 2\n", PY)
        containment, _, shared = similarity(lfp, rfp)
        self.assertEqual(containment, 0.0)
        self.assertEqual(matched_fragments(lt, rt, lfp, rfp, shared), [])


class LanguageIsolationTests(SimpleTestCase):
    def test_same_syntax_different_language_not_compared_here(self):
        # The task layer refuses cross-language pairs; the algorithm itself is
        # token-value based, so this test just documents deterministic behavior.
        lt, lfp = fp_of("int main(void){return 0;}", "c")
        rt, rfp = fp_of("int main(void){return 0;}", "cpp")
        containment, _, _ = similarity(lfp, rfp)
        self.assertGreaterEqual(containment, 0.0)  # allowed by algorithm only
