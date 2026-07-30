# Echidna fuzzing report (mode: by-folder)

- [CONFIRMED]  `etherstore.sol` [reentrancy] (sound: verified, attempts: 2, cov: 93% (28/30)) -- falsified attack()  [EchidnaHarness.attack() Time delay: 540358 seconds Block delay: 45261]
- [CONFIRMED]  `overflow_simple_add.sol` [arithmetic] (sound: trusted, attempts: 1, cov: 100% (13/13)) -- falsified attack(uint256)  [EchidnaHarness.attack(1524785993) from: 0x0000000000000000000000000000000000030000 Time delay: 49735 seconds Block delay: 41436 ; EchidnaHarness.attack(73810569]
- [CONFIRMED]  `roulette.sol` [time_manipulation] (sound: trusted, attempts: 1, cov: 93% (14/15)) -- falsified attack()  [EchidnaHarness.attack() from: 0x0000000000000000000000000000000000020000 Time delay: 322247 seconds Block delay: 23978 ; EchidnaHarness.*fallback*() from: 0x000]
- [CONFIRMED]  `simple_suicide.sol` [access_control] (sound: verified, attempts: 1, cov: 100% (17/17)) -- falsified attack()  [EchidnaHarness.attack() Time delay: 65535 seconds Block delay: 1088]
- [STATIC_ONLY] `clean_migrations.sol` [reentrancy] (sound: unsound, attempts: 2, cov: 91% (20/22)) -- soundness gate: oracle also fires on a safe twin (false positive) -> downgraded
