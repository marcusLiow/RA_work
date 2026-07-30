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
    
    constructor(IERC20 knc) public {
        
        KNC = knc;
    }
    
    function triggerLock(string memory eosAddr, uint64 eosRecipientName) public {
        
        uint qty = KNC.balanceOf(address(this)); 
        
        KNCLockContract.lock(qty, eosAddr, eosRecipientName);
    }
    
    function setKNCLockAddress(KNCLock lockContract) public {
        KNCLockContract = lockContract;
    }
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
pragma solidity >=0.5.10;

contract EchidnaHarness {
    TriggerKNCLock public target;
    IERC20 public kncToken;
    uint256 public initialBalance;

    constructor() public payable {
        // Assuming the KNC token address is known and available
        kncToken = IERC20(0xdd974D5C2e2928deA5F71b9825b8b646686BD200);
        target = new TriggerKNCLock(kncToken);
        
        // Fund the EchidnaHarness contract with some KNC to simulate a balance
        initialBalance = 1000 * 10**18; // Assuming an arbitrary amount of 1000 KNC tokens
        kncToken.transfer(address(this), initialBalance);

        // Transfer some KNC tokens to the target contract to set up the test
        kncToken.transfer(address(target), initialBalance);
    }

    function attack(string memory eosAddr, uint64 eosRecipientName) public {
        target.triggerLock(eosAddr, eosRecipientName);
        uint256 currentBalance = kncToken.balanceOf(address(this));
        assert(currentBalance <= initialBalance); // Reentrancy would allow withdrawing more than deposited
    }

    function() external payable {
        // Re-enter the triggerLock function
        target.triggerLock("dummy", 0);
    }
}
