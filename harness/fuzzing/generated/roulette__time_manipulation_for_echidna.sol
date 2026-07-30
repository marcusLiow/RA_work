/*
 * @source: https://github.com/sigp/solidity-security-blog
 * @author: -
 * @vulnerable_at_lines: 18,20
 */

pragma solidity ^0.4.25;

contract Roulette {
    uint public pastBlockTime; // Forces one bet per block

    constructor() public payable {} // initially fund contract

    // fallback function used to make a bet
    function () public payable {
        require(msg.value == 10 ether); // must send 10 ether to play
        // <yes> <report> TIME_MANIPULATION
        require(now != pastBlockTime); // only 1 transaction per block
        // <yes> <report> TIME_MANIPULATION
        pastBlockTime = now;
        if(now % 15 == 0) { // winner
            msg.sender.transfer(this.balance);
        }
    }
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
// [pragma removed -- file already declares one]

contract EchidnaHarness {
    Roulette public target;
    uint256 public won;

    constructor() public payable {
        // fund the target on creation so there's a pot to win
        target = (new Roulette).value(20 ether)();
        require(address(target).balance >= 20 ether, "SETUP: target not funded");
    }

    // record any payout received from the target's winning transfer
    function () public payable {
        won += msg.value;
    }

    function attack() public {
        // play the roulette fallback with the exact required bet
        require(address(this).balance >= 10 ether, "harness needs funds");
        target.call.value(10 ether)();
        assert(won == 0); // attacker must NEVER win via the timestamp-controlled condition
    }
}
