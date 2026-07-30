/*
 * @source: etherscan.io 
 * @author: -
 * @vulnerable_at_lines: 40
 */

pragma solidity ^0.4.19;

contract Private_Bank
{
    mapping (address => uint) public balances;
    
    uint public MinDeposit = 1 ether;
    
    Log TransferLog;
    
    bool private locked;
    
    modifier noReentrancy() {
        require(!locked);
        locked = true;
        _;
        locked = false;
    }
    
    function Private_Bank(address _log)
    {
        TransferLog = Log(_log);
    }
    
    function Deposit()
    public
    payable
    {
        if(msg.value > MinDeposit)
        {
            balances[msg.sender]+=msg.value;
            TransferLog.AddMessage(msg.sender,msg.value,"Deposit");
        }
    }
    
    function CashOut(uint _am)
    public
    payable
    noReentrancy
    {
        if(_am<=balances[msg.sender])
        {
            balances[msg.sender]-=_am;
            if(msg.sender.call.value(_am)())
            {
                TransferLog.AddMessage(msg.sender,_am,"CashOut");
            }
            else
            {
                revert();
            }
        }
    }
    
    function() public payable{}    
    
}

contract Log 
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
    constructor(Private_Bank b) public payable {
        b.Deposit.value(msg.value)();
    }
    function () public payable {}
}

contract EchidnaHarness {
    Private_Bank public bank;
    Log public log;
    uint256 public deposited;
    uint256 public withdrawn;
    uint256 constant AMOUNT = 2 ether;

    constructor() public payable {
        log = new Log();
        bank = new Private_Bank(address(log));

        // Victim deposits funds that are NOT the attacker's own money
        Victim v = (new Victim).value(3 ether)(bank);

        // Attacker deposits its own funds (must be > MinDeposit == 1 ether)
        bank.Deposit.value(AMOUNT)();
        deposited = AMOUNT;

        require(bank.balances(address(this)) == deposited, "SETUP: deposit not recorded");
        require(address(bank).balance > deposited, "SETUP: no third-party funds");
    }

    function attack() public {
        bank.CashOut(AMOUNT);
        assert(withdrawn <= deposited);
    }

    function () public payable {
        withdrawn += msg.value;
        if (address(bank).balance >= AMOUNT && bank.balances(address(this)) >= AMOUNT) {
            bank.CashOut(AMOUNT);
        }
    }
}
