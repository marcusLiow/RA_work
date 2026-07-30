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
contract OverflowDeployer {
    Overflow_Add public target;
    constructor() public { target = new Overflow_Add(); }
}

contract EchidnaHarness {
    Overflow_Add public target;
    uint256 constant MAX_UINT = 2**256 - 1;

    constructor() public payable {
        OverflowDeployer d = new OverflowDeployer();
        target = d.target();
    }

    function attack() public {
        uint256 initialBalance = target.balance();
        target.add(MAX_UINT);
        assert(target.balance() >= initialBalance); // balance should not overflow
    }
}
