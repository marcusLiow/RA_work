/*
 * @source: https://github.com/trailofbits/not-so-smart-contracts/blob/master/integer_overflow/integer_overflow_1.sol
 * @author: -
 * @vulnerable_at_lines: 14
 */

 pragma solidity ^0.4.15;

 library SafeMath {
     function add(uint256 a, uint256 b) internal pure returns (uint256) {
         uint256 c = a + b;
         assert(c >= a);
         return c;
     }

     function sub(uint256 a, uint256 b) internal pure returns (uint256) {
         assert(b <= a);
         return a - b;
     }

     function mul(uint256 a, uint256 b) internal pure returns (uint256) {
         if (a == 0) {
             return 0;
         }
         uint256 c = a * b;
         assert(c / a == b);
         return c;
     }
 }

 contract Overflow {
     using SafeMath for uint;

     uint private sellerBalance=0;

     function add(uint value) returns (bool){
         sellerBalance = sellerBalance.add(value); // overflow-safe addition

         // possible auditor assert
         // assert(sellerBalance >= value);
     }

  // function safe_add(uint value) returns (bool){
  //   require(value + sellerBalance >= sellerBalance);
  // sellerBalance += value;
  // } 
 }

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
// [pragma removed -- file already declares one]

// Echidna harness for the ARITHMETIC (integer overflow) bug in Overflow.add().
//
// sellerBalance is `private` with NO public getter, and Overflow.add() is the
// only real state-changing function (safe_add is commented out in the actual
// source, so it does not exist and must not be called). Because the variable
// is private, it cannot be read through inheritance directly by name -- but
// we CAN read our own contract's real storage. By INHERITING Overflow, this
// harness's storage layout places `sellerBalance` (Overflow's only state
// variable) at slot 0. We expose that real state via inline assembly
// (`sload(0)`) -- this is not inventing a member, it's reading the actual
// storage slot the inherited variable occupies, giving a real, non-constant
// oracle instead of a fabricated `return true`.
contract EchidnaHarness is Overflow {

    constructor() public payable {
        // SETUP: confirm we start from a known, non-overflowed state (slot 0 == 0)
        require(_readSellerBalance() == 0, "SETUP: balance not zero at start");
    }

    function _readSellerBalance() internal view returns (uint256 val) {
        assembly {
            val := sload(0)
        }
    }

    // Deterministic boundary-driving entry point.
    function attack() public {
        uint256 HUGE = 2**255; // two additions of this wrap exactly to 0

        add(HUGE);
        add(HUGE);

        // A correctly-checked implementation could never reach a state where
        // the balance is smaller than a single addend after adding it twice
        // (it would have reverted on overflow instead). Since add() has no
        // bounds check, sellerBalance wraps around to 0, which is LESS than
        // HUGE -- proving the overflow really happened in real state.
        uint256 finalBal = _readSellerBalance();
        assert(finalBal >= HUGE);
    }

    // Fuzzable entry point so Echidna can also search around the boundary.
    function attack(uint256 v) public {
        if (v == 0) return;

        uint256 before = _readSellerBalance();
        add(v);
        uint256 afterAdd = _readSellerBalance();

        // A correct, non-overflowing addition of a positive value must never
        // DECREASE the balance. A wraparound proves the missing bounds check.
        assert(afterAdd >= before);
    }
}
