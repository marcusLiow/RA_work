/*
 * @source: https://consensys.github.io/smart-contract-best-practices/known_attacks/#front-running-aka-transaction-ordering-dependence
 * @author: consensys
 * @vulnerable_at_lines: 18
 */

pragma solidity ^0.4.0;

contract IntegerOverflowAdd {
    mapping (address => uint256) public balanceOf;

    // INSECURE
    function transfer(address _to, uint256 _value) public{
        /* Check if sender has balance */
        require(balanceOf[msg.sender] >= _value);
        balanceOf[msg.sender] -= _value;
        // <yes> <report> ARITHMETIC
        balanceOf[_to] += _value;
}

}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
// [pragma removed -- file already declares one]

contract Deployer {
    IntegerOverflowAdd public t;
    constructor() public { t = new IntegerOverflowAdd(); }
}

contract EchidnaHarness {
    IntegerOverflowAdd public target;
    address public victim = address(0xBEEF);

    constructor() public payable {
        target = (new Deployer()).t();
        // Precondition: the harness (attacker) starts with a ZERO balance on the
        // target -- there is no faucet/deposit entry point in this contract, so
        // the only way to legitimately have a nonzero balance is to already have
        // received one via transfer(), which nobody has done yet.
        require(target.balanceOf(address(this)) == 0, "SETUP: harness already has balance");
        require(target.balanceOf(victim) == 0, "SETUP: victim already has balance");
    }

    // Fuzzable entry point.
    function attack(uint256 value) public {
        _tryTransfer(value);
    }

    // Explicit boundary-driving entry point (per guidance): push values that
    // would overflow balanceOf[_to] += _value if the recipient already held a
    // large balance.
    function attackBoundary() public {
        uint256 HUGE = 2**255;
        uint256 MAX = uint256(0) - 1;
        _tryTransfer(HUGE);
        _tryTransfer(MAX);
        _tryTransfer(MAX / 2 + 1);
    }

    function _tryTransfer(uint256 value) internal {
        uint256 senderBefore = target.balanceOf(address(this));
        uint256 recipientBefore = target.balanceOf(victim);

        // Use a low-level call so a revert from the require() inside transfer()
        // does not abort this whole fuzz call -- we want to observe both the
        // success/failure AND the resulting state.
        bool success = address(target).call(
            bytes4(keccak256("transfer(address,uint256)")),
            victim,
            value
        );

        if (success) {
            uint256 senderAfter = target.balanceOf(address(this));
            uint256 recipientAfter = target.balanceOf(victim);

            // Invariant #1: transfer() only ever succeeds if the sender truly
            // had enough balance beforehand (per its own require check).
            // Since our sender's real balance is (and can only be) 0 here, a
            // successful nonzero-value transfer can only mean the require was
            // bypassed by an underflow/overflow trick.
            assert(value == 0 || senderBefore >= value);

            // Invariant #2: the recipient's balance must increase by exactly
            // `value` and never wrap around (which would show recipientAfter
            // smaller than recipientBefore even though value > 0). A wraparound
            // is the signature of the balanceOf[_to] += _value overflow bug.
            assert(value == 0 || recipientAfter >= recipientBefore);
            assert(recipientAfter == recipientBefore + value);
        }
    }
}
