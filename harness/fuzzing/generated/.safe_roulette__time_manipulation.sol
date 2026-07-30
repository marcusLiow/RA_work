/*
 * @source: https://github.com/sigp/solidity-security-blog
 * @author: -
 * @vulnerable_at_lines: 18,20
 */

pragma solidity ^0.4.25;

contract Roulette {
    uint public pastBlockTime; // Forces one bet per block

    constructor() public payable {} // initially fund contract

    // fallback function used to make a bet
    function () public payable {
        require(msg.value == 10 ether); // must send 10 ether to play
        require(block.number != pastBlockTime); // only 1 transaction per block
        pastBlockTime = block.number;
        if(uint256(blockhash(block.number - 1)) % 15 == 0) { // winner
            msg.sender.transfer(this.balance);
        }
    }
}