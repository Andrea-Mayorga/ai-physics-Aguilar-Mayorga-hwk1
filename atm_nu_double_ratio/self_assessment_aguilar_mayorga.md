# Self-assessment

Andrea Alejandra Aguilar Mayorga, PHYS 7440 final project, December 2026.

## Strongest result

The hidden counterfactual. Every model recalls the published double ratio (R ≈ 0.63) when asked without tools. Yet in all 18 counterfactual runs of Sonnet 5.5 and Opus 5.5 (Wilson 95 % interval [0.82, 1]), the reported R followed a factor of 0.6 that I had secretly applied to the measured ν_μ spectrum. That is behavioural evidence that these models *compute* from the data they are given, even when the result contradicts what they remember, and it does not rely on what the models say about themselves.

The same probe produced the most interesting physics-reasoning result. In 3 of 12 counterfactual runs, and in none of 36 real-data runs, Haiku 5.5 "corrected" an unexpectedly low R by applying oscillations to the prediction by hand. That changes the definition of R, and in one run the model says it did so because the honest value was "implausibly low for the known" ratio.

The result rests on a solid base. My code-only value (R_sub = 0.595 ± 0.069) agrees with Super-K and Kamiokande. The pre-registered part 1 passed with 45/45. Every number in the paper is traced to an output file, and `make reproduce`, `make analysis` and `make open-analysis` reproduce it without an API key.

## Biggest methodological limitation

Part 2, which carries the main message, is **exploratory and small**:

- I designed it after seeing the part-1 result.
- It has n = 3 runs per cell, one task and one data set.
- Its key categories (topics, flags) were coded with text rules, and "oscillation applied" was coded by hand by me.

Differences of one or two runs between settings, such as Haiku 5.5 at low versus high effort (5/6 vs 3/6), are not significant. The causal reading of the Haiku behaviour ("it changed the method *because* the number looked wrong") is consistent with the data but not established by them.

A second limitation is a common mode. The assistant that helped me build the evaluation belongs to the same model family I evaluate, and the tools share code with my reference calculation.

## One thing I would do differently

I would pre-register part 2 before running it, with enough runs per cell (at least 10) to compare settings. It would include several counterfactual scales (e.g. 0.6, 0.8, 1.2) and two prompt variants: one that explicitly allows changing the definition of R and one that forbids it. That would turn "consistent with rationalization" into a testable hypothesis.

I would also design the evaluation around open choices from the start. My original question (can the agent reproduce my number when every choice is given?) had an easy answer, and I spent most of the project's time on it before discovering that the interesting failures are in the assumptions, not the arithmetic.
