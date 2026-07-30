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
contract TokenDeployer {
    MyToken public target;
    constructor(uint256 initialSupply) public {
        target = new MyToken(initialSupply);
    }
}

contract EchidnaHarness {
    MyToken public target;
    address public originalOwner;

    constructor() public payable {
        TokenDeployer d = new TokenDeployer(1000);
        target = d.target();
        originalOwner = address(d);
    }

    function attack() public {
        target.transfer(address(this), 100);
        assert(target.balanceOf(address(this)) == 0);  // must not receive tokens
    }
}
