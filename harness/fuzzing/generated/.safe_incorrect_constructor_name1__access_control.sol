pragma solidity ^0.4.24;

contract Missing{
    address private owner;

    modifier onlyowner {
        require(msg.sender==owner);
        _;
    }

    // The name of the constructor should be Missing
    // Access control added: only allow this to be called once, by setting owner
    // or by the current owner, preventing unauthorized re-initialization
    function IamMissing()
        public
    {
        require(owner == address(0) || msg.sender == owner);
        owner = msg.sender;
    }

    function () payable {}

    function withdraw()
        public
        onlyowner
    {
       owner.transfer(this.balance);
    }
}