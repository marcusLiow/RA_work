pragma solidity ^0.4.18;
contract EtherealFoundationOwned {
	address private Owner;
    
	function IsOwner(address addr) view public returns(bool)
	{
	    return Owner == addr;
	}
	
	function TransferOwner(address newOwner) public onlyOwner
	{
	    Owner = newOwner;
	}
	
	function EtherealFoundationOwned() public
	{
	    Owner = msg.sender;
	}
	
	function Terminate() public onlyOwner
	{
	    selfdestruct(Owner);
	}
	
	modifier onlyOwner(){
        require(msg.sender == Owner);
        _;
    }
}

contract EtherealTipJar  is EtherealFoundationOwned{
    string public constant CONTRACT_NAME = "EtherealTipJar";
    string public constant CONTRACT_VERSION = "A";
    string public constant QUOTE = "'The universe never did make sense; I suspect it was built on government contract.' -Robert A. Heinlein";
    
    
    event RecievedTip(address indexed from, uint256 value);
	function () payable public {
		RecievedTip(msg.sender, msg.value);		
	}
	
	event TransferedEth(address indexed to, uint256 value);
	function TransferEth(address to, uint256 value) public onlyOwner{
	    require(this.balance >= value);
	    
        if(value > 0)
		{
			to.transfer(value);
			TransferedEth(to, value);
		}   
	}
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
contract OwnerDeployer {
    EtherealTipJar public target;
    constructor() public {
        target = new EtherealTipJar();  // Owner = OwnerDeployer
    }
}

contract EchidnaHarness {
    EtherealTipJar public target;
    address public originalOwner;

    constructor() public payable {
        OwnerDeployer d = new OwnerDeployer();
        target = d.target();  // harness is a NON-owner attacker
        originalOwner = address(d);
    }

    function attack() public {
        target.TransferOwner(address(this));  // unprivileged caller tries to gain ownership
        assert(target.IsOwner(address(this)) == false);  // must stay a non-owner
    }
}
