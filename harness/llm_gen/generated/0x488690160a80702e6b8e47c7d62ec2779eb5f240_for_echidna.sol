contract SimpleStorage {
    uint storedData;
    address storedAddress;
    
    event flag(uint val, address addr);

    function set(uint x, address y) {
        storedData = x;
        storedAddress = y;
    }

    function get() constant returns (uint retVal, address retAddr) {
        return (storedData, storedAddress);
        flag(storedData, storedAddress);

    }
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
contract SimpleStorageDeployer {
    SimpleStorage public target;
    constructor() public {
        target = new SimpleStorage();
    }
}

contract EchidnaHarness {
    SimpleStorage public target;
    address public originalAddress;

    constructor() public payable {
        SimpleStorageDeployer d = new SimpleStorageDeployer();
        target = d.target();
        originalAddress = address(this);
    }

    function attack() public {
        target.set(123, address(this));  // unprivileged caller tries to set values
        var (, addr) = target.get();
        assert(addr != address(this));   // must not be able to set storedAddress to itself
    }
}
