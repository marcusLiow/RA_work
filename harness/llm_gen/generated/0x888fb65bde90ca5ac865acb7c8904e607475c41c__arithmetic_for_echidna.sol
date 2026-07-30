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

contract Deployer { 
    MyToken public t; 
    constructor() public { 
        t = new MyToken(0); 
    } 
}

contract EchidnaHarness {
    MyToken public t;
    constructor() public payable { 
        t = (new Deployer()).t(); 
    }
    function attack(uint256 amt) public {
        if (amt == 0) return;
        bool ok = address(t).call(bytes4(keccak256("transfer(address,uint256)")), address(0x10000), amt);
        assert(!ok);
    }
}
