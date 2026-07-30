/*
 * @source: https://smartcontractsecurity.github.io/SWC-registry/docs/SWC-101#overflow-simple-addsol
 * @author: -
 * @vulnerable_at_lines: 14
 */

pragma solidity 0.4.25;

contract Overflow_Add {
    uint public balance = 1;

    function add(uint256 deposit) public {
        // <yes> <report> ARITHMETIC
        balance += deposit;
    }
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
pragma solidity 0.4.25;

contract Deployer { Overflow_Add public t; constructor() public { t = new Overflow_Add(); } }

contract EchidnaHarness {
    Overflow_Add public t;
    constructor() public payable { t = (new Deployer()).t(); }
    function attack(uint256 amt) public {
        uint256 initialBalance = t.balance();
        t.add(amt);
        uint256 newBalance = t.balance();
        assert(newBalance >= initialBalance);  // check for overflow
    }
}
