# second-you

**Codex autocomplete, but for your entire project.**

Get a second opinion in your own voice. Second You inspects your project, finds examples of how you've reacted to similar work, then drafts the feedback you might give next. You get a few paragraphs you can accept, edit or ignore.

Imagine you often ask to see the full price before checkout.

> Can we put $51 per seat on the first screen? If the $9 materials fee is mandatory, why am I finding out about it after I click “Reserve for $42”?
>
> Keep the breakdown at checkout though. I still want to see how much went to the class and how much went to materials.

This is a fictional shop. Your installation builds its own index from your local chats. The repository includes no personal history, trained profile or evaluation results.

## Install

You'll need Python 3.11 or later and [Codex CLI](https://developers.openai.com/codex/cli/) on PATH. Sign in to Codex with ChatGPT. **Your account must list an OpenAI Astra model.** The launcher stops if that model or login is unavailable, even if you invoke it from another assistant. No Python packages or API key are required.

Run these commands in a terminal. Use `python3` if that's the name of your Python executable.

```sh
git clone https://github.com/richar-wang/second-you.git
cd second-you
python install.py
python skill/scripts/astra.py --check
python skill/scripts/astra.py --status
```

You can also [download the source ZIP](https://github.com/richar-wang/second-you/archive/refs/heads/main.zip), extract it and run the last three commands in the extracted folder. Installation copies the skill without reading chats. The login check makes no inference call. The status command indexes local chats and prints counts only. For a one-turn test without chat or project data, run `python skill/scripts/astra.py --smoke`.

Start a new session in the host after installation. Open a specific project or name its path.

| Host | Try this |
| --- | --- |
| Codex | `$second-you What would I think of onboarding now?` |
| Claude Code | `/second-you Review the new checkout` |
| Antigravity | `/second-you What would I change about this dashboard?` |

For Codex alone use `python install.py --hosts codex`. For a personal name use `python install.py --name second-alex`. The installer prints the exact launcher command. It uses the Python interpreter you ran it with, so install from a persistent environment. The other hosts use this same Codex launcher even when their own model is different.

## Try a review

You can also call the launcher directly. These examples use the default profile. For a custom name, use the scripts in your installed skill folder for every command, including imports and benchmarks.

```sh
python skill/scripts/astra.py --project /path/to/store --focus "The new checkout and the total on the reserve button"
```

Include the latest change and any important constraints in the focus. The default uses V10. Ask the host for V11 or add `--v11` for an extra pass that checks individual claims. The extra turn can cost more allowance without improving the prediction.

A suggestion is never permission to act. For iteration, give the host an explicit task such as *“Fix checkout, then run Second You and iterate on supported findings before showing me.”* The host verifies each finding, makes only authorized changes and stops after at most three passes. The `--loop` flag returns one finding or `NO FINDING` for this purpose.

## How it works

1. **Find examples.** Refresh local history, remove duplicates and likely automation, and retrieve project mentions, related feedback and samples of your writing. Where available, compare a previous assistant reply with your correction and the subsequent revision. No model weights change.
2. **Inspect the project.** A read-only Codex session examines the work and prepares a factual summary. This session doesn't receive your retrieved history. It may miss files or the precise screen you saw.
3. **Draft feedback.** A separate session proposes eight different continuations. Another combines the first four into one draft. This is the V10 baseline.
4. **Optionally check the draft.** V11 challenges individual claims against the work, current task and earlier decisions. It can keep the draft intact, correct unsupported details or remove invented approvals. The reviewer can still be wrong.

A normal review usually takes three Codex turns. Each of `--v11` and `--loop` adds one turn. Idea generation uses low reasoning effort. Inspection, drafting and editing use high effort. Invalid structured output can trigger one retry. The launcher selects the highest visible numeric `gpt-*-astra` version in the OpenAI catalog, rejects reported rerouting and requests no fallback. Usage comes from your Codex account and is subject to its limits and any additional credits you've configured.

## History and privacy

**A review sends selected historical excerpts, your focus and project context to OpenAI through Codex.** Your host can see the final review and may log it. The repository maintainer receives none of these inputs through this software. Only use projects and histories you're permitted to process together. Filters can miss sensitive text. Inspect the selected examples in a private terminal before using a real project.

```sh
python skill/scripts/astra.py --preview --project /path/to/store --focus "checkout pricing"
```

- Sources include compatible local Codex, T3 Code, Claude Code and Antigravity CLI histories. Coverage depends on local retention and format. Cloud-only sessions require an export.
- To add ChatGPT history, supply an export ZIP or conversations JSON file. The command below imports user messages only. Add `--include-replies` to retain visible assistant excerpts on the active branch for paired evaluation and prior edits. The importer reads one conversation at a time and replaces the previous ChatGPT index only after a successful import. Individual large conversations can still use substantial memory.
- Indexes and evaluation files contain plaintext. Keep them outside shared folders and source control. The default is `~/.codex/second-you/`. A custom command uses its own name under the Codex home directory. The launcher honors `CODEX_HOME`.
- A review can return `null` for personal, emotional or interpersonal topics and quiz spoilers.

```sh
python skill/scripts/history.py --import-chatgpt /path/to/export.zip --stats
```

## Measure it against your own replies

The [optional comparison](EVALUATION.md) reserves one real reply per conversation, generates V10 and V11 without showing them the answers, and grades the predictions anonymously. An offline page lets you rate what you would actually send. A benchmark can consume substantial Codex usage. It never runs during installation or an ordinary review.

Ask the installed skill to *“Compare V10 and V11 on five fresh conversations from my history”* or run the commands below. Use a new run name for each new sample.

```sh
python skill/scripts/evaluate.py prepare trial --count 5
python skill/scripts/evaluate.py run trial
```

## Updating and troubleshooting

- **No Astra or wrong login.** Check `codex login status` and run `python skill/scripts/astra.py --check`. Installing a different host doesn't add Astra access.
- **No examples.** Run `--status` and check the source counts. Import an export if you don't have compatible local history. The first scan of a large history can take a while.
- **Wrong interpreter or command missing.** Run the installer again with the intended Python executable and the same name and hosts. Restart the host. Use the printed command to distinguish launcher issues from host discovery.
- **Update.** Pull the latest code and repeat the install command. It preserves your private index and refuses unrelated skills by default. Back up an unmanaged installation before using `--replace`.
- **Uninstall.** Remove the named skill under `~/.codex/skills/`, `~/.claude/skills/` and `~/.gemini/config/skills/` as applicable. Delete its separate private index directory only if you want to discard its caches, imports and evaluations. Original histories remain with the source clients.

Run `python -B -m unittest discover -s tests -v` for synthetic tests. They require no login or network access.

Second You is an independent project inspired by Codex composer predictions. It uses the Codex app-server and regular inference.
