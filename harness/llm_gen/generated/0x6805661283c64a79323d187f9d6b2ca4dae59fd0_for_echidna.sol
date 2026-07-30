pragma solidity ^0.4.19;

contract SPRING_BOARD_1_ETH   
{
    address owner = msg.sender;
    
    function() public payable {}
    
    function Jump()
    public
    payable
    {
        if(msg.value > 1 ether)
        {
            msg.sender.call.value(this.balance);
        }
    }
    
    function Kill()
    public
    payable
    {
        if(msg.sender==owner)
        {
            selfdestruct(owner);
        }
    }
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
contract OwnerDeployer {
    SPRING_BOARD_1_ETH public target;
    constructor() public {
        target = new SPRING_BOARD_1_ETH();
    }
}

contract EchidnaHarness {
    SPRING_BOARD_1_ETH public target;
    address public originalOwner;

    constructor() public payable {
        OwnerDeployer d = new OwnerDeployer();
        target = d.target();
        originalOwner = address(d);
    }

    function attack() public {
        target.Kill();  // unprivileged caller tries to selfdestruct the contract
        assert(address(target).balance > 0);  // contract must not be self-destructed
    }
}
