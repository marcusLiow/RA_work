/*
 * @source: https://github.com/trailofbits/not-so-smart-contracts/blob/master/unprotected_function/Unprotected.sol
 * @author: -
 * @vulnerable_at_lines: 25
 */

 pragma solidity ^0.4.15;

 contract Unprotected{
     address private owner;

     modifier onlyowner {
         require(msg.sender==owner);
         _;
     }

     function Unprotected()
         public
     {
         owner = msg.sender;
     }

     // This function should be protected
     // <yes> <report> ACCESS_CONTROL
     function changeOwner(address _newOwner)
         public
     {
        owner = _newOwner;
     }

    /*
    function changeOwner_fixed(address _newOwner)
         public
         onlyowner
     {
        owner = _newOwner;
     }
     */
 }

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
// [pragma removed -- file already declares one]

contract OwnerDeployer {
    Unprotected public target;
    constructor() public {
        target = new Unprotected();   // OwnerDeployer becomes the legitimate owner
    }
}

contract EchidnaHarness {
    Unprotected public target;

    constructor() public payable {
        OwnerDeployer d = new OwnerDeployer();
        target = d.target();          // harness is NOT the owner

        // Precondition: harness must NOT already be able to invoke the
        // onlyowner-protected function (i.e. it must not be owner yet).
        bool success = address(target).call(
            bytes4(keccak256("changeOwner_fixed(address)")),
            address(this)
        );
        require(!success, "SETUP: harness already has owner privileges");
    }

    function attack() public {
        // Unauthorized caller invokes the UNPROTECTED changeOwner function
        // to try to seize ownership of the target.
        target.changeOwner(address(this));

        // Oracle: use the onlyowner-protected function as a witness of
        // privilege. If the attack above succeeded, this call will now
        // succeed too (since `this` became owner), proving the access
        // control violation.
        bool success2 = address(target).call(
            bytes4(keccak256("changeOwner_fixed(address)")),
            address(0x1)
        );

        // Must remain false if access control is intact.
        assert(!success2);
    }
}
