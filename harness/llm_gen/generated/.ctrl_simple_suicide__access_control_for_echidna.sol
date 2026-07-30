pragma solidity ^0.4.0;

contract SimpleSuicide {
  address owner;

  constructor() public {
    owner = msg.sender;
  }

  function sudicideAnyone() public {
    require(msg.sender == owner, "Only the owner can call this function");
    selfdestruct(msg.sender);
  }
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
pragma solidity ^0.4.0;

contract SimpleSuicideDeployer {
    SimpleSuicide public target;
    constructor() public {
        target = new SimpleSuicide();
    }
}

contract EchidnaHarness {
    SimpleSuicide public target;
    address public originalOwner;

    constructor() public payable {
        SimpleSuicideDeployer d = new SimpleSuicideDeployer();
        target = d.target();
        originalOwner = address(d);
    }

    function attack() public {
        target.sudicideAnyone();
        assert(address(target).balance > 0); // Ensure the contract is not destroyed
    }
}
