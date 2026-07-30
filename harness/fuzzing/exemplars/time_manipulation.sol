// Echidna harness EXEMPLAR for a TIME-MANIPULATION bug.
//
// play() is payable and pays out the pot only when block.timestamp hits a
// miner-chooseable value (`% 15 == 0`). A miner can guarantee a win by setting
// the timestamp -- so the win is timestamp-controllable.
//
// Echidna natively ADVANCES block.timestamp between calls. The oracle is simply:
// the attacker must NEVER be able to win. We record any payout received in a
// payable fallback and `assert(won == 0)`. When Echidna warps time to the winning
// timestamp the payout fires, won becomes > 0, and the assertion breaks =>
// CONFIRMED.
//
// NOTE: do NOT try to pre-seed the pot via `transfer` -- the target usually has no
// payable fallback, so that reverts in the constructor. Winning at all (won != 0)
// already demonstrates the timestamp control; profit is not required.
pragma solidity ^0.4.25;

contract TimedGame {
    function play() public payable {
        require(msg.value == 10 ether);                // pay to play
        if (block.timestamp % 15 == 0) {               // win at a miner-chooseable time
            msg.sender.transfer(address(this).balance);
        }
    }
}

contract EchidnaHarness {
    TimedGame public g;
    uint256 public won;
    constructor() public payable { g = new TimedGame(); }   // no seeding
    function () public payable { won += msg.value; }        // record any payout received
    function play() public {
        g.play.value(10 ether)();                           // Echidna warps block.timestamp
        assert(won == 0);                                   // attacker must NEVER win via the timestamp
    }
}
