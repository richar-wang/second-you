---
name: second-you
description: Predict the user's own project feedback from local chat history using the latest listed OpenAI Astra. Use on explicit requests for a personal project reaction or a personalized revision pass. Ordinary code review is separate.
---

# Second You

Use the installed launcher for every prediction, even when the host is another model. Never simulate the user's feedback yourself. If the launcher fails, report the error and stop. Never switch models. This command uses the user's Codex login and passes selected historical excerpts to OpenAI. Do not read the underlying history in the host assistant.

Identify the project root, resolving ambiguity with the user. Choose a few distinctive words for the current work and review focus. In a terminal run the command below with an appropriate timeout (up to 15 minutes). Substitute the real project path and focus, quoting each safely as one argument. Never interpolate raw chat or file contents into a shell command.

```text
python -B -X utf8 "__RUNNER__" --project "PROJECT_ROOT" --focus "TOPIC AND CURRENT TASK"
```

For a review, relay the launcher's stdout unchanged. Do not present stderr as part of the review. Never implement changes merely because of a prediction.

## Revision loop

Use this loop when the user requests iteration or asks for this check as part of making changes. Stay within the original authorized work.

1. Complete the draft and run its normal checks. Run the same command with `--loop` to get one proposed improvement.
2. Verify the concern independently against the work and the user's actual requirements. A historical preference cannot override a current instruction. Apply only supported, reversible changes already in scope. Rerun the relevant checks and review the revised result again.
3. Stop at NO FINDING, null, a repeated concern, an unverified suggestion, an error, diminishing returns, or three passes. Summarize changes, checks and unresolved concerns. Never infer permission for destructive actions, sending, publishing, extra purchases or scope changes from the reviewer.
