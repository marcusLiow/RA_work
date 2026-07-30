/*
 * @source: http://blockchain.unica.it/projects/ethereum-survey/attacks.html#simpledao
 * @author: -
 * @vulnerable_at_lines: 19
 */

pragma solidity ^0.4.2;

contract SimpleDAO {
  mapping (address => uint) public credit;

  function donate(address to) payable {
    credit[to] += msg.value;
  }

  function withdraw(uint amount) {
    if (credit[msg.sender]>= amount) {
      // <yes> <report> REENTRANCY
      bool res = msg.sender.call.value(amount)();
      credit[msg.sender]-=amount;
    }
  }

  function queryCredit(address to) returns (uint){
    return credit[to];
  }
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
contract SimpleDAODeployer {
    SimpleDAO public target;
    constructor() public {
        target = new SimpleDAO();
    }
}

contract EchidnaHarness {
    SimpleDAO public target;

    constructor() public payable {
        SimpleDAODeployer d = new SimpleDAODeployer();
        target = d.target();
    }

    function attack() public {
        target.withdraw(1 ether);  // Attempt to withdraw without donating
        assert(target.queryCredit(address(this)) == 0);  // Ensure no unauthorized credit
    }
}
