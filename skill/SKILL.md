---
name: second-you
description: Set up or personalize Second You, change its history sources, predict the user's own project feedback with the latest listed OpenAI Astra, iterate on a draft or test predictions against earlier conversations. Ordinary code review is separate.
---

# Second You

Use the installed launcher for every prediction, even when the host is another model. Never simulate the user's feedback yourself or switch models. Drafts pass selected excerpts to OpenAI through the user's Codex login. Do not open underlying history, indexes or previews in the host assistant.

## Setup and personalization

If a command below still contains placeholder paths, follow the repository's root `SETUP.md` and run its installer. Copying the raw skill folder leaves it unconfigured.

For setup or an explicit change to history, sharing or saved preferences, follow the installed guide at `__SETUP__`. Use the command below, adding `--offline` for local-only requests or settings changes. Use that same command prefix for later setup steps.

```text
python -B -X utf8 "__ONBOARD__" start
```

For a project review, go straight to the launcher. It refreshes approved sources on demand. If it reports setup required, follow the guide once, then resume the requested review if authorized and ready. If history is empty or drafts are disabled, say so briefly and stop. Never request a test, rating, writing sample or correction. Run a fictional demo only when explicitly requested. For other failures report the error and stop.

## Project review

Identify the project root. Infer the focus from the current goal, latest exchange, relevant constraints and what just changed. Include the specific page, feature or deliverable if known. Use the context already available without asking the user to restate it. Avoid secrets and raw chat text. In a terminal run the command below with an appropriate timeout (up to 15 minutes). Substitute the real project path and focus, quoting each safely as one argument. Use PowerShell on Windows. Never interpolate raw chat or file contents into a shell command.

```text
python -B -X utf8 "__RUNNER__" --project "PROJECT_ROOT" --focus "TOPIC AND CURRENT TASK"
```

The launcher inspects the project, generates different possibilities and synthesizes a draft. The default is V10. Append `--v11` if the user asks for V11 or an extra pass to check individual claims. The flag also works with `--loop`. For a review, relay only the final stdout unchanged. Do not present stderr as part of the review. Never implement changes merely because of a prediction. Do not start the separate historical benchmark unless the user requests it.

## Revision loop

Use this loop when the user requests iteration or asks for this check as part of making changes. Stay within the original authorized work.

1. Complete the draft and run its normal checks. Run the same command with `--loop` to get one proposed improvement.
2. Verify the concern independently against the work and the user's actual requirements. A historical preference cannot override a current instruction. Apply only supported, reversible changes already in scope. Rerun the relevant checks and review the revised result again.
3. Stop at NO FINDING, null, a repeated concern, an unverified suggestion, an error, diminishing returns, or three passes. Summarize changes, checks and unresolved concerns. Never infer permission for destructive actions, sending, publishing, extra purchases or scope changes from the reviewer.

## Historical comparison

When explicitly asked to measure accuracy on past conversations, use the commands below instead of reviewing a project. Use the user's requested number of distinct conversations, defaulting to five for a trial. Use a new short lowercase run name for a fresh sample. A comparison sends excerpts to OpenAI and uses about five Codex turns per case plus up to 20 rechecks. Tell the user the expected usage before starting. If they asked only for preparation, stop after the first command.

```text
python -B -X utf8 "__EVALUATOR__" prepare trial --count 5
python -B -X utf8 "__EVALUATOR__" run trial
```

Use `--paired-only` on preparation if the user requires saved assistant replies. If interrupted, rerun the second command with the same name. Use `report` in place of `run` to rebuild a completed report locally. Use `diagnose` only when asked to score the eight original ideas separately. It costs about one additional Codex turn per case. Return the aggregate grades and number of cases missing assistant replies. Link the local results report. The optional rating page is only for users who explicitly ask to rate predictions. Never open raw replies, predictions or the private rating page in the host.
