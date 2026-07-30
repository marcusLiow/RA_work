// Echidna harness EXEMPLAR for an ARITHMETIC (integer underflow) bug.
//
// transfer_intou does `require(balances_intou[msg.sender] - _value >= 0)` on a
// uint -- which always passes (the subtraction underflows to a huge positive) --
// then `-=` underflows the balance. A caller with ZERO balance can still
// "transfer" and the call RETURNS TRUE instead of reverting.
//
// IMPORTANT: the vulnerable mapping (balances_intou) is PRIVATE -> there is no
// getter to read it. So the oracle is GETTER-FREE: capture the return value. A
// transfer from a zero-balance account that succeeds (returns true) can only
// happen because of the underflow => CONFIRMED.
pragma solidity ^0.4.25;

contract VulnToken {
    mapping(address => uint) balances_intou;            // PRIVATE: no getter
    constructor() public { balances_intou[msg.sender] = 1000000; }
    function transfer_intou(address _to, uint _value) public returns (bool) {
        require(balances_intou[msg.sender] - _value >= 0);   // useless check on a uint
        balances_intou[msg.sender] -= _value;                // underflows
        balances_intou[_to] += _value;
        return true;
    }
}

contract Deployer { VulnToken public t; constructor() public { t = new VulnToken(); } }

contract EchidnaHarness {
    VulnToken public t;
    constructor() public payable { t = (new Deployer()).t(); }   // harness holds 0 balance
    function attack(uint256 amt) public {
        if (amt == 0) return;
        bool ok = t.transfer_intou(address(0x10000), amt);       // transfer from empty balance
        assert(!ok);                                             // a 0-balance transfer must NOT succeed
    }
}
