/*
 * @source: https://smartcontractsecurity.github.io/SWC-registry/docs/SWC-112#proxysol
 * @author: -
 * @vulnerable_at_lines: 19
 */

pragma solidity ^0.4.24;

contract Proxy {

  address owner;

  constructor() public {
    owner = msg.sender;
  }

  function forward(address callee, bytes _data) public {
    // <yes> <report> ACCESS_CONTROL
    require(callee.delegatecall(_data)); //Use delegatecall with caution and make sure to never call into untrusted contracts
  }

}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
contract ProxyDeployer {
    Proxy public target;
    constructor() public {
        target = new Proxy(); // owner = ProxyDeployer
    }
}

contract EchidnaHarness {
    Proxy public target;
    address public originalOwner;

    constructor() public payable {
        ProxyDeployer d = new ProxyDeployer();
        target = d.target(); // harness is a NON-owner attacker
        originalOwner = address(d); // store the original owner
    }

    function attack() public {
        // Attempt to change the owner by calling a function that sets the owner
        bytes memory payload = abi.encodeWithSignature("setOwner(address)", address(this));
        target.forward(address(target), payload);
        // Assert that the owner has not changed
        assert(originalOwner == address(target));
    }
}
