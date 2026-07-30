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
// [pragma removed -- file already declares one]

contract OwnerDeployer {
    // no-op helper not needed here since owner is set via tx.origin trick
}

contract EchidnaHarness {
    Phishable public target;
    uint public funded;

    constructor() public payable {
        // Deploy the target with owner == tx.origin (the EOA driving this tx).
        // This models the phishing scenario: the real owner's EOA is the
        // tx.origin, but the actual caller of withdrawAll will be THIS
        // contract (msg.sender), which is NOT the owner.
        target = new Phishable(tx.origin);

        funded = 0.1 ether;
        require(address(this).balance >= funded, "SETUP: harness needs ether");

        // Fund the target via its payable fallback (exists in source).
        bool sent = address(target).call.value(funded)();
        require(sent, "SETUP: funding failed");
        require(address(target).balance >= funded, "SETUP: target not funded");

        // Confirm exploit precondition: owner is tx.origin, and this
        // harness contract is NOT the owner (it's msg.sender, an attacker).
        require(target.owner() == tx.origin, "SETUP: owner mismatch");
        require(target.owner() != address(this), "SETUP: harness is owner");
    }

    // Unauthorized attacker (this contract) attempts to drain funds.
    // In the vulnerable contract, tx.origin == owner passes the check
    // even though msg.sender (this contract) != owner.
    function attack() public {
        target.withdrawAll(address(this));

        // Invariant: an unauthorized caller (msg.sender != owner) must
        // NEVER be able to drain the target's funds. If the phishing bug
        // is present, funds are drained and this assertion fails.
        assert(address(target).balance >= funded);
    }

    function () public payable {}
}
