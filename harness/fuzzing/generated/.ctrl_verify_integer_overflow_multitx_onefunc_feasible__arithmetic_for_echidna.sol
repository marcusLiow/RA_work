/*
 * @source: https://github.com/ConsenSys/evm-analyzer-benchmark-suite
 * @author: Suhabe Bugrara
 * @vulnerable_at_lines: 22
 */

//Multi-transactional, single function
//Arithmetic instruction reachable

pragma solidity ^0.4.23;

contract IntegerOverflowMultiTxOneFuncFeasible {
    uint256 private initialized = 0;
    uint256 public count = 1;

    function run(uint256 input) public {
        if (initialized == 0) {
            initialized = 1;
            return;
        }
        // <yes> <report> ARITHMETIC
        require(input <= count, "SafeMath: subtraction overflow");
        count = sub(count, input);
    }

    function sub(uint256 a, uint256 b) internal pure returns (uint256) {
        require(b <= a, "SafeMath: subtraction overflow");
        uint256 c = a - b;
        return c;
    }
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
// [pragma removed -- file already declares one]

contract EchidnaHarness {
    IntegerOverflowMultiTxOneFuncFeasible public target;

    constructor() public payable {
        target = new IntegerOverflowMultiTxOneFuncFeasible();
        // first call only sets `initialized = 1` and returns (no arithmetic yet)
        target.run(0);
        require(target.count() == 1, "SETUP: count changed on init call");
    }

    function attack(uint256 v) public {
        // drive the boundary explicitly: subtracting anything > count (1) underflows
        uint256 before = target.count();
        uint256 input = v == 0 ? (uint256(0) - 1) : v; // default to MAX if fuzzer gives 0
        target.run(input);
        uint256 after_ = target.count();
        // if input > before, a correct (checked) subtraction would revert;
        // here it silently wraps, so after_ must be huge (>> before) if overflow occurred
        if (input > before) {
            assert(after_ <= before);
        }
    }

    function attackBoundary() public {
        // explicit boundary seeds to force wraparound of `count -= input`
        uint256 before = target.count();
        uint256 HUGE = 2**255;
        target.run(HUGE);
        uint256 after_ = target.count();
        assert(after_ <= before);
    }
}
