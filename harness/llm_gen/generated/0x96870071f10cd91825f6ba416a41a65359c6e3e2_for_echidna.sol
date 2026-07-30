pragma solidity 0.5.6;

contract A {
    uint256 private number;
    
    function getNumber() public view returns (uint256) {
        return number;
    }
}

contract B {
    function newA() public returns(address) {
        A newInstance = new A();
        return address(newInstance);
    }
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
pragma solidity 0.5.6;

contract ADeployer {
    B public target;
    constructor() public {
        target = new B();
    }
}

contract EchidnaHarness {
    B public target;
    constructor() public payable {
        ADeployer d = new ADeployer();
        target = d.target();  // harness is a NON-owner attacker
    }
    function attack() public {
        address newAInstance = target.newA();  // unprivileged caller tries to create a new A instance
        assert(newAInstance != address(0));    // ensure the address is valid, but this doesn't confirm a vulnerability
    }
}
