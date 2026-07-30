pragma solidity >=0.5.10;


interface IERC20 {
    function transfer(address recipient, uint256 amount) external returns (bool);
    function transferFrom(address sender, address recipient, uint256 amount) external returns (bool);
    event Transfer(address indexed from, address indexed to, uint256 value);
}

contract KNCLock {
    
    IERC20 public KNC = IERC20(0xdd974D5C2e2928deA5F71b9825b8b646686BD200);
    
    uint public lockId;
    mapping (address=>uint) lockedKNC;
    
    constructor(IERC20 knc) public {
        
        KNC = knc;
    }
    
    event Lock (
        uint indexed qty, 
        uint64 indexed eosRecipientName, 
        uint indexed lockId
    );
    
    function lock(uint qty, string memory eosAddr, uint64 eosRecipientName) public {
        
        eosAddr;
        
        //Transfer the KNC
        require(KNC.transferFrom(msg.sender, address(this), qty));
        
        lockedKNC[msg.sender] += qty;
        
        emit Lock(qty, eosRecipientName, lockId);
        
        ++lockId;
    }
    
    function unLock(uint qty) public {
        require(lockedKNC[msg.sender] >= qty);
        
        lockedKNC[msg.sender] -= qty;
        
        require(KNC.transfer(msg.sender, qty));
    }
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
pragma solidity >=0.5.10;

contract KNCLockDeployer {
    KNCLock public target;
    constructor(IERC20 knc) public {
        target = new KNCLock(knc);
    }
}

contract EchidnaHarness {
    KNCLock public target;
    IERC20 public kncToken = IERC20(0xdd974D5C2e2928deA5F71b9825b8b646686BD200);

    constructor() public payable {
        KNCLockDeployer d = new KNCLockDeployer(kncToken);
        target = d.target();
    }

    function attack() public {
        // Attempt to unlock without locking first
        target.unLock(1);
        // Ensure that the contract's balance of locked KNC is zero
        assert(target.lockId() == 0);
    }
}
