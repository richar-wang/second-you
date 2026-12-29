# second-you

**Codex autocomplete, but for your entire project.**

Get a second opinion in your own voice. Second You inspects your project, finds examples of how you've reacted to similar work, then drafts the feedback you might give next. You get a few paragraphs you can accept, edit or ignore.

## Paste this into your coding assistant

```text
Install Second You from https://github.com/richar-wang/second-you using SETUP.md.
```

Use an assistant that can run commands on **your computer**, like Codex, Claude Code or Antigravity. Already downloaded it? Point the assistant at [SETUP.md](SETUP.md) in the folder. It can finish setup in the same conversation, including checking for Python and Codex. You handle any sign-in or installation approvals.

Your assistant checks which apps are present before opening any chats. Choose which histories to use and whether reviews can send excerpts to OpenAI. Your assistant builds the local index and confirms setup. **No exercises, ratings or practice drafts required.**

If you already have a project open, you can add *“Then review the change we just made.”* Second You uses the task and project context your assistant already has. Each requested review refreshes the sources you approved, so your ordinary feedback can inform later drafts without extra steps.

Setup uses no Second You model turns. Reviews use your ChatGPT login in Codex. Your account must list an OpenAI Astra model, even when the assistant installing the skill runs another model. Local setup works without Astra. No API key is needed.

## What it sounds like

Imagine you often ask to see the full price before checkout.

> Can we put $51 per seat on the first screen? If the $9 materials fee is mandatory, why am I finding out about it after I click “Reserve for $42”?
>
> Keep the breakdown at checkout though. I still want to see how much went to the class and how much went to materials.

This is a fictional shop. Your installation builds its own index from your local chats. The repository includes no personal history, trained profile or evaluation results.

## Use it on your project

Open a specific project or name its path. If your app hasn't picked up the new command, start a new session.

| Host | Try this |
| --- | --- |
| Codex | `$second-you What would I think of onboarding now?` |
| Claude Code | `/second-you Review the new checkout` |
| Antigravity | `/second-you What would I change about this dashboard?` |

To go beyond a draft, try *“Fix checkout, then run Second You and iterate on supported findings before showing me.”* Your assistant verifies each finding, makes only authorized changes and stops after at most three passes. A prediction never grants permission.

## Optional preferences

Second You looks for examples of how you responded to similar work. If there's something you want it to remember explicitly, or you want to change sources, tell your assistant.

- *“I'd have said ‘Can we show the total earlier?’ Save that as my writing example.”*
- *“Remember that I usually ask what a first-time customer would notice.”*
- *“Use only my Claude Code history.”*
- *“Keep Second You local only.”*
- *“Forget the writing example I gave you.”*

Your profile holds one writing example and one recurring preference. Updating one replaces just that field. Ask for a custom name like `second-alex` during setup if you want a separate profile.

## How it works

1. **Find examples.** Second You refreshes the sources you chose and looks for mentions of the project, related feedback and examples of your writing. Where available it compares an earlier assistant reply with your correction and the subsequent revision. Live reviews also receive your saved example and preference. No model weights change.
2. **Inspect the project.** A read-only Codex session examines the work and prepares a factual summary. This session doesn't receive your retrieved history. It may miss files or the precise screen you saw.
3. **Draft feedback.** A separate session proposes eight different continuations. Another combines the first four into one draft. This is the V10 default.
4. **Optionally check the draft.** Ask for V11 to check individual claims against the work, current task and earlier decisions. It can remove unsupported details or invented approvals. The reviewer can still be wrong.

A normal review usually takes three Codex turns. A V11 check or an iteration pass adds one turn each. Invalid structured output can trigger one retry. The launcher selects the highest visible numeric `gpt-*-astra` version in the OpenAI catalog, rejects reported rerouting and requests no fallback. Usage comes from your Codex account and is subject to its limits and any additional credits you've configured.

## History and privacy

**A review sends selected historical excerpts, your focus and project context to OpenAI through Codex.** Your host can see the final review and may log it. The repository maintainer receives none of these inputs through this software. Only use projects and histories you're permitted to process together. Filters can miss sensitive text.

