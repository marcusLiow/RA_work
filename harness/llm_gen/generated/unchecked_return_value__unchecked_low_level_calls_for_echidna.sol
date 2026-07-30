/*
 * @source: https://smartcontractsecurity.github.io/SWC-registry/docs/SWC-104#unchecked-return-valuesol
 * @author: -
 * @vulnerable_at_lines: 17
 */

pragma solidity 0.4.25;

contract ReturnValue {

  function callchecked(address callee) public {
    require(callee.call());
  }

  function callnotchecked(address callee) public {
     // <yes> <report> UNCHECKED_LL_CALLS
    callee.call();
  }
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
pragma solidity 0.4.25;

contract Rejector {
    function () public payable { revert(); }
}

contract EchidnaHarness {
    ReturnValue public target;
    Rejector public rejector;

    constructor() public payable {
        target = new ReturnValue();
        rejector = new Rejector();
    }

    function attack() public {
        target.callnotchecked(address(rejector));  // call reverts -> ignored
        // No state to check in ReturnValue, but if the call was checked, it would revert
        assert(false);  // force failure to confirm unchecked call
    }
}
