pragma solidity ^0.4.24;

contract Map {
    address public owner;
    uint256[] map;

    constructor() public {
        owner = msg.sender;
    }

    function set(uint256 key, uint256 value) public {
        require(msg.sender == owner);
        if (map.length <= key) {
            map.length = key + 1;
        }
        map[key] = value;
    }

    function get(uint256 key) public view returns (uint256) {
        return map[key];
    }

    function withdraw() public {
        require(msg.sender == owner);
        msg.sender.transfer(address(this).balance);
    }
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
contract MapDeployer {
    Map public target;
    constructor() public { target = new Map(); }   // owner = MapDeployer
}

contract EchidnaHarness {
    Map public target;
    constructor() public payable {
        MapDeployer d = new MapDeployer();
        target = d.target();                 // harness is a NON-owner attacker
    }
    function attack() public {
        target.set(0, 1);                    // unprivileged caller tries to set a value
        assert(target.get(0) == 0);          // must not be able to set the value
    }
}
