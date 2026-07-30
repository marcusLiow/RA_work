pragma solidity 0.4.24;

contract ProofOfLove {
    
    uint public count = 0;

    event Love(string name1, string name2);

    constructor() public { }

    function prove(string name1, string name2) external {
        count += 1;
        emit Love(name1, name2);
    }

}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
pragma solidity 0.4.24;

contract ProofOfLoveDeployer {
    ProofOfLove public target;
    constructor() public {
        target = new ProofOfLove();
    }
}

contract EchidnaHarness {
    ProofOfLove public target;
    uint public initialCount;

    constructor() public payable {
        ProofOfLoveDeployer d = new ProofOfLoveDeployer();
        target = d.target();
        initialCount = target.count();
    }

    function attack() public {
        target.prove("Alice", "Bob");
        assert(target.count() == initialCount + 1); // The count should increase by 1
    }
}
