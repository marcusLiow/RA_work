/*
 * @source: https://github.com/ConsenSys/evm-analyzer-benchmark-suite/blob/master/benchmarks/integer_overflow_add.sol
 * @author: -
 * @vulnerable_at_lines: 17
 */

//Single transaction overflow
//Post-transaction effect: overflow escapes to publicly-readable storage

pragma solidity ^0.4.19;

contract IntegerOverflowAdd {
    uint public count = 1;

    function run(uint256 input) public {
        // <yes> <report> ARITHMETIC
        count += input;
    }
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
contract IntegerOverflowAddDeployer {
    IntegerOverflowAdd public target;
    constructor() public {
        target = new IntegerOverflowAdd();
    }
}

contract EchidnaHarness {
    IntegerOverflowAdd public target;

    constructor() public payable {
        IntegerOverflowAddDeployer deployer = new IntegerOverflowAddDeployer();
        target = deployer.target();
    }

    function attack(uint256 input) public {
        uint256 originalCount = target.count();
        target.run(input);
        assert(target.count() >= originalCount); // Ensure no overflow occurred
    }
}
