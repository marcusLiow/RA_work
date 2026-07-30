// File: contracts/Migrations.sol

pragma solidity ^0.5.4;

/* solium-disable */

contract Migrations {
    address public owner;
    uint public last_completed_migration;

    modifier restricted() {
        if (msg.sender == owner) _;
    }

    constructor() public {
        owner = msg.sender;
    }

    function setCompleted(uint completed) public restricted {
        last_completed_migration = completed;
    }

    function upgrade(address new_address) public restricted {
        Migrations upgraded = Migrations(new_address);
        upgraded.setCompleted(last_completed_migration);
    }
}

// ===== AUTO-GENERATED ECHIDNA HARNESS (LLM) =====
pragma solidity ^0.5.4;

contract MigrationsDeployer {
    Migrations public target;
    constructor() public {
        target = new Migrations();
    }
}

contract EchidnaHarness {
    Migrations public target;
    constructor() public payable {
        MigrationsDeployer d = new MigrationsDeployer();
        target = d.target();  // harness is a NON-owner attacker
    }

    function attackSetCompleted() public {
        target.setCompleted(1);  // unprivileged caller tries to set completed
        assert(target.last_completed_migration() == 0);  // must not change
    }

    function attackUpgrade() public {
        target.upgrade(address(this));  // unprivileged caller tries to upgrade
        assert(target.owner() != address(this));  // must not change ownership
    }
}
