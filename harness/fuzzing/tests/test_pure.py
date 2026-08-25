#!/usr/bin/env python3
"""Unit tests for the pure functions where defects have actually occurred.

Deliberately stdlib `unittest`, not pytest: the project had no test infrastructure
and no pinned test dependency, and `python -m unittest` works everywhere.

Scope is the six functions named in PLAN.md phase 6 plus the three added during
phase 1. Each test below corresponds to a real defect or a real design decision,
not to coverage for its own sake -- every one of these behaviours was learned by
running the pipeline and noticing a wrong number.

    python -m unittest discover -s tests -v
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import agent          # noqa: E402
import fuzz           # noqa: E402
import run_echidna    # noqa: E402


class TestRelaxPragma(unittest.TestCase):
    """Echidna requires solc >= 0.4.25; many corpus contracts pin below it."""

    # NOTE: relax_pragma returns (source, note) -- the note records what it did,
    # which is why it is a tuple and not just the rewritten source.
    def test_relaxes_exact_pin_below_floor(self):
        out, note = agent.relax_pragma("pragma solidity 0.4.15;", "0.4.25")
        self.assertIn("^0.4.25", out)
        self.assertIsNotNone(note)

    def test_never_crosses_a_minor_line(self):
        # 0.5.x must not be relaxed to a 0.4.x compiler, or vice versa
        out, _ = agent.relax_pragma("pragma solidity 0.5.0;", "0.4.25")
        self.assertNotIn("^0.4.25", out)

    def test_leaves_caret_ranges_alone(self):
        src = "pragma solidity ^0.8.0;"
        out, note = agent.relax_pragma(src, "0.8.0")
        self.assertEqual(out, src)
        self.assertIsNone(note)


class TestAssemble(unittest.TestCase):
    """Two pragmas in one file will not compile: the harness half must be stripped."""

    def test_strips_pragma_from_the_harness_half(self):
        target = "pragma solidity ^0.4.25;\ncontract T { }"
        harness = "pragma solidity ^0.4.25;\ncontract EchidnaHarness { }"
        out = agent.assemble(target, harness, "0.4.25")
        self.assertEqual(out.count("pragma solidity"), 1)

    def test_strips_spdx_from_the_harness_half(self):
        target = "// SPDX-License-Identifier: MIT\npragma solidity ^0.8.0;\ncontract T { }"
        harness = "// SPDX-License-Identifier: MIT\ncontract EchidnaHarness { }"
        out = agent.assemble(target, harness, "0.8.0")
        self.assertLessEqual(out.count("SPDX-License-Identifier"), 1)


class TestClassifyEchidna(unittest.TestCase):
    """Echidna's --format json is unusable; text output is parsed instead."""

    def test_falsified_is_confirmed(self):
        v, _ = run_echidna.classify("Test echidna_check() falsified!", "")
        self.assertEqual(v, "CONFIRMED")

    def test_test_limit_reached_is_static_only(self):
        v, _ = run_echidna.classify("Test limit reached", "")
        self.assertEqual(v, "STATIC_ONLY")

    def test_passing_is_static_only(self):
        v, _ = run_echidna.classify("echidna_check: passing", "")
        self.assertEqual(v, "STATIC_ONLY")

    def test_garbage_is_error_not_a_clean_negative(self):
        # The dangerous failure mode: an unparseable run must NOT read as
        # "ran and found nothing".
        v, _ = run_echidna.classify("", "crytic-compile: fatal")
        self.assertEqual(v, "ERROR")

    def test_empty_output_is_error(self):
        v, _ = run_echidna.classify("", "")
        self.assertEqual(v, "ERROR")


class TestIsTrivialConfirm(unittest.TestCase):
    """Kept as a SIGNAL after phase 1a; must never again gate verification."""

    def test_single_call_sequence_is_trivial(self):
        self.assertTrue(agent.is_trivial_confirm("Call sequence: [foo()]"))

    def test_multi_call_sequence_is_not_trivial(self):
        self.assertFalse(agent.is_trivial_confirm("Call sequence: [foo(); bar()]"))

    def test_unparseable_defaults_to_verify(self):
        # Fail safe: if we cannot tell, treat it as needing verification.
        self.assertTrue(agent.is_trivial_confirm("no brackets here"))
        self.assertTrue(agent.is_trivial_confirm(None))


