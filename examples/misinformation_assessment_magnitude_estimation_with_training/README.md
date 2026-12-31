## Magnitude Estimation With Training

This example uses its own checker to compare the three practice estimates and the final two ratings.

1. Copy the eight JSON files from the [task folder](task/) into `data/build/task/`. Copy [goldChecker.ts](goldChecker.ts) into `data/build/skeleton/` before running `init.py`. Create the folders if needed.
2. Enter `10`, `20` and `15` for the three bars. The checker asks you to revise the estimates. Change the last value to `30` to continue.
3. Give “A week has seven days” a higher score than “A week has ten days”. The final check compares both ratings and checks the order of the three estimates. [Quality Checks](../../README.md#quality-checks)
