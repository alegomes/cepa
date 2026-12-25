---
name: break-before-handoff
description: Use before handing off any change that alters behavior. Break each changed behavior in the file, see a test go red, undo the break, and list every break in the `Breaks` section of the report. A change that alters no behavior still declares `none` under `Breaks`, with the reason.
---

# Skill: break-before-handoff

A green test run shows the tests pass with your change. It does not show that any test notices when the change is wrong. `proof-reviewer` checks exactly that: it breaks your changed lines and bounces the item when no test goes red.

In repo cepa, from 2026-11-23 to 2026-12-23, 118 of 174 items (68%) were bounced by `proof-reviewer` at least once. The sampled reasons were all the same: a changed line could be broken with no test going red. Find that yourself, before the handoff.

## When to apply

Before handing off a change that alters behavior: a branch, a refusal, a message, an exit code, a value someone reads. A change that alters no behavior skips the step but still declares `Breaks: none (<reason>)` in the report.

## The step

First get the covering tests green. Then list the behaviors you changed. One break per behavior (a branch, a refusal, a message), not one per line, and no cap on the count.

For each behavior:

1. **Break it in the file itself.** Edit the line: invert the condition, drop the refusal, change the message.
2. **Run the test that covers it** and see it go red. Read the failure: red from a syntax error or an import error proves nothing about the behavior.
3. **Undo the break** with another edit, restoring the exact text you had.
4. **Run the test again** and see it green.

If no test goes red, the case is missing (or the test passes through another branch). Write the missing test case and repeat the break. That is the fix a proof bounce would ask for. If the test file is outside what you may write (a path-lock denies it), do not try to get around the lock and do not stop to ask: undo the break and list the behavior as `not broken: <what> (missing test case: <the case>; test path outside my write lock)`, so the lead (`engineering-lead`) routes the case to `qa-engineer`.

If the broken line belongs to code that starts, stops or signals processes (shell scripts above all), run the broken version as `cepa-isolate -- <test command>`. A broken script has killed every open session of the user before (fb-20261213-1, fb-20261213-2). If `cepa-isolate` refuses to run, do not run the broken version without it: undo the break and list the behavior as `not broken`. A hook that denies `cepa-isolate` counts the same as `cepa-isolate` refusing: do not run the broken version without it and do not stop to ask; undo the break and list the behavior as `not broken: <what> (cepa-isolate unavailable)`.

## Forbidden to the builder

The break is an edit, undone by an edit, in the tree you are working in. None of the paths below is yours, not even to "be safe":

- Never run `git worktree add`, with any flag.
- Never copy the repo to `/tmp` or anywhere else.
- Never run `git stash`.
- Never run `git checkout <ref> -- <file>`, or revert or restore a file through git in any other way. It also throws away work you have not committed.

These are the paths ruled out in `fb-20261013-3` (see `build-hex/agents/qa-engineer.md`). Only `proof-reviewer` has a throwaway worktree.

## The report

Your report gets a `Breaks` section, one line per changed behavior, in one of these two formats:

```
broken: <what> -> red: <test>
not broken: <what> (<reason>)
```

Example:

```
Breaks
broken: refusal of an empty queue name -> red: tests/test_queue.py::test_empty_name
not broken: model summary of the run (real-claude check)
```

`broken` is only for a red you saw in this session. A break you reasoned about but did not run is `not broken`, with the reason.

A change that alters no behavior (a diff that touches only documentation, or only tests) still gets the `Breaks` section, with this single line:

```
Breaks: none (<reason>)
```

The reason is mandatory: it says why there is nothing to break, e.g. `Breaks: none (documentation only)`. Never omit the section: a report without `Breaks` is read as a step that was skipped, not as "nothing to break". `none` is only for a diff with no changed behavior: if any behavior changed, every changed behavior gets its `broken` or `not broken` line, and `none` is not allowed alongside them.

## Waiver: tests that need the real Claude

A behavior whose only covering test is marked `# real-claude check` runs only with the real Claude. Do not break it and do not run it: list it as `not broken: <what> (real-claude check)`.

## Before you hand off

No break stays in the tree. Run the covering tests one last time, after the last undo, and read `git diff`: every changed line must be one you mean to deliver.
