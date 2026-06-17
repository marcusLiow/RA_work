pragma solidity ^0.4.25;

// Trivial test to confirm Echidna is wired up correctly.
// The property "x is always zero" is trivially breakable by setX(1).
// Echidna should find a violation within seconds.
contract TestSimple {
    uint256 public x = 0;

    function setX(uint256 _x) public {
        x = _x;
    }

    function echidna_x_is_zero() public view returns (bool) {
        return x == 0;
    }
}
