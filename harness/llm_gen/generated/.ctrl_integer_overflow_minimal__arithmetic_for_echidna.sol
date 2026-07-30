pragma solidity ^0.4.19;

contract IntegerOverflowMinimal {
    uint public count = 1;

    function run(uint256 input) public {
        require(input <= count, "Underflow protection");
        count -= input;
    }
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
pragma solidity ^0.4.19;

contract Deployer { 
    IntegerOverflowMinimal public t; 
    constructor() public { 
        t = new IntegerOverflowMinimal(); 
    } 
}

contract EchidnaHarness {
    IntegerOverflowMinimal public t;
    constructor() public payable { 
        t = (new Deployer()).t(); 
    }
    function attack(uint256 amt) public {
        if (amt == 0) return;
        uint256 initialCount = t.count();
        t.run(amt);
        uint256 newCount = t.count();
        assert(newCount <= initialCount);  // ensure no underflow occurred
    }
}
