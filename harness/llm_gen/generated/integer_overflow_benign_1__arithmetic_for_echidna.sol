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
pragma solidity ^0.4.19;

contract Deployer { IntegerOverflowBenign1 public t; constructor() public { t = new IntegerOverflowBenign1(); } }

contract EchidnaHarness {
    IntegerOverflowBenign1 public t;
    constructor() public payable { t = (new Deployer()).t(); }
    function attack(uint256 input) public {
        if (input == 0) return;
        uint256 initialCount = t.count();
        t.run(input);
        uint256 newCount = t.count();
        assert(newCount == initialCount); // count should not change
    }
}
