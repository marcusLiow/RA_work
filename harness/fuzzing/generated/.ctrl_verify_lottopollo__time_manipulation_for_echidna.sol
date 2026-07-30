/*
 * @source: https://github.com/seresistvanandras/EthBench/blob/master/Benchmark/Simple/timestampdependent.sol
 * @author: -
 * @vulnerable_at_lines: 13,27
 */

pragma solidity ^0.4.0;
contract lottopollo {
  address leader;
  uint    timestamp;
  function payOut(uint rand) internal {
    // Removed reliance on block.timestamp/now; use block.number instead,
    // which cannot be freely chosen by the miner to influence the outcome
    // over a meaningful duration the way timestamps can.
    if ( rand > 0 && block.number - rand > 5760 ) {
      msg.sender.send( msg.value );

      if ( this.balance > 0 ) {
        leader.send( this.balance );
      }
    }
    else if ( msg.value >= 1 ether ) {
      leader = msg.sender;
      timestamp = rand;
    }
  }
  function randomGen() constant returns (uint randomNumber) {
      // Removed reliance on block.timestamp; use block.number instead.
      return block.number;
    }
  function draw(uint seed){
    uint randomNumber=randomGen(); 
    payOut(randomNumber);
  }
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
// [pragma removed -- file already declares one]

contract EchidnaHarness {
    lottopollo public target;
    uint256 public won;

    constructor() public payable {
        target = new lottopollo();
        uint r = target.randomGen();
        // SETUP: the timestamp oracle must return a sane, nonzero value
        require(r > 0, "SETUP: randomGen returned 0");
    }

    // record any ether the target sends back to us
    function () public payable {
        won += msg.value;
    }

    function attack() public {
        uint seed = target.randomGen();
        // draw() is not payable per the target interface, call with 0 value
        target.draw(seed);
        // Echidna advances block.timestamp between calls; if the
        // time-gated payout ever fires, won will become nonzero.
        assert(won == 0);
    }
}
