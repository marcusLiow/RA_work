# How to read the results

**We tested 64 contracts. 28 of them really have a bug.**

## What happens to a contract

    64 contracts
        |
        |  MANDO looks at every one
        v
    MANDO says "buggy" about 40 of them
        |
        |  the fuzzer tries to prove each of those 40
        v
    19 survive - the fuzzer confirmed a real, working exploit
    21 thrown out - the fuzzer could not prove anything

## The two numbers

**Correct flags** - of the contracts you are handed, how many really have a bug.
This is the number that decides how much of your time is wasted.

**Bugs caught** - of the 28 real bugs, how many you end up with.
This is the number that decides how much you miss.

## The results

|                | you are handed | of those, real bugs | correct flags | bugs caught |
|----------------|----------------|---------------------|---------------|-------------|
| MANDO alone    | 40 contracts   | 20                  | **50%**       | **71%**     |
| MANDO + fuzzer | 19 contracts   | 13                  | **68%**       | **46%**     |

The percentages are out of different totals because **the totals are the answer**.
MANDO hands you 40 contracts. After the fuzzer checks them, you are handed 19.

## What the fuzzer actually did

It removed 21 of MANDO's 40 flags:

- **14 were false alarms** - contracts with no real bug. Correctly removed.
- **7 were real bugs** - the fuzzer could not prove them. Wrongly removed.

That is the whole trade in one line: *you review half as many contracts, and a
higher share of them are worth reviewing, but 7 real bugs are now in the pile you
are no longer looking at.*

## Is it worth it?

Depends what you are doing.

- **If a person reviews every flag:** yes. 19 contracts instead of 40, and two
  thirds of them are real instead of half.
- **If missing a bug is unacceptable:** no. You just lost 7 real bugs.

## One caveat about the 50%

MANDO normally scores much better than 50% - about 84% on its full benchmark.
It looks worse here because we deliberately picked a test set with equal numbers
of MANDO's correct and incorrect flags. We needed enough wrong flags to see
whether the fuzzer could catch them.

So compare the two rows against **each other**, not against MANDO's published
numbers. Both rows are the same 64 contracts, so the comparison between them is
fair.
