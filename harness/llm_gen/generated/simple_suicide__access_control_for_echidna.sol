/*
 * @source: https://github.com/SmartContractSecurity/SWC-registry/blob/master/test_cases/unprotected_critical_functions/simple_suicide.sol
 * @author: -
 * @vulnerable_at_lines: 12,13
 */

//added prgma version
pragma solidity ^0.4.0;

contract SimpleSuicide {
  // <yes> <report> ACCESS_CONTROL
  function sudicideAnyone() {
    selfdestruct(msg.sender);
  }

}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
pragma solidity ^0.4.0;

contract SimpleSuicideDeployer {
    SimpleSuicide public target;
    constructor() public {
        target = new SimpleSuicide();
    }
}

contract EchidnaHarness {
    SimpleSuicide public target;
    address public originalOwner;

    constructor() public payable {
        SimpleSuicideDeployer d = new SimpleSuicideDeployer();
        target = d.target();
        originalOwner = address(d);
    }

    function attack() public {
        target.sudicideAnyone();
        assert(address(target).balance > 0); // Ensure the contract is not destroyed
    }
}
