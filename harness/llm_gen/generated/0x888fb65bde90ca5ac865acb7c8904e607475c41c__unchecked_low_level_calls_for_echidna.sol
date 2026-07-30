pragma solidity ^0.4.20;
contract MyToken {
    mapping (address => uint256) public balanceOf;
    function MyToken(
        uint256 initialSupply
        ) public {
        balanceOf[msg.sender] = initialSupply;               
    }
    function transfer(address _to, uint256 _value) public {
        require(balanceOf[msg.sender] >= _value);            
        require(balanceOf[_to] + _value >= balanceOf[_to]);  
        balanceOf[msg.sender] -= _value;                     
        balanceOf[_to] += _value;                            
    }
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
pragma solidity ^0.4.20;

contract Rejector {
    function () public payable { revert(); }
}

contract EchidnaHarness {
    MyToken public token;
    Rejector public rejector;

    constructor() public payable {
        token = new MyToken(1000);
        rejector = new Rejector();
    }

    function attack(uint256 amt) public {
        if (amt == 0 || amt > 1000) return;
        token.transfer(address(rejector), amt);  // attempt to transfer to rejector
        assert(token.balanceOf(address(rejector)) == 0);  // ensure no tokens are credited
    }
}
