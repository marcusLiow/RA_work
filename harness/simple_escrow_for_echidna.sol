// SPDX-License-Identifier: MIT
// MANUALLY FILLED from harness/templates/reentrancy.sol.j2
// Comments tagged [FILLED] show which placeholder maps to what value.

pragma solidity ^0.8.0;
// [FILLED]  {{ PRAGMA_VERSION }}  →  ^0.8.0   (from line 2 of simple_escrow.sol)


// ===== Target contract =====
// [FILLED]  {{ TARGET_SOURCE_CODE }}  →  pasted below
// NOTE: my_contracts/simple_escrow.sol uses deprecated .call.value(x)() syntax
// to keep MANDO's pydot happy. Here we paste the MODERN .call{value: x}()
// syntax so Echidna's solc 0.8.0 can compile.
contract SimpleEscrow {
    enum State { Created, Funded, Released, Refunded, Disputed }

    address public buyer;
    address public seller;
    address public arbiter;
    uint256 public amount;
    uint256 public deadline;
    State   public state;

    event Funded(uint256 amount);
    event Released(address indexed to, uint256 amount);
    event Refunded(address indexed to, uint256 amount);
    event Disputed(address indexed by);

    modifier inState(State _expected) {
        require(state == _expected, "Wrong state");
        _;
    }

    constructor(address _seller, address _arbiter, uint256 _deadline) {
        require(_seller != address(0) && _arbiter != address(0), "Zero address");
        require(_deadline > block.timestamp, "Deadline in the past");
        buyer    = msg.sender;
        seller   = _seller;
        arbiter  = _arbiter;
        deadline = _deadline;
        state    = State.Created;
    }

    function fund() external payable inState(State.Created) {
        require(msg.sender == buyer, "Only buyer can fund");
        require(msg.value > 0, "Must send ETH");
        amount = msg.value;
        state  = State.Funded;
        emit Funded(msg.value);
    }

    function release() external inState(State.Funded) {
        require(msg.sender == buyer, "Only buyer can release");
        state = State.Released;
        (bool ok, ) = seller.call{value: amount}("");
        require(ok, "Transfer failed");
        emit Released(seller, amount);
    }

    function refund() external inState(State.Funded) {
        require(msg.sender == seller, "Only seller can refund");
        state = State.Refunded;
        (bool ok, ) = buyer.call{value: amount}("");
        require(ok, "Transfer failed");
        emit Refunded(buyer, amount);
    }

    function dispute() external inState(State.Funded) {
        require(msg.sender == buyer || msg.sender == seller, "Not a party");
        state = State.Disputed;
        emit Disputed(msg.sender);
    }

    function resolveDispute(address payable to) external inState(State.Disputed) {
        require(msg.sender == arbiter, "Only arbiter");
        require(to == buyer || to == seller, "Invalid recipient");
        state = State.Released;
        (bool ok, ) = to.call{value: amount}("");
        require(ok, "Transfer failed");
        emit Released(to, amount);
    }

    function expiredRefund() external {
        require(block.timestamp > deadline, "Not expired yet");
        require(state == State.Funded || state == State.Disputed, "Cannot refund");
        state = State.Refunded;
        (bool ok, ) = buyer.call{value: amount}("");
        require(ok, "Transfer failed");
        emit Refunded(buyer, amount);
    }

    function getBalance() external view returns (uint256) {
        return address(this).balance;
    }
}


// ===== Echidna reentrancy attacker =====
// Test contract is BOTH the buyer (so it can call release) AND the seller
// (so when release sends ETH, it calls back into us — chance for reentrancy).
contract EchidnaReentrancyTest {
    SimpleEscrow public target;
    // [FILLED]  {{ TARGET_CONTRACT_NAME }}  →  SimpleEscrow

    uint256 public totalReceived;

    uint256 public constant REWARD = 1 ether;
    // [FILLED]  {{ REWARD_AMOUNT }}  →  1 ether
    // (must be ≤ what we fund the contract with in SETUP_CALLS)

    constructor() payable {
        // [TEMPLATE BROKE HERE — manual rewrite]
        // Original template line:
        //   target = new {{ TARGET_CONTRACT_NAME }}{value: {{ INITIAL_FUNDING }}}();
        // Doesn't fit — SimpleEscrow's constructor takes 3 args and isn't payable.
        target = new SimpleEscrow(
            address(this),               // seller = us, so callbacks come back to receive()
            address(0xABCD),             // arbiter = arbitrary, doesn't matter for reentrancy
            block.timestamp + 1_000_000  // deadline far in the future
        );

        // [FILLED]  {{ SETUP_CALLS }}  →  fund the escrow
        // (constructor wasn't payable, so fund separately here)
        target.fund{value: REWARD}();
    }

    // [FILLED]  {{ VULNERABLE_FUNCTION }}  →  release   (used in 2 places below)
    // Malicious fallback — when target sends us ETH, re-enter release()
    receive() external payable {
        totalReceived += msg.value;
        if (address(target).balance >= REWARD) {
            try target.release() {} catch {}
        }
    }

    function trigger_attack() external {
        try target.release() {} catch {}
        // INVARIANT: we should never have received more than ONE payout
        assert(totalReceived <= REWARD);
    }
}


