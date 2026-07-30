/*
 * @source: https://github.com/SmartContractSecurity/SWC-registry/blob/master/test_cases/integer_overflow_and_underflow/integer_overflow_minimal.sol
 * @author: -
 * @vulnerable_at_lines: 17
 */

//Single transaction overflow
//Post-transaction effect: overflow escapes to publicly-readable storage

pragma solidity ^0.4.19;

contract IntegerOverflowMinimal {
    uint public count = 1;

    function run(uint256 input) public {
        // <yes> <report> ARITHMETIC
        count -= input;
    }
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
pragma solidity ^0.4.19;

contract Deployer { 
    IntegerOverflowMinimal public t; 
    constructor() public { 
        t = new IntegerOverflowMinimal(); 
    } 
}

contract EchidnaHarness {
    IntegerOverflowMinimal public t;
    constructor() public payable { 
        t = (new Deployer()).t(); 
    }
    function attack(uint256 amt) public {
        if (amt == 0) return;
        uint256 initialCount = t.count();
        t.run(amt);
        uint256 newCount = t.count();
        assert(newCount <= initialCount);  // ensure no underflow occurred
    }
}