class TestConfirmedClass(unittest.TestCase):
    """Phase 1b. A confirmation must say WHICH bug fired, not merely that one did."""

    def test_echidna_oracle_wins(self):
        cls, by = fuzz._confirmed_class(
            {"verdict": "FUZZED", "detectors": []},
            {"verdict": "CONFIRMED", "vuln_type": "reentrancy"})
        self.assertEqual(cls, "reentrancy")
        self.assertEqual(by, "echidna-oracle")

    def test_ityfuzz_detector_maps_to_a_class(self):
        cls, by = fuzz._confirmed_class(
            {"verdict": "BUG_FOUND", "detectors": ["Reentrancy"]}, None)
        self.assertEqual(cls, "reentrancy")
        self.assertIn("ityfuzz-detector", by)

    def test_the_real_mismatch_case(self):
        # Observed: ItyFuzz's reentrancy detector firing on a denial_of_service
        # contract, which it cannot detect. Must report reentrancy, not the label.
        cls, _ = fuzz._confirmed_class(
            {"verdict": "BUG_FOUND", "detectors": ["Reentrancy"]}, None)
        self.assertNotEqual(cls, "denial_of_service")

    def test_unknown_detector_is_none_never_a_silent_match(self):
        cls, by = fuzz._confirmed_class(
            {"verdict": "BUG_FOUND", "detectors": ["BrandNewDetector"]}, None)
        self.assertIsNone(cls)
        self.assertIn("unmapped", by)

    def test_nothing_found_is_none(self):
        cls, by = fuzz._confirmed_class(
            {"verdict": "FUZZED", "detectors": []}, {"verdict": "STATIC_ONLY"})
        self.assertIsNone(cls)
        self.assertIsNone(by)


class TestRunExitCodes(unittest.TestCase):
    """Phase 1c. A crashed stage must be visible, not silently absorbed."""

    def test_success_is_zero(self):
        self.assertEqual(fuzz._run(["true"]), 0)

    def test_failure_is_nonzero(self):
        self.assertNotEqual(fuzz._run(["false"]), 0)


class TestEmitFix(unittest.TestCase):
    """Phase 4. Only a VERIFIED verdict carries evidence that the fix works."""

    def setUp(self):
        import verify_confirms
        self.vc = verify_confirms
        self.row = {"file": "X.sol", "type": "reentrancy"}
        self.src = "contract X { function f() public {} }\n"
        self.safe = "contract X { function f() public { require(true); } }\n"

    def _emit(self, verdict):
        import tempfile
        d = tempfile.mkdtemp()
        return self.vc.emit_fix(d, self.row, "reentrancy", "X.sol",
                                self.src, self.safe, verdict)

    def test_unsound_emits_nothing(self):
        # The test fires on buggy AND fixed code, so it says nothing about the
        # fix. Emitting it as validated would misrepresent the evidence.
        self.assertIsNone(self._emit("unsound"))

    def test_unverified_emits_nothing(self):
        self.assertIsNone(self._emit("unverified"))

    def test_verified_emits_a_diff_with_caveats(self):
        p = self._emit("verified")
        self.assertIsNotNone(p)
        body = open(p).read()
        self.assertIn("--- a/X.sol", body)          # unified diff, not a rewrite
        self.assertIn("CAVEATS", body)
        self.assertIn("negative control VERIFIED", body)

    def test_identical_twin_emits_nothing(self):
        import tempfile
        d = tempfile.mkdtemp()
        self.assertIsNone(self.vc.emit_fix(d, self.row, "reentrancy", "X.sol",
                                           self.src, self.src, "verified"))


class TestContaminatedCheck(unittest.TestCase):
    """The gate that rejects an oracle the fuzzer can trip without the bug.

    Echidna prepends the fallback pseudo-signature to the ABI it fuzzes, and funds
    every sender, so an unguarded payable fallback that mutates state is a free
    lever on any assertion reading that state. Measured: 22/39 failing oracles had
    this shape vs 7/58 passing ones (Fisher p=0.000004).
    """

    UNGUARDED = """contract H {
    uint256 public withdrawn;
    function () public payable {
        withdrawn += msg.value;
    }
}"""
    GUARDED = """contract H {
    uint256 public withdrawn;
    function () public payable {
        require(msg.sender == address(bank));
        withdrawn += msg.value;
    }
}"""
    INERT = """contract H {
    function () public payable {
    }
}"""

    def test_unguarded_accumulator_is_flagged(self):
        bad, why = agent.contaminated_check(self.UNGUARDED)
        self.assertTrue(bad)
        self.assertIn("msg.sender", why)

    def test_msg_sender_guard_clears_it(self):
        self.assertFalse(agent.contaminated_check(self.GUARDED)[0])

    def test_fallback_that_mutates_nothing_is_fine(self):
        # Receiving ether is required for reentrancy; only STATE MUTATION matters.
        self.assertFalse(agent.contaminated_check(self.INERT)[0])

    def test_empty_input_is_silent(self):
        self.assertFalse(agent.contaminated_check("")[0])
        self.assertFalse(agent.contaminated_check(None)[0])

    def test_the_shipped_exemplar_passes_its_own_gate(self):
        # Regression: the reentrancy exemplar used to ship the unguarded pattern,
        # i.e. we were teaching the model the exact defect this gate rejects.
        import os
        p = os.path.join(os.path.dirname(HERE), "exemplars", "reentrancy.sol")
        if os.path.exists(p):
            self.assertFalse(agent.contaminated_check(open(p).read())[0],
                             "the shipped exemplar is contaminated")


if __name__ == "__main__":
    unittest.main(verbosity=2)
