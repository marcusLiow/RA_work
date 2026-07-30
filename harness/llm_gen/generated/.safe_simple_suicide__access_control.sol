pragma solidity ^0.4.0;

contract SimpleSuicide {
  address owner;

  constructor() public {
    owner = msg.sender;
  }

  function sudicideAnyone() public {
    require(msg.sender == owner, "Only the owner can call this function");
    selfdestruct(msg.sender);
  }
}