/*
 * @source: https://consensys.github.io/smart-contract-best-practices/known_attacks/
 * @author: consensys
 * @vulnerable_at_lines: 24
 */

pragma solidity ^0.4.0;

contract Reentrancy_cross_function {

    // INSECURE
    mapping (address => uint) private userBalances;

    function transfer(address to, uint amount) {
        if (userBalances[msg.sender] >= amount) {
            userBalances[to] += amount;
            userBalances[msg.sender] -= amount;
        }
    }

    function withdrawBalance() public {
        uint amountToWithdraw = userBalances[msg.sender];
        // <yes> <report> REENTRANCY
        (bool success, ) = msg.sender.call.value(amountToWithdraw)(""); // At this point, the caller's code is executed, and can call transfer()
        require(success);
        userBalances[msg.sender] = 0;
    }
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
// Echidna harness for reentrancy_cross_function.sol (Reentrancy_cross_function).
//
// IMPORTANT CAVEAT ABOUT THIS SPECIFIC TARGET:
// Reentrancy_cross_function exposes only two functions: `transfer` and
// `withdrawBalance`. There is NO payable deposit/donate entrypoint anywhere
// in its public interface, so `userBalances[msg.sender]` can never become
// positive through any legitimate call sequence (transfer only shuffles an
// already-existing balance, it can never create one). Since the contract
// also has no payable fallback, the only way to give it an ETH balance at
// all is to force-fund it via `selfdestruct` (representing money that ended
// up sitting in the contract from an outside source).
//
// This harness therefore:
//   1. Deploys the target.
//   2. Force-funds the target with "other people's" ether via a helper that
//      selfdestructs into it, so there is real balance sitting in the
//      contract for the reentrant call chain to interact with.
//   3. Repeatedly calls the target's real public entrypoints
//      (`transfer` and `withdrawBalance`) from `attack()`, and re-enters
//      through the fallback exactly as the vulnerable `withdrawBalance`
//      pattern (external call before state update) invites.
//   4. Tracks real ether actually received back from the target versus
//      what this contract itself ever legitimately deposited into the
//      target's balance-tracking system, and asserts the honest invariant
//      that a caller can never receive back more than it deposited.
//
// If the target's cross-function reentrancy pattern were reachable with a
// real backing balance, this assertion is exactly the one that would be
// violated (`withdrawn > deposited`), which is why it is written this way
// even though this stripped-down variant of the target has no deposit
// entrypoint of its own.
// [pragma removed -- file already declares one]

contract Victim {
    constructor() public payable {}

    function kill(address target) public {
        selfdestruct(target);
    }
}

contract EchidnaHarness {
    Reentrancy_cross_function public target;
    uint256 public deposited;
    uint256 public withdrawn;
    bool internal reentered;

    constructor() public payable {
        target = new Reentrancy_cross_function();

        // Force-fund the target with "other people's" ether: the target has
        // no payable fallback / deposit function, so selfdestruct is the
        // only way to make it actually hold a balance for the reentrant
        // withdraw chain to drain from.
        Victim v = (new Victim).value(5 ether)();
        v.kill(address(target));

        // This harness never legitimately deposited anything into the
        // target's own balance-tracking (no such entrypoint exists on the
        // target's interface).
        deposited = 0;
        withdrawn = 0;

        // Prove the setup actually worked: the target really holds real
        // ether that is not attributable to this attacker's own deposit.
        require(address(target).balance >= 5 ether, "SETUP: target not funded");
        require(address(target).balance > deposited, "SETUP: no third-party funds");
    }

    function attack() public {
        // Real calls into the target's actual public interface.
        target.transfer(address(this), 0);
        target.withdrawBalance();

        // An honest caller can never walk away with more ether than it
        // ever legitimately deposited into the target.
        assert(withdrawn <= deposited);
    }

    function () public payable {
        withdrawn += msg.value;
        if (!reentered) {
            reentered = true;
            // Re-enter via the cross-function path before the target has
            // a chance to zero out any state: shuffle balance via
            // transfer(), then try to withdraw again.
            target.transfer(address(this), 0);
            if (address(target).balance > 0) {
                target.withdrawBalance();
            }
            reentered = false;
        }
    }
}
