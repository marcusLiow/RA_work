/*
 * @source: https://github.com/sigp/solidity-security-blog
 * @author: Suhabe Bugrara
 * @vulnerable_at_lines: 20,27
 */

 pragma solidity ^0.4.18;
 
 contract Lotto {

     bool public payedOut = false;
     address public winner;
     uint public winAmount;

     // ... extra functionality here

     function sendToWinner() public {
         require(!payedOut);
         // <yes> <report> UNCHECKED_LL_CALLS
         winner.send(winAmount);
         payedOut = true;
     }

     function withdrawLeftOver() public {
         require(payedOut);
         // <yes> <report> UNCHECKED_LL_CALLS
         msg.sender.send(this.balance);
     }
 }

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
pragma solidity ^0.4.18;

contract Rejector { function () public payable { revert(); } }

contract EchidnaHarness {
    Lotto public lotto;
    Rejector public rejector;

    constructor() public payable {
        lotto = new Lotto();
        rejector = new Rejector();
        address(lotto).transfer(2 ether); // Fund the Lotto contract
    }

    function attack() public {
        // Directly set the address of the Rejector as the winner
        (bool success,) = address(lotto).call(abi.encodeWithSignature("sendToWinner()"));
        if (success) {
            lotto.sendToWinner(); // Attempt to send to Rejector, which reverts
        }
        assert(!lotto.payedOut()); // Assert that payedOut should not be true
    }
}
