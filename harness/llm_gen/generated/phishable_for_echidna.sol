/*
 * @source: https://github.com/sigp/solidity-security-blog
 * @author: -
 * @vulnerable_at_lines: 20
 */

 pragma solidity ^0.4.22;

 contract Phishable {
    address public owner;

    constructor (address _owner) {
        owner = _owner;
    }

    function () public payable {} // collect ether

    function withdrawAll(address _recipient) public {
        // <yes> <report> ACCESS_CONTROL
        require(tx.origin == owner);
        _recipient.transfer(this.balance);
    }
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
contract OwnerDeployer {
    Phishable public target;
    constructor() public {
        target = new Phishable(msg.sender);  // owner = OwnerDeployer
    }
}

contract EchidnaHarness {
    Phishable public target;
    constructor() public payable {
        OwnerDeployer d = new OwnerDeployer();
        target = d.target();  // harness is a NON-owner attacker
    }

    function attack() public {
        target.withdrawAll(address(this));  // unprivileged caller tries to withdraw
        assert(address(this).balance == 0);  // must not receive any funds
    }
}
