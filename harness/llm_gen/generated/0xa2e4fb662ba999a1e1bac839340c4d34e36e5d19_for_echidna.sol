// File: contracts/FlightDelayAddressResolver.sol

/*
  Copyright (c) 2015-2016 Oraclize SRL
  Copyright (c) 2016 Oraclize LTD
*/

pragma solidity ^0.4.11;


contract FlightDelayAddressResolver {

    address public addr;

    address owner;

    function FlightDelayAddressResolver() public {
        owner = msg.sender;
    }

    function changeOwner(address _owner) public {
        require(msg.sender == owner);
        owner = _owner;
    }

    function getAddress() public constant returns (address _addr) {
        return addr;
    }

    function setAddress(address _addr) public {
        require(msg.sender == owner);
        addr = _addr;
    }
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
contract OwnerDeployer {
    FlightDelayAddressResolver public target;
    constructor() public {
        target = new FlightDelayAddressResolver(); // owner = OwnerDeployer
    }
}

contract EchidnaHarness {
    FlightDelayAddressResolver public target;
    address public originalOwner;

    constructor() public payable {
        OwnerDeployer d = new OwnerDeployer();
        target = d.target(); // harness is a NON-owner attacker
        originalOwner = address(d);
    }

    function attackChangeOwner() public {
        target.changeOwner(address(this)); // unprivileged caller tries to change ownership
        // Since we can't directly access the owner, we check if the attack succeeded by trying to set the address
        bool success = address(target).call(bytes4(keccak256("setAddress(address)")), address(this));
        assert(!success); // must not succeed if the owner has not changed
    }

    function attackSetAddress() public {
        target.setAddress(address(this)); // unprivileged caller tries to set address
        assert(target.getAddress() != address(this)); // address must not be set by non-owner
    }
}
