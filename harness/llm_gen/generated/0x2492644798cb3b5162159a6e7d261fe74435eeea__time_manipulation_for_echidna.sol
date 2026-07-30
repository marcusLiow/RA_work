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
pragma solidity 0.4.25;

contract EchidnaHarness {
    ProofOfLove public target;
    constructor() public payable { target = new ProofOfLove(); }
    function attack() public {
        target.prove("Alice", "Bob");
        assert(target.count() == 0);  // This assertion will always fail since count is incremented in prove()
    }
}
