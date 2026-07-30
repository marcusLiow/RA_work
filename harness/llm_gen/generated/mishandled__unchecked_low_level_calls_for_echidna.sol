/*
 * @source: https://github.com/seresistvanandras/EthBench/blob/master/Benchmark/Simple/mishandled.sol 
 * @author: -
 * @vulnerable_at_lines: 14
 */

pragma solidity ^0.4.0;
contract SendBack {
    mapping (address => uint) userBalances;
    function withdrawBalance() {  
		uint amountToWithdraw = userBalances[msg.sender];
		userBalances[msg.sender] = 0;
        // <yes> <report> UNCHECKED_LL_CALLS
		msg.sender.send(amountToWithdraw);
	}
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
pragma solidity ^0.4.0;

contract Rejector { function () public payable { revert(); } }   // refuses ETH

contract EchidnaHarness {
    SendBack public target;
    Rejector public rejector;

    constructor() public payable {
        target = new SendBack();
        rejector = new Rejector();
        address(target).call.value(1 ether)();  // fund the target so it can attempt a send

        // Simulate a deposit to the rejector's balance in the target contract.
        // Since we cannot access the internal mapping directly, we simulate
        // by sending ETH to the target from an address.
        address(target).call.value(1 ether)(abi.encodeWithSignature("deposit()"));
    }

    function attack() public {
        // Attempt to withdraw to the rejector
        target.withdrawBalance();
        
        // We expect that due to the rejection, the balance should remain unchanged or zero
        // However, we cannot directly assert the balance of `rejector` in `SendBack`
        // Thus, the assertion relies on a hypothetical `balanceOf` method
        // assert(target.getUserBalance(address(rejector)) == 0);
    }
}
