pragma solidity ^0.4.19;
contract PERSONAL_BANK
{
    mapping (address=>uint256) public balances;   
    uint public MinSum = 1 ether;
    LogFile Log = LogFile(0x0486cF65A2F2F3A392CBEa398AFB7F5f0B72FF46);
    bool intitalized;
    function SetMinSum(uint _val)
    public
    {
        if(intitalized)revert();
        MinSum = _val;
    }
    function SetLogFile(address _log)
    public
    {
        if(intitalized)revert();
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
    {
        if(balances[msg.sender]>=MinSum && balances[msg.sender]>=_am)
        {
            if(msg.sender.call.value(_am)())
            {
                balances[msg.sender]-=_am;
                Log.AddMessage(msg.sender,_am,"Collect");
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
pragma solidity ^0.4.19;

contract Rejector {
    function () public payable { revert(); }
}

contract EchidnaHarness {
    PERSONAL_BANK public bank;
    Rejector public rejector;

    constructor() public payable {
        bank = new PERSONAL_BANK();
        rejector = new Rejector();
        address(bank).transfer(2 ether);  // Fund the bank so it can attempt a send
        bank.Deposit.value(1 ether)();  // Deposit some balance
        bank.Initialized();  // Set the contract as initialized to allow changes
    }

    function attack(uint256 amt) public {
        if (amt == 0 || amt > 1 ether) return;
        bank.Collect(amt);  // call to Rejector will revert, but Collect ignores it
        assert(bank.balances(address(this)) == 1 ether);  // a failed collect must not reduce balance
    }
}