// ============================================================
// ARITHMETIC TEST — MANDO flagged 99.7% VULN
// Hypothesis: false positive. Contract uses 0.8.0 (built-in overflow checks)
// and has minimal math (just `amount = msg.value` assignment).
// ============================================================
contract EchidnaArithmeticTest {
    SimpleEscrow public target;
    uint256 public initialBalance;

    constructor() payable {
        target = new SimpleEscrow(address(this), address(0xABCD), block.timestamp + 1_000_000);
        target.fund{value: 1 ether}();
        initialBalance = address(target).balance;
    }

    // Fuzz operations and check internal consistency
    function fuzz_arithmetic() public {
        // INVARIANT: amount stored should always equal contract balance
        // (unless funds have been disbursed via release/refund/expiredRefund)
        if (target.state() == SimpleEscrow.State.Funded) {
            assert(address(target).balance == target.amount());
        }
    }
}


// ============================================================
// DENIAL OF SERVICE TEST — MANDO flagged 72.6% VULN
// Hypothesis: REAL BUG. Test contract is buyer + rejects ETH.
// If buyer can lock funds (refund() and expiredRefund() both fail forever),
// that's a real DoS.
// ============================================================
contract EchidnaDOSTest {
    SimpleEscrow public target;
    uint256 public deadline;

    constructor() payable {
        deadline = block.timestamp + 100;  // short deadline so Echidna can pass it
        target = new SimpleEscrow(
            address(0xAAAA),   // seller = different address
            address(0xABCD),   // arbiter = different address
            deadline
        );
        target.fund{value: 1 ether}();  // We are the buyer
    }

    // We reject ALL incoming ETH — simulating a buyer who can't (or won't) receive
    receive() external payable {
        revert("buyer rejects ETH");
    }

    // Echidna will randomly call this; combined with timestamp fuzzing,
    // it eventually tries expiredRefund after deadline.
    function fuzz_drainAttempt() public {
        try target.expiredRefund() {} catch {}

        // INVARIANT: past the deadline, contract should NOT still hold funds.
        // If it does, the buyer (us) is locked out → DoS confirmed.
        if (block.timestamp > deadline &&
            address(target).balance > 0 &&
            target.state() == SimpleEscrow.State.Funded) {
            assert(false);  // BUG: funds locked, no way to recover
        }
    }
}


// ============================================================
// TIME MANIPULATION TEST — MANDO flagged 98.6% VULN
// Hypothesis: false positive. Contract uses block.timestamp only for
// deadline checks. expiredRefund's require properly enforces the deadline.
// ============================================================
contract EchidnaTimeManipulationTest {
    SimpleEscrow public target;
    uint256 public deadline;

    constructor() payable {
        deadline = block.timestamp + 1_000_000;  // far future
        target = new SimpleEscrow(address(this), address(0xABCD), deadline);
        target.fund{value: 1 ether}();
    }

    receive() external payable {}

    function fuzz_expiredRefund() public {
        try target.expiredRefund() {} catch {}

        // INVARIANT: expiredRefund should NEVER succeed before deadline
        // (if state advanced to Refunded before deadline, that's a time bug)
        if (target.state() == SimpleEscrow.State.Refunded &&
            block.timestamp <= deadline) {
            assert(false);  // BUG: premature refund
        }
    }
}


// ============================================================
// UNCHECKED LOW-LEVEL CALLS TEST — MANDO flagged 68.0% VULN
// Hypothesis: false positive. Every .call.value() is followed by require(ok).
// If a call fails, the whole tx reverts → state doesn't advance.
// ============================================================
contract EchidnaUncheckedCallsTest {
    SimpleEscrow public target;
    SimpleEscrow.State public stateBefore;

    constructor() payable {
        target = new SimpleEscrow(address(this), address(0xABCD), block.timestamp + 1_000_000);
        target.fund{value: 1 ether}();
        stateBefore = target.state();
    }

    // We reject ETH → any call to us will fail
    receive() external payable {
        revert("fail");
    }

    function fuzz_release() public {
        SimpleEscrow.State preState = target.state();
        try target.release() {
            // If release succeeded, state should have advanced and we should NOT have failed
        } catch {
            // If release failed, state should be UNCHANGED
            // (proves the return value WAS checked — fail propagated)
            assert(target.state() == preState);
        }
    }
}


// ============================================================
// FRONT RUNNING — SKIPPED
// MANDO flagged 77.8% VULN, but front-running requires modeling
// mempool transaction ordering between independent senders. Echidna
// runs in a single-VM sandbox and cannot reproduce real front-running.
// See harness/templates/_skipped/front_running.md for details.
// ============================================================
