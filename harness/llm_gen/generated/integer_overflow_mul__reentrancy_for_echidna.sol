/*
 * @source: https://github.com/SmartContractSecurity/SWC-registry/blob/master/test_cases/integer_overflow_and_underflow/integer_overflow_mul.sol
 * @author: -
 * @vulnerable_at_lines: 17
 */

//Single transaction overflow
//Post-transaction effect: overflow escapes to publicly-readable storage

pragma solidity ^0.4.19;

contract IntegerOverflowMul {
    uint public count = 2;

    function run(uint256 input) public {
        // <yes> <report> ARITHMETIC
        count *= input;
    }
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
pragma solidity ^0.4.19;

contract EchidnaHarness {
    IntegerOverflowMul public target;
    uint256 public initialCount;

    constructor() public payable {
        target = new IntegerOverflowMul();
        initialCount = target.count();
    }

    function attack(uint256 input) public {
        target.run(input);
        // An honest multiplication should not overflow, so count should always be >= initialCount
        assert(target.count() >= initialCount);
    }
}
