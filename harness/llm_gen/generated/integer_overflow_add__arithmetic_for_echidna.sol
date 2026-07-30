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
pragma solidity ^0.4.19;

contract Deployer { IntegerOverflowAdd public t; constructor() public { t = new IntegerOverflowAdd(); } }

contract EchidnaHarness {
    IntegerOverflowAdd public t;
    constructor() public payable { t = (new Deployer()).t(); }
    function attack(uint256 amt) public {
        uint256 initialCount = t.count();
        t.run(amt);
        uint256 newCount = t.count();
        assert(newCount >= initialCount); // Overflow should not occur, newCount must be >= initialCount
    }
}
