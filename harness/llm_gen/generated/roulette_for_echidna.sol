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
pragma solidity ^0.4.25;

contract RouletteDeployer {
    Roulette public target;
    constructor() public payable {
        target = (new Roulette).value(msg.value)();
    }
}

contract EchidnaHarness {
    Roulette public target;

    constructor() public payable {
        RouletteDeployer d = (new RouletteDeployer).value(10 ether)();
        target = d.target();
    }

    function attack() public {
        // Attempt to call the fallback function to win the game
        target.call.value(10 ether)();
        // Assert that the harness did not win the game and drain the contract
        assert(address(this).balance < 10 ether);
    }

    function() public payable {}
}
