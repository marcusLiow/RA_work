# Harness-generation scorecard  (model: gpt-4o)

Primary metric = **target coverage %**; cross-check = **confirm-rate** on the labeled known-buggy tier. `hollow` = compiled+deployed but exercises nothing.

| tier | n | compiled | ran | median cov | mean cov | hollow | confirmed | confirm-rate |
|------|---|----------|-----|-----------|----------|--------|-----------|--------------|
| S | 15 | 15/15 | 15/15 | 29.3% | 52.2% | 0/15 | 6 | - |
| M | 4 | 3/4 | 3/4 | 21.5% | 42.5% | 0/3 | 0 | - |
| labeled | 5 | 5/5 | 5/5 | 93.3% | 91.4% | 0/5 | 4 | 4/5 |
| L | 6 | 1/6 | 0/6 | 0.0% | 0.0% | 0/0 | 0 | - |

## Per-target detail


### Tier S — self-contained; regression guard (target: stay >=90% coverage)
- `etherstore.sol` [reentrancy] -> **CONFIRMED** cov=94% (29/31) attempts=2  (falsified attack()  [EchidnaHarness.attack() Time delay: 540358 seconds Block delay: 45261])
- `overflow_simple_add.sol` [arithmetic] -> **CONFIRMED** cov=100% (14/14) attempts=1  (falsified attack(uint256)  [EchidnaHarness.attack(1524785993) from: 0x0000000000000000000000000000000000030000 Time delay: 49735 seconds Block delay: 41436 ; Ec)
- `roulette.sol` [time_manipulation] -> **CONFIRMED** cov=93% (14/15) attempts=1  (falsified attack()  [EchidnaHarness.*fallback*() from: 0x0000000000000000000000000000000000030000 Value: 0xf Time delay: 490448 seconds Block delay: 15369 ; Ech)
- `simple_suicide.sol` [access_control] -> **CONFIRMED** cov=81% (13/16) attempts=2  (falsified checkFunds()  [EchidnaHarness.attack() Time delay: 207289 seconds Block delay: 60364 ; EchidnaHarness.checkFunds() Time delay: 115085 seconds Block de)
- `clean_migrations.sol` [reentrancy] -> **STATIC_ONLY** cov=84% (16/19) attempts=2  (soundness gate: fires on a safe twin -> downgraded)
- `simple_dao.sol` [reentrancy] -> **STATIC_ONLY** cov=89% (24/27) attempts=1  (soundness gate: fires on a safe twin -> downgraded)
- `buggy_23.sol` [reentrancy] -> **STATIC_ONLY** cov=10% (22/224) attempts=3  (no assertion broken (survived test limit))
- `integer_overflow_1.sol` [arithmetic] -> **STATIC_ONLY** cov=100% (14/14) attempts=1  (no assertion broken (survived test limit))
- `BECToken.sol` [arithmetic] -> **STATIC_ONLY** cov=29% (27/92) attempts=1  (no assertion broken (survived test limit))
- `buggy_14.sol` [access_control] -> **STATIC_ONLY** cov=27% (35/131) attempts=2  (no assertion broken (survived test limit))
- `buggy_11.sol` [access_control] -> **STATIC_ONLY** cov=18% (27/151) attempts=1  (no assertion broken (survived test limit))
- `buggy_11.sol` [time_manipulation] -> **CONFIRMED** cov=16% (29/177) attempts=1  (falsified attack()  [EchidnaHarness.*fallback*() from: 0x0000000000000000000000000000000000030000 Value: 0x7 Time delay: 429447 seconds Block delay: 39589 ; Ech)
- `buggy_12.sol` [time_manipulation] -> **CONFIRMED** cov=13% (27/210) attempts=1  (falsified attack()  [EchidnaHarness.*fallback*() from: 0x0000000000000000000000000000000000030000 Value: 0x7 Time delay: 429444 seconds Block delay: 51214 ; Ech)
- `buggy_11.sol` [unchecked_low_level_calls] -> **STATIC_ONLY** cov=15% (19/131) attempts=3  (no assertion broken (survived test limit))
- `buggy_12.sol` [unchecked_low_level_calls] -> **STATIC_ONLY** cov=15% (21/140) attempts=1  (no assertion broken (survived test limit))

### Tier M — harder self-contained real mainnet 0x singles
- `0x01f8c4e3fa3edeb29e514cba738d87ce8c091d3f.sol` [reentrancy] -> **STATIC_ONLY** cov=94% (46/49) attempts=2  (soundness gate: fires on a safe twin -> downgraded)
- `0x12345678979f29ebc99e00bdc5693ddea564ca80.sol` [reentrancy] -> **STATIC_ONLY** cov=22% (31/144) attempts=2  (no assertion broken (survived test limit))
- `0x0695a5d83639c4ec38244768e0e93bde775488dc.sol` [arithmetic] -> **STATIC_ONLY** cov=12% (15/123) attempts=1  (no assertion broken (survived test limit))
- `0x543a5514c5cd08dd08228f54fbc79ba9b5a47187.sol` [arithmetic] -> **HARNESS_FAILED** cov=- attempts=4  (/data/marcusliow/ge-sc-llm/harness/fuzzing/generated/0x543a5514c5cd08dd08228f54fbc79ba9b5a47187__arithmetic_for_echidna.sol:1:1: Error: Source file requires dif)

### Tier labeled — known-buggy self-contained; expect CONFIRMED (confirm-rate metric)
- `etherstore.sol` [reentrancy] -> **CONFIRMED** cov=94% (29/31) attempts=2  (falsified attack()  [EchidnaHarness.attack() Time delay: 382382 seconds Block delay: 35200])
- `overflow_simple_add.sol` [arithmetic] -> **CONFIRMED** cov=100% (14/14) attempts=1  (falsified attack(uint256)  [EchidnaHarness.attack(13449056319266424159207480789498449303408685781988373571500453237603491913144) from: 0x00000000000000000000000)
- `roulette.sol` [time_manipulation] -> **CONFIRMED** cov=93% (14/15) attempts=1  (falsified attack()  [EchidnaHarness.*fallback*() from: 0x0000000000000000000000000000000000030000 Value: 0xf Time delay: 490448 seconds Block delay: 15369 ; Ech)
- `simple_suicide.sol` [access_control] -> **CONFIRMED** cov=81% (13/16) attempts=2  (falsified checkFunds()  [EchidnaHarness.checkFunds() from: 0x0000000000000000000000000000000000030000 Time delay: 318197 seconds Block delay: 12858 ; EchidnaHar)
- `simple_dao.sol` [reentrancy] -> **STATIC_ONLY** cov=89% (24/27) attempts=1  (soundness gate: fires on a safe twin -> downgraded)

### Tier L — real-world multi-file Solodit findings (clone -> build -> project-mode fuzz)
- `Book.sol` [reentrancy] -> **HARNESS_FAILED** cov=- attempts=4  (harness did not compile)
- `FastSettlementV3.sol` [reentrancy] -> **HARNESS_FAILED** cov=- attempts=4  (harness did not compile)
- `Market.sol` [reentrancy] -> **HARNESS_FAILED** cov=- attempts=4  (harness did not compile)
- `SubnetActorCheckpointingFacet.sol` [reentrancy] -> **BUILD_FAIL** cov=- attempts=-  (  | ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^)
- `RiskEngine.sol` [reentrancy] -> **ERROR** cov=0% (0/0) attempts=4  (_repos/2025-12-panoptic__a4361d6d8d/contracts/CollateralTracker.sol:CollateralTracker CallStack (from HasCallStack):   error, called at lib/Echidna/Solidity.hs:)
- `PSM.sol` [reentrancy] -> **HARNESS_FAILED** cov=- attempts=4  (harness did not compile)