- **Sources.** Choose local Codex, T3 Code, Claude Code or Antigravity CLI histories. Coverage depends on local retention and format. Some apps mirror sessions, so the same conversation may exist in another enabled app.
- **ChatGPT.** Give your assistant a local path to an export ZIP or conversations JSON file. It imports user messages by default. Ask to include visible assistant replies if you want paired examples. A successful import replaces any earlier ChatGPT index.
- **Local only.** You can build the index and save examples with drafts disabled. This blocks practice, reviews and sending benchmark cases. Your host still processes what you type in its chat.
- **Storage.** Profiles, indexes and historical evaluations are plaintext under `~/.codex/second-you/` by default. Keep them outside shared folders and source control. Disabling a source stops future retrieval from it and leaves existing caches and evaluations on disk. Forgetting a saved example cannot erase the host's own conversation logs.
- **Abstention.** A review can return `null` for personal, emotional or interpersonal topics and quiz spoilers.

## Measure it against your own replies

Ask *“Compare V10 and V11 on five fresh conversations from my history.”* The [optional comparison](EVALUATION.md) holds out one real reply per conversation, generates predictions without showing them the answers and grades them automatically. No human scoring is needed. Benchmarks can consume substantial Codex usage. They run only on request.

## Maintenance

- **No Astra or wrong login.** Ask your assistant to check Second You's Codex access. Sign in to Codex with ChatGPT. Switching the host assistant doesn't add Astra access.
- **No examples yet.** Keep using your selected apps normally. Your next review checks for new messages. If no sources were found during installation, the next request can pick up setup when a supported history exists. A ChatGPT export stays fixed until you import a newer one.
- **Update.** Ask the assistant to update from this repository with the same skill name. Reinstalling preserves your profile and indexes. If you used a version from before source selection, choose sources once before the next review. Finish in-progress benchmarks before updating.
- **Uninstall.** Ask the assistant to remove the named skill from your apps. Specify whether to keep or delete its separate private profile, caches and evaluations. Original histories remain with the source clients.

<details>
<summary>Manual install and command line use</summary>

Use a persistent Python 3.11+ interpreter (`python3` on some machines). For drafts install [Codex CLI](https://developers.openai.com/codex/cli/) on PATH and sign in with ChatGPT. No Python packages are required. Clone the repository or extract the [source ZIP](https://github.com/richar-wang/second-you/archive/refs/heads/main.zip) and run these from the checkout.

```sh
python install.py --onboard
python skill/scripts/onboard.py configure --sources claude codex --local-only
```

Replace the source names with your choices. See [the setup guide](SETUP.md) for all options. The first command copies the skill, detects likely sources and checks the account without reading chats or running inference. The second indexes the selected sources. To enable sending selected excerpts and review a project, run the following.

```sh
python skill/scripts/onboard.py configure --allow-drafts
python skill/scripts/astra.py --project /path/to/store --focus "The new checkout and the total on the reserve button"
```

Use `--hosts codex` for Codex alone or `--name second-alex` for a personal command. For a custom name use the installed scripts for every command, including imports and benchmarks. The JSON output gives you the exact onboarding command. The installer pins the Python interpreter you ran it with. Reinstall with the same name and hosts if that interpreter moves.

Use `--v11` for the extra check or `--loop` to get one finding for the host to verify. To inspect private excerpts yourself before a review, run the following in a private terminal. Avoid sharing this output with the assistant.

```sh
python skill/scripts/astra.py --preview --project /path/to/store --focus "checkout pricing"
```

The following selects only ChatGPT, disables drafts and imports user messages. Add `--include-replies` to retain visible assistant excerpts on the active branch. The importer reads one conversation at a time. Individual large conversations can still use substantial memory.

```sh
python skill/scripts/onboard.py configure --sources chatgpt --import-chatgpt /path/to/export.zip --local-only
```

The installer uses `~/.codex/skills/`, `~/.claude/skills/` and `~/.gemini/config/skills/`. Each profile lives under its own name in the Codex home directory. The launcher honors `CODEX_HOME`. Run `python skill/scripts/astra.py --check` to verify account access without inference.

Run `python -B -m unittest discover -s tests -v` for synthetic tests. They require no login or network access.

</details>

Second You is an independent project inspired by Codex composer predictions. It uses the Codex app-server and regular inference.
