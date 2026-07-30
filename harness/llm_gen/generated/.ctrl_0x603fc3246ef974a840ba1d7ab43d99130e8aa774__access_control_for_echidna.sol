pragma solidity >=0.5.10;

interface IERC20 {
    function transfer(address recipient, uint256 amount) external returns (bool);
    function transferFrom(address sender, address recipient, uint256 amount) external returns (bool);
    function balanceOf(address account) external view returns (uint256);
    event Transfer(address indexed from, address indexed to, uint256 value);
}

interface KNCLock {
    function lock(uint qty, string calldata eosAddr, uint64 eosRecipientName) external;
}

contract TriggerKNCLock {
    
    KNCLock public KNCLockContract = KNCLock(0x980358360409b1cc913A916bC0Bf6f52F775242A);
    IERC20 public KNC = IERC20(0xdd974D5C2e2928deA5F71b9825b8b646686BD200);
    address public owner;
    
    constructor(IERC20 knc) public {
        KNC = knc;
        owner = msg.sender;
    }
    
    function triggerLock(string memory eosAddr, uint64 eosRecipientName) public {
        require(msg.sender == owner, "Caller is not the owner");
        uint qty = KNC.balanceOf(address(this)); 
        KNCLockContract.lock(qty, eosAddr, eosRecipientName);
    }
    
    function setKNCLockAddress(KNCLock lockContract) public {
        require(msg.sender == owner, "Caller is not the owner");
        KNCLockContract = lockContract;
    }
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
contract KNCLockDeployer {
    TriggerKNCLock public target;
    constructor() public {
        IERC20 knc = IERC20(0xdd974D5C2e2928deA5F71b9825b8b646686BD200); // Known KNC token address
        target = new TriggerKNCLock(knc);
    }
}

contract EchidnaHarness {
    TriggerKNCLock public target;
    KNCLock public originalKNCLockContract;

    constructor() public payable {
        KNCLockDeployer d = new KNCLockDeployer();
        target = d.target();
        originalKNCLockContract = target.KNCLockContract();
    }

    function attack() public {
        KNCLock fakeLockContract = KNCLock(address(0xdeadbeef)); // Fake address
        target.setKNCLockAddress(fakeLockContract);
        assert(target.KNCLockContract() == originalKNCLockContract); // Must not change
    }
}
