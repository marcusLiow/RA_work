// Echidna harness EXEMPLAR for an ACCESS-CONTROL bug (multiowned_vulnerable.sol).
//
// The bug: MultiOwnable.newOwner() is MISSING the onlyOwner modifier, so ANY
// account can register itself as an owner (and then use owner-only functions).
//
// Two things this example demonstrates that an access-control harness MUST do:
//   1. Deploy the target through a HELPER (OwnerDeployer) so the privileged
//      role (root/owner) belongs to the helper, NOT to the harness. The harness
//      is therefore an UNPRIVILEGED attacker at a different address. If the
//      harness deployed the target directly it would BE the owner and the test
//      would be meaningless.
//   2. The constructor is `payable` (Echidna funds the test contract).
//
// The invariant: a non-owner must never be able to become an owner. When the
// unprotected newOwner() lets the harness register itself, the assertion fails
// => Echidna reports the access-control violation CONFIRMED.
pragma solidity ^0.4.23;

contract MultiOwnable {
  address public root;
  mapping (address => address) public owners;
  constructor() public { root = msg.sender; owners[root] = root; }
  modifier onlyOwner() { require(owners[msg.sender] != 0); _; }
  function newOwner(address _owner) external returns (bool) {   // missing onlyOwner
    require(_owner != 0);
    owners[_owner] = msg.sender;
    return true;
  }
}
contract TestContract is MultiOwnable {
  function withdrawAll() onlyOwner { msg.sender.transfer(this.balance); }
  function() payable {}
}

// ===== access-control harness =====
contract OwnerDeployer {
  TestContract public target;
  constructor() public { target = new TestContract(); }   // root = OwnerDeployer
}
contract EchidnaHarness {
  TestContract public target;
  constructor() public payable {
    OwnerDeployer d = new OwnerDeployer();
    target = d.target();                 // harness is a NON-owner attacker
  }
  function attack() public {
    target.newOwner(address(this));      // unprivileged caller tries to gain ownership
    assert(target.owners(address(this)) == address(0));  // must stay a non-owner
  }
}
