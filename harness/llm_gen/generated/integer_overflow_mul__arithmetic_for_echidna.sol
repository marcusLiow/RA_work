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
contract Deployer { 
    IntegerOverflowMul public t; 
    constructor() public { 
        t = new IntegerOverflowMul(); 
    } 
}

contract EchidnaHarness {
    IntegerOverflowMul public t;
    constructor() public payable { 
        t = (new Deployer()).t(); 
    }

    function attack(uint256 input) public {
        if (input == 0 || input == 1) return;
        uint256 oldCount = t.count();
        t.run(input);
        uint256 newCount = t.count();
        assert(newCount / input == oldCount); // Check for overflow
    }
}
