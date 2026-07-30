/*
 * @source: https://consensys.github.io/smart-contract-best-practices/known_attacks/
 * @author: consensys
 * @vulnerable_at_lines: 17
 */

pragma solidity ^0.4.0;

contract Reentrancy_insecure {

    // INSECURE
    mapping (address => uint) private userBalances;

    function withdrawBalance() public {
        uint amountToWithdraw = userBalances[msg.sender];
        // <yes> <report> REENTRANCY
        (bool success, ) = msg.sender.call.value(amountToWithdraw)(""); // At this point, the caller's code is executed, and can call withdrawBalance again
        require(success);
        userBalances[msg.sender] = 0;
    }
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
// [pragma removed -- file already declares one]

// Force-funds the target with ETH via selfdestruct, since Reentrancy_insecure
// exposes no payable deposit function (only withdrawBalance()). This simulates
// "other people's money" sitting in the target contract.
contract Victim {
    constructor(address target) public payable {
        selfdestruct(target);
    }
}

contract EchidnaHarness {
    Reentrancy_insecure public target;
    uint256 public deposited;   // the harness itself never deposits (no deposit fn exists)
    uint256 public withdrawn;   // total ETH pulled into the harness via reentrant calls
    bool internal reentering;

    constructor() public payable {
        target = new Reentrancy_insecure();

        // Force-fund the target with victim ETH so there is real balance to drain
        // if the reentrancy in withdrawBalance() is exploitable.
        (new Victim).value(3 ether)(address(target));

        deposited = 0; // no way to legitimately deposit via the given interface

        // Prove there is money sitting in the target contract to potentially steal.
        require(address(target).balance > deposited, "SETUP: no third-party funds in target");
    }

    function attack() public {
        reentering = true;
        target.withdrawBalance();
        reentering = false;

        // An honest caller with zero recorded balance should never receive more
        // than it deposited. If reentrancy drains the victim's forced-funded ETH
        // into this harness, withdrawn will exceed deposited.
        assert(withdrawn <= deposited);
    }

    function () public payable {
        withdrawn += msg.value;
        // Re-enter while the target still holds enough balance to pay out,
        // attempting to exploit the call-before-state-update pattern.
        if (reentering && address(target).balance >= 0) {
            if (address(target).balance > 0) {
                target.withdrawBalance();
            }
        }
    }
}
