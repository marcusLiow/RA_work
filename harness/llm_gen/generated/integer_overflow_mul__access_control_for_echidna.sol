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

contract IntegerOverflowMulDeployer {
    IntegerOverflowMul public target;
    constructor() public {
        target = new IntegerOverflowMul();
    }
}

contract EchidnaHarness {
    IntegerOverflowMul public target;
    uint public initialCount;

    constructor() public payable {
        IntegerOverflowMulDeployer d = new IntegerOverflowMulDeployer();
        target = d.target();
        initialCount = target.count();
    }

    function attack(uint256 input) public {
        target.run(input);
        assert(target.count() >= initialCount); // Ensure no overflow occurred
    }
}
