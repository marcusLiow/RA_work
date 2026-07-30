/*
 * @source: https://github.com/seresistvanandras/EthBench/blob/master/Benchmark/Simple/reentrant.sol
 * @author: -
 * @vulnerable_at_lines: 21
 */

pragma solidity ^0.4.0;
contract EtherBank{
    mapping (address => uint) userBalances;
    function getBalance(address user) constant returns(uint) {  
		return userBalances[user];
	}

	function addToBalance() {  
		userBalances[msg.sender] += msg.value;
	}

	function withdrawBalance() {  
		uint amountToWithdraw = userBalances[msg.sender];
        // <yes> <report> REENTRANCY
		if (!(msg.sender.call.value(amountToWithdraw)())) { throw; }
		userBalances[msg.sender] = 0;
	}    
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
contract EtherBankDeployer {
    EtherBank public target;
    constructor() public { target = new EtherBank(); }
}

contract EchidnaHarness {
    EtherBank public target;

    constructor() public payable {
        EtherBankDeployer d = new EtherBankDeployer();
        target = d.target();
    }

    function attack() public {
        target.withdrawBalance();
        assert(target.getBalance(address(this)) == 0);
    }

    function() public payable {
        if (address(target).balance >= msg.value) {
            target.withdrawBalance();
        }
    }
}
