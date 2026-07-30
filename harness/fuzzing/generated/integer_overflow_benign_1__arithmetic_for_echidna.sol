/*
 * @source: https://github.com/SmartContractSecurity/SWC-registry/blob/master/test_cases/integer_overflow_and_underflow/integer_overflow_benign_1.sol
 * @author: -
 * @vulnerable_at_lines: 17
 */

//Single transaction overflow
//Post-transaction effect: overflow never escapes function

pragma solidity ^0.4.19;

contract IntegerOverflowBenign1 {
    uint public count = 1;

    function run(uint256 input) public {
        // <yes> <report> ARITHMETIC
        uint res = count - input;
    }
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
// [pragma removed -- file already declares one]

contract Deployer {
    IntegerOverflowBenign1 public t;
    constructor() public { t = new IntegerOverflowBenign1(); }
}

contract EchidnaHarness {
    IntegerOverflowBenign1 public t;

    constructor() public payable {
        t = (new Deployer()).t();
        // sanity check: initial count must be 1 as per contract source
        require(t.count() == 1, "SETUP: unexpected initial count");
    }

    // Explicit boundary-driving calls to force the internal
    // `count - input` subtraction to underflow (count = 1, input huge).
    function attack() public {
        uint256 before = t.count();

        uint256 HUGE = 2**255;
        uint256 MAX  = uint256(0) - 1;

        t.run(HUGE);
        t.run(MAX);
        t.run(MAX / 2 + 1);
        t.run(before + 1); // smallest value that underflows given current count

        // The overflow in `run` is local (uint res) and never escapes the
        // function per the contract's design: `count` must remain unchanged
        // no matter what input is used to trigger the underflow.
        assert(t.count() == before);
    }

    // Fuzzable entry point so Echidna can also search arbitrary inputs
    // around the explicit boundary values above.
    function attack(uint256 v) public {
        uint256 before = t.count();
        t.run(v);
        assert(t.count() == before);
    }
}
