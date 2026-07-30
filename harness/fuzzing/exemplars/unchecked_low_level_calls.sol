// Echidna harness EXEMPLAR for an UNCHECKED LOW-LEVEL CALL bug.
//
// Vault.payout does `to.call.value(amt)()` and ignores the return value, then
// credits `to` regardless -- so a failed transfer is treated as success.
//
// The harness deploys a Rejector that REVERTS on receiving ETH, funds the vault,
// then pays out to the Rejector. The send fails but the vault credits anyway, so
// asserting "a failed payout must not credit" is broken => CONFIRMED.
pragma solidity ^0.4.25;

contract Vault {
    mapping(address => uint256) public credited;
    function () public payable {}
    function payout(address to, uint256 amt) public {
        to.call.value(amt)();            // BUG: return value ignored
        credited[to] += amt;
    }
}

contract Rejector { function () public payable { revert(); } }   // refuses ETH

contract EchidnaHarness {
    Vault public v;
    Rejector public r;
    constructor() public payable {
        v = new Vault();
        r = new Rejector();
        address(v).transfer(2 ether);    // fund the vault so payout can attempt a send
    }
    function attack(uint256 amt) public {
        if (amt == 0 || amt > 1 ether) return;
        v.payout(address(r), amt);                       // call reverts -> ignored
        assert(v.credited(address(r)) == 0);             // a failed payout must not credit
    }
}
