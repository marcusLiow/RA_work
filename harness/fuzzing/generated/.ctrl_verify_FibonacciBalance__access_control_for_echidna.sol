/*
 * @source: https://github.com/sigp/solidity-security-blog
 * @author: Suhabe Bugrara
 * @vulnerable_at_lines: 31,38
 */

//added pragma version
pragma solidity ^0.4.0;

contract FibonacciBalance {

    address public fibonacciLibrary;
    // the current fibonacci number to withdraw
    uint public calculatedFibNumber;
    // the starting fibonacci sequence number
    uint public start = 3;
    uint public withdrawalCounter;
    // the fibonancci function selector
    bytes4 constant fibSig = bytes4(sha3("setFibonacci(uint256)"));

    address public owner;

    modifier onlyOwner() {
        require(msg.sender == owner);
        _;
    }

    // constructor - loads the contract with ether
    constructor(address _fibonacciLibrary) public payable {
        fibonacciLibrary = _fibonacciLibrary;
        owner = msg.sender;
    }

    function withdraw() onlyOwner {
        withdrawalCounter += 1;
        // calculate the fibonacci number for the current withdrawal user
        // this sets calculatedFibNumber
        require(fibonacciLibrary.delegatecall(fibSig, withdrawalCounter));
        msg.sender.transfer(calculatedFibNumber * 1 ether);
    }

    // allow users to call fibonacci library functions
    function() public onlyOwner {
        require(fibonacciLibrary.delegatecall(msg.data));
    }
}

// library contract - calculates fibonacci-like numbers;
contract FibonacciLib {
    // initializing the standard fibonacci sequence;
    uint public start;
    uint public calculatedFibNumber;

    address public owner;

    modifier onlyOwner() {
        require(msg.sender == owner);
        _;
    }

    // modify the zeroth number in the sequence
    function setStart(uint _start) public onlyOwner {
        start = _start;
    }

    function setFibonacci(uint n) public onlyOwner {
        calculatedFibNumber = fibonacci(n);
    }

    function fibonacci(uint n) internal returns (uint) {
        if (n == 0) return start;
        else if (n == 1) return start + 1;
        else return fibonacci(n - 1) + fibonacci(n - 2);
    }
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
// [pragma removed -- file already declares one]

contract FibHelperDeployer {
    FibonacciBalance public target;
    FibonacciLib public lib;
    constructor() public payable {
        lib = new FibonacciLib();
        target = (new FibonacciBalance).value(msg.value)(address(lib));
    }
}

contract EchidnaHarness {
    FibonacciBalance public target;
    address public originalLib;
    uint public funded;

    constructor() public payable {
        // deploy library + target via helper so helper (not harness) is the deployer
        FibHelperDeployer d = (new FibHelperDeployer).value(3 ether)();
        target = d.target();
        originalLib = target.fibonacciLibrary();
        funded = address(target).balance;

        // sanity checks that setup worked
        require(originalLib == address(d.lib()), "SETUP: lib mismatch");
        require(funded >= 3 ether, "SETUP: target not funded");
        require(address(this) != address(d), "SETUP: harness is deployer");
    }

    // Attacker (unauthorized) abuses the fallback's unrestricted delegatecall
    // to call setStart(uint256) on the library, which - due to storage layout
    // collision - actually overwrites `fibonacciLibrary` (slot 0) in the
    // FibonacciBalance contract itself.
    function attack() public {
        uint256 fakeLib = 1337; // arbitrary value to smash slot 0 with
        bytes4 sig = bytes4(keccak256("setStart(uint256)"));
        address(target).call(sig, fakeLib);

        // The privileged/critical state `fibonacciLibrary` must never be
        // changeable by an unauthorized external caller through the fallback.
        assert(target.fibonacciLibrary() == originalLib);
    }
}
