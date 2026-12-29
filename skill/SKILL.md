---
name: second-you
description: Predict the user's own project feedback from local chat history using the latest listed OpenAI Astra. Use for a requested personal project reaction, personalized revision pass or test of this skill against prior conversations. Ordinary code review is separate.
---

# Second You

Use the installed launcher for every prediction, even when the host is another model. Never simulate the user's feedback yourself. If the launcher fails, report the error and stop. Never switch models. This command uses the user's Codex login and passes selected historical excerpts to OpenAI. Do not read the underlying history in the host assistant.

Identify the project root. Summarize the current goal, latest exchange, relevant constraints and what just changed in the focus. Include the specific page, feature or deliverable if known. Avoid secrets and raw chat text. In a terminal run the command below with an appropriate timeout (up to 15 minutes). Substitute the real project path and focus, quoting each safely as one argument. Use PowerShell on Windows. Never interpolate raw chat or file contents into a shell command.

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

Use `--paired-only` on preparation if the user requires saved assistant replies. If interrupted, rerun the second command with the same name. Use `report` in place of `run` to rebuild a completed report locally. Use `diagnose` only when asked to score the eight original ideas separately. It costs about one additional Codex turn per case. Share the aggregate results, the number of conversations missing assistant replies and links to the local reports. Never open the raw replies, predictions or private rating page in the host.
