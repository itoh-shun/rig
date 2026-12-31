"""rig autopilot: pick the next work, run it, and land it one at a time, until told to stop.

The queue already ran what a person stacked, and `accept` already decided whether a result is
good enough. What a person still did by hand was the part in between: choose what goes next,
wait for the batch, accept each result, start the next batch. This package does that part.

    brief -> schedule -> run (parallel, isolated) -> land (one at a time) -> again

Four roles, and only two of them are a model:

    scheduler   picks from the queue. A model may order it; code checks every pick
    executor    `queue go --only <id>`, unchanged: generation, then an independent verifier
    lander      code only. Joins the current tip, re-runs the gate and the project's own
                check on the joined tree, then calls `wb accept`. Never passes `--force`
    person      answers the decision inbox, and grants or withholds the default branch

`manual` / `supervised` / `auto` are how far it goes without a person (`config.MODES`).
`accept` is not weakened in any of them: `auto` presses it, it does not go around it.
"""
