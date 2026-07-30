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

contract Rejector { function () public payable { revert(); } }

contract EchidnaHarness {
    ProofOfLove public pol;
    Rejector public r;
    constructor() public payable {
        pol = new ProofOfLove();
        r = new Rejector();
    }
    function attack() public {
        address(pol).call.value(1 ether)();  // attempt to send ETH, should revert
        assert(pol.count() == 0);            // ensure no state change occurred
    }
}
