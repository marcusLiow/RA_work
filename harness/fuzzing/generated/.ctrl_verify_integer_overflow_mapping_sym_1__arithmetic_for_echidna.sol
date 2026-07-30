/*
 * @source: https://github.com/SmartContractSecurity/SWC-registry/blob/master/test_cases/integer_overflow_and_underflow/integer_overflow_mapping_sym_1.sol
 * @author: -
 * @vulnerable_at_lines: 16
 */

//Single transaction overflow

pragma solidity ^0.4.11;

library SafeMath {
    function sub(uint256 a, uint256 b) internal pure returns (uint256) {
        require(b <= a, "SafeMath: subtraction overflow");
        return a - b;
    }

    function add(uint256 a, uint256 b) internal pure returns (uint256) {
        uint256 c = a + b;
        require(c >= a, "SafeMath: addition overflow");
        return c;
    }

    function mul(uint256 a, uint256 b) internal pure returns (uint256) {
        if (a == 0) {
            return 0;
        }
        uint256 c = a * b;
        require(c / a == b, "SafeMath: multiplication overflow");
        return c;
    }
}

contract IntegerOverflowMappingSym1 {
    using SafeMath for uint256;

    mapping(uint256 => uint256) map;

    function init(uint256 k, uint256 v) public {
        // <yes> <report> ARITHMETIC
        map[k] = map[k].sub(v);
    }
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
// [pragma removed -- file already declares one]

contract MapReaderIOMS1 is IntegerOverflowMappingSym1 {
    function getMap(uint256 k) public view returns (uint256) {
        return map[k];
    }
}

contract EchidnaHarness {
    MapReaderIOMS1 public target;
    uint256 constant KEY = 42;

    constructor() public payable {
        target = new MapReaderIOMS1();

        // Precondition: map[KEY] starts at default 0.
        uint256 before = target.getMap(KEY);
        require(before == 0, "SETUP: key not fresh");

        // Trigger the underflow directly: 0 - 1 wraps to 2**256 - 1.
        target.init(KEY, 1);

        uint256 afterVal = target.getMap(KEY);
        // Prove the exploit precondition actually holds: subtraction underflowed.
        require(afterVal == uint256(0) - 1, "SETUP: underflow did not occur");
        require(afterVal > before, "SETUP: no wraparound observed");
    }

    function attack(uint256 v) public {
        uint256 k = KEY;
        uint256 before = target.getMap(k);

        target.init(k, v);

        uint256 afterVal = target.getMap(k);

        // If v > before, a SAFE implementation would revert (no state change
        // or a bounds-checked failure). Because there's no SafeMath check,
        // the subtraction silently wraps around, producing a value LARGER
        // than `before` when v > before. This must never happen if the
        // arithmetic is safe.
        if (v > before) {
            assert(afterVal <= before);
        } else {
            assert(afterVal == before - v);
        }
    }

    // Explicit boundary-driving entry points, so the fuzzer doesn't need to
    // randomly stumble onto the wrap values.
    function attackBoundaryHuge() public {
        uint256 HUGE = 2**255;
        attack(HUGE);
    }

    function attackBoundaryMax() public {
        uint256 MAX = uint256(0) - 1;
        attack(MAX);
    }

    function attackBoundaryHalf() public {
        uint256 HALF = (uint256(0) - 1) / 2 + 1;
        attack(HALF);
    }
}
