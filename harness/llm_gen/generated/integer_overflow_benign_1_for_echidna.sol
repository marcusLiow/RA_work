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

contract IntegerOverflowBenign1Deployer {
    IntegerOverflowBenign1 public target;
    constructor() public {
        target = new IntegerOverflowBenign1();
    }
}

contract EchidnaHarness {
    IntegerOverflowBenign1 public target;

    constructor() public payable {
        IntegerOverflowBenign1Deployer deployer = new IntegerOverflowBenign1Deployer();
        target = deployer.target();
    }

    function attack() public {
        target.run(2); // Attempt to cause underflow
        assert(target.count() == 1); // Ensure count remains unchanged
    }
}
