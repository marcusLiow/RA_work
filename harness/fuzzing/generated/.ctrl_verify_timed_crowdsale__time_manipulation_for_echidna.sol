/*
 * @source: https://github.com/SmartContractSecurity/SWC-registry/blob/master/test_cases/timestamp_dependence/timed_crowdsale.sol
 * @author: -
 * @vulnerable_at_lines: 13
 */

pragma solidity ^0.4.25;

contract TimedCrowdsale {
  // Sale should finish at a predetermined block number instead of relying on
  // block.timestamp, which can be manipulated by miners within a certain
  // tolerance. Using block.number ties the sale end to the chain's block
  // production, which cannot be arbitrarily chosen by a miner.
  uint256 public saleEndBlock = 7000000; // approximate block for January 1, 2019

  function isSaleFinished() view public returns (bool) {
    return block.number >= saleEndBlock;
  }
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
contract EchidnaHarness {
    TimedCrowdsale public target;

    constructor() public payable {
        target = new TimedCrowdsale();
        require(target.isSaleFinished() == false, "SETUP: sale already finished");
    }

    function attack() public {
        bool finished = target.isSaleFinished();
        assert(!finished);
    }
}
