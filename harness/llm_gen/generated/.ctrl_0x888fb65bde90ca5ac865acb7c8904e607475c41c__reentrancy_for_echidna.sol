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

contract EchidnaHarness {
    MyToken public token;
    uint256 public initialSupply = 1000;
    uint256 public attackerBalance;

    constructor() public payable {
        token = new MyToken(initialSupply);
        token.transfer(address(this), 100);  // attacker receives 100 tokens
        attackerBalance = 100;
    }

    function attack() public {
        token.transfer(address(this), 1);
        // Ensure the attacker cannot transfer more than its balance
        assert(token.balanceOf(address(this)) <= attackerBalance);
    }

    function() public payable {}
}
