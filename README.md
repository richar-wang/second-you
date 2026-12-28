# second-you

**Codex autocomplete, but for your entire project.**

Ask your agent what you'd say about its work before you look at it. Second You reads the project, finds similar decisions in your own chat history, and writes two to four paragraphs of feedback in your voice.

For example, say you keep asking for the total price to appear up front. A review of your next checkout might sound like this.

> Wait, why does it say $20 on the landing page if I'm paying $24 at checkout? I'd just put $24 on the button. Otherwise the first thing I learn when I click it is that the number you showed me was wrong.
>
> Can we also pull both prices from the same place? I don't want to have this conversation again the next time the fee changes.

That's a fictional example. The repo contains code, prompts and synthetic tests. Your examples come from your machine.

## Install

You'll need Python 3.11+, a current [Codex CLI](https://developers.openai.com/codex/cli/) on PATH, and a Codex login with access to Astra. No Python packages are required. Use `python3` if that's how you run Python.

```sh
git clone https://github.com/richar-wang/second-you.git
cd second-you
python install.py
```

The installer adds a personal skill to Codex, Claude Code and Antigravity. It doesn't read chats or start an inference turn. To install only for Codex use `python install.py --hosts codex`. For a custom command use `python install.py --name second-alex`. Repeating an installation updates the files it manages. Start a new session after installing.

## Try it

Open the project in your agent. Name the deliverable or the decision you care about, especially if the project spans multiple folders.

| Host | Example |
| --- | --- |
| Codex | `$second-you What would I think of onboarding now?` |
| [Claude Code](https://code.claude.com/docs/en/skills) | `/second-you Review the new checkout` |
| [Antigravity](https://antigravity.google/docs/skills/) | `/second-you What would I change about this dashboard?` |

To iterate, include the skill in a task that authorizes edits. For example, ask *“Fix the checkout, then run Second You and iterate on its feedback before showing me.”* Astra reviews in a read-only Codex thread. The host agent verifies each finding against the task, makes supported changes and reruns checks. The instructions limit the loop to three reviews and stop early for repeated or unsupported feedback. Asking only for a review keeps the work read-only.

You can also call the launcher directly from this checkout. The first command checks model selection. The second indexes local history and prints counts. The third runs a review.

```sh
python skill/scripts/astra.py --check
python skill/scripts/astra.py --status
python skill/scripts/astra.py --project /path/to/project --focus "pricing and checkout"
```

## How it works

1. **Find your examples.** The launcher refreshes local indexes, filters likely automation and duplicates, and retrieves project mentions, related topics and examples of your writing from different periods.
2. **Recover edits.** Where paired transcripts exist, it looks for an assistant response, your feedback, a revision and any further response. A change of topic doesn't count as approval. History is retrieved at review time. No model weights are trained.
3. **Read the work.** The [review instructions](skill/review.md) ask Astra to inspect actual project files and test its assumptions against what it finds. The reviewer can be wrong. Your current instructions take precedence.

The launcher asks the [Codex app-server](https://developers.openai.com/codex/app-server/) for the highest visible numeric `gpt-*-astra` version under the OpenAI provider. It requests that exact model at high reasoning effort, checks the thread configuration and discards results if Codex reports a reroute. No fallback is configured. Catalog freshness and visibility depend on the client and account. The host model can still coordinate the request and see the returned review. This independent project is inspired by [Composer Predictions](https://learn.chatgpt.com/docs/features/composer-predictions). It uses regular Codex inference and can consume your usage allowance.

## Your data

**Reviewing sends selected historical excerpts, your focus and project context to OpenAI through Codex.** Only use this with projects and history you're permitted to process together. The local filters are heuristic and can miss sensitive or unrelated content. The host may retain its own session and tool logs. No repository maintainer receives your data through this software.

* Sources include local Codex, T3 Code, Claude Code and Antigravity CLI histories when available. Paired responses currently come from compatible T3, Codex and Claude Code logs. Coverage varies by client version. Unsupported, deleted or cloud-only sessions may be absent.
* Plaintext SQLite indexes live under `~/.codex/second-you/` or the custom name you chose. Keep that folder private. This code assumes the default client data locations. Do not commit indexes, exports, evaluation files or personal skill installations.
* To include your ChatGPT messages, explicitly import an export ZIP or a conversations JSON file. This replaces the optional ChatGPT index. To inspect representative user excerpts locally, run the second command below in a private terminal. It doesn't invoke a model.

```sh
python skill/scripts/history.py --import-chatgpt /path/to/export.zip --stats
python skill/scripts/astra.py --preview --project /path/to/project --focus "pricing and checkout"
```

For custom names, use the scripts in your installed `~/.codex/skills/<name>/scripts/` so the index matches. To uninstall, remove the named skill folders under `~/.codex/skills/`, `~/.claude/skills/` and `~/.gemini/config/skills/`. Remove the corresponding private index folder separately to forget cached examples. Original chat logs remain with the source applications.

## Testing

Run `python -B -m unittest discover -s tests -v` for synthetic tests. See [the evaluation guide](EVALUATION.md) for a blinded comparison against ordinary next-message prediction.
