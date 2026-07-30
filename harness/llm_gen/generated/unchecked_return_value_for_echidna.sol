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

contract Deployer { ReturnValue public t; constructor() public { t = new ReturnValue(); } }

contract EchidnaHarness {
    ReturnValue public t;
    constructor() public payable { t = (new Deployer()).t(); }

    function attack() public {
        // Attempt to call a non-existent function on a random address
        // This should fail and return false, but since the return value is unchecked, it will not revert
        bool ok = address(t).call(bytes4(keccak256("nonExistentFunction()")));
        assert(!ok); // The call should not succeed
    }
}
