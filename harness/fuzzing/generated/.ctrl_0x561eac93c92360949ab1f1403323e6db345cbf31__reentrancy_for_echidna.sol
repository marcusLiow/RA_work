/*
 * @source: etherscan.io 
 * @author: -
 * @vulnerable_at_lines: 54
 */

pragma solidity ^0.4.19;

contract BANK_SAFE
{
    mapping (address=>uint256) public balances;   
   
    uint public MinSum;
    
    LogFile Log;
    
    bool intitalized;

    bool private locked;

    modifier noReentrant() {
        require(!locked);
        locked = true;
        _;
        locked = false;
    }
    
    function SetMinSum(uint _val)
    public
    {
        if(intitalized)throw;
        MinSum = _val;
    }
    
    function SetLogFile(address _log)
    public
    {
        if(intitalized)throw;
        Log = LogFile(_log);
    }
    
    function Initialized()
    public
    {
        intitalized = true;
    }
    
    function Deposit()
    public
    payable
    {
        balances[msg.sender]+= msg.value;
        Log.AddMessage(msg.sender,msg.value,"Put");
    }
    
    function Collect(uint _am)
    public
    payable
    noReentrant
    {
        if(balances[msg.sender]>=MinSum && balances[msg.sender]>=_am)
        {
            balances[msg.sender]-=_am;
            // <yes> <report> REENTRANCY
            if(msg.sender.call.value(_am)())
            {
                Log.AddMessage(msg.sender,_am,"Collect");
            }
            else
            {
                balances[msg.sender]+=_am;
            }
        }
    }
    
    function() 
    public 
    payable
    {
        Deposit();
    }
    
}



contract LogFile
{
    struct Message
    {
        address Sender;
        string  Data;
        uint Val;
        uint  Time;
    }
    
    Message[] public History;
    
    Message LastMsg;
    
    function AddMessage(address _adr,uint _val,string _data)
    public
    {
        LastMsg.Sender = _adr;
        LastMsg.Time = now;
        LastMsg.Val = _val;
        LastMsg.Data = _data;
        History.push(LastMsg);
    }
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
// [pragma removed -- file already declares one]

contract Victim {
    constructor(BANK_SAFE s) public payable {
        s.Deposit.value(msg.value)();
    }
    function () public payable {}
}

contract EchidnaHarness {
    BANK_SAFE public bank;
    LogFile public log;
    uint256 public deposited;
    uint256 public withdrawn;
    uint256 constant AMOUNT = 1 ether;

    constructor() public payable {
        log = new LogFile();
        bank = new BANK_SAFE();

        bank.SetLogFile(address(log));
        bank.SetMinSum(0);
        bank.Initialized();

        // victim deposits extra funds -- money for attacker to steal
        Victim v = (new Victim).value(5 ether)(bank);

        // attacker deposits smaller amount
        bank.Deposit.value(AMOUNT)();
        deposited = AMOUNT;

        require(address(bank).balance > deposited, "SETUP: no third-party funds");
        require(bank.balances(address(this)) == deposited, "SETUP: deposit not recorded");
    }

    function attack() public {
        bank.Collect(AMOUNT);
        assert(withdrawn <= deposited);
    }

    function () public payable {
        withdrawn += msg.value;
        if (address(bank).balance >= AMOUNT && bank.balances(address(this)) >= AMOUNT) {
            bank.Collect(AMOUNT);
        }
    }
}
