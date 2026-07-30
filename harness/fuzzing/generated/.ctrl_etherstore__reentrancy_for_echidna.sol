/*
 * @source: https://github.com/sigp/solidity-security-blog
 * @author: Suhabe Bugrara
 * @vulnerable_at_lines: 27
 */

//added pragma version
pragma solidity ^0.4.0;

contract EtherStore {

    uint256 public withdrawalLimit = 1 ether;
    mapping(address => uint256) public lastWithdrawTime;
    mapping(address => uint256) public balances;

    bool private locked;

    modifier noReentrant() {
        require(!locked);
        locked = true;
        _;
        locked = false;
    }

    function depositFunds() public payable {
        balances[msg.sender] += msg.value;
    }

    function withdrawFunds (uint256 _weiToWithdraw) public noReentrant {
        require(balances[msg.sender] >= _weiToWithdraw);
        // limit the withdrawal
        require(_weiToWithdraw <= withdrawalLimit);
        // limit the time allowed to withdraw
        require(now >= lastWithdrawTime[msg.sender] + 1 weeks);
        balances[msg.sender] -= _weiToWithdraw;
        lastWithdrawTime[msg.sender] = now;
        require(msg.sender.call.value(_weiToWithdraw)());
    }
 }

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
contract Victim {
    constructor(EtherStore s) public payable { s.depositFunds.value(msg.value)(); }
    function () public payable {}
}

contract EchidnaHarness {
    EtherStore public store;
    uint256 public deposited;
    uint256 public withdrawn;

    constructor() public payable {
        store = new EtherStore();
        Victim v = (new Victim).value(4 ether)(store);
        store.depositFunds.value(1 ether)();
        deposited = 1 ether;

        require(address(store).balance > deposited, "SETUP: no third-party funds");
        require(store.balances(address(this)) == deposited, "SETUP: deposit failed");
    }

    function attack() public {
        store.withdrawFunds(1 ether);
        assert(withdrawn <= deposited);
    }

    function () public payable {
        withdrawn += msg.value;
        if (address(store).balance >= 1 ether) {
            store.withdrawFunds(1 ether);
        }
    }
}
