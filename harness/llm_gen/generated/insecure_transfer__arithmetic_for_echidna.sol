/*
 * @source: https://consensys.github.io/smart-contract-best-practices/known_attacks/#front-running-aka-transaction-ordering-dependence
 * @author: consensys
 * @vulnerable_at_lines: 18
 */

pragma solidity ^0.4.0;

contract IntegerOverflowAdd {
    mapping (address => uint256) public balanceOf;

    // INSECURE
    function transfer(address _to, uint256 _value) public{
        /* Check if sender has balance */
        require(balanceOf[msg.sender] >= _value);
        balanceOf[msg.sender] -= _value;
        // <yes> <report> ARITHMETIC
        balanceOf[_to] += _value;
}

}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
pragma solidity ^0.4.0;

contract Deployer { 
    IntegerOverflowAdd public t; 
    constructor() public { 
        t = new IntegerOverflowAdd(); 
    } 
}

contract EchidnaHarness {
    IntegerOverflowAdd public t;
    constructor() public payable { 
        t = (new Deployer()).t(); 
    }
    
    function attack(uint256 amt) public {
        if (amt == 0) return;
        bool ok = address(t).call(bytes4(keccak256("transfer(address,uint256)")), address(0x10000), amt);
        assert(!ok);
    }
}
