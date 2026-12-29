# Test Second You against your own replies

This optional test hides your next message, predicts it using only earlier information and compares V10 with V11. Astra grades the results automatically. No manual scoring is required. An alternate suggestion can be useful even if your historical reply went in a different direction.

## Start small

First [set up Second You](README.md) and select at least one history source. Only selected sources are used for new cases. The example and preference you teach during setup are excluded from historical replay. Local-only mode allows preparation and reporting. Enable drafts before sending cases for grading. If you remove a source, prepare a fresh comparison before running again. Reports remain available for old comparisons.

Run the following from the repository. For a custom installation use the scripts under your installed skill folder so the commands share the same private history.

```sh
python skill/scripts/astra.py --check
python skill/scripts/astra.py --status
python skill/scripts/evaluate.py prepare trial --count 5
```

Preparation refreshes your local indexes and freezes a private test set. It uses no inference. It prints how many cases have the preceding assistant reply and how many retain just your side of the conversation. Inspect the inputs locally if you need to check what will be sent. They contain private text.

**Running a comparison sends excerpts to OpenAI through your ChatGPT-authenticated Codex session.** Allow about five model turns per conversation plus a repeat grade for up to 20 cases. A 100-case run can take about 520 turns. Skips, format retries and timeouts can change that total. This uses your Codex allowance and may draw on any additional credits you've configured. You don't need a benchmark to use the skill.

```sh
python skill/scripts/evaluate.py run trial
```

The default runs one case at a time. Keep that setting on a laptop with limited free memory. Each additional worker launches another Codex process. Use `--workers 2` for two concurrent cases if your computer and plan can accommodate it.

Don't start a second process on the same run. The runner saves each completed step and retries a timeout or invalid format once. If the format is still invalid, it reopens Codex once for that case and resumes from the missing step. If it stops, fix the problem and repeat the run command with the same name. An unfinished comparison requires the same code and Astra model. Finish it before updating.

For a larger test, use a new name.

```sh
python skill/scripts/evaluate.py prepare comparison --count 100
python skill/scripts/evaluate.py run comparison
```

To require a retained assistant response add `--paired-only` when preparing. If the sampler finds too few unique conversations it reports the available count and stops. Lower the count or import an additional source. To use a ChatGPT export for paired replay, import it with `--include-replies` as described in the [installation guide](README.md).

## Read the results

The launcher prints the private output path. By default, a run called `trial` lives under `~/.codex/second-you/evaluations/trial/`. Each custom name uses its own directory. Keep all files private. The input cases, answers and predictions contain plaintext. You can delete a run directory to discard it, which also removes it from automatic exclusions for future runs.

| File | What it contains |
| --- | --- |
| `Results.md` | Aggregate scores, paired differences, intervals and grading checks |
| `Scores.csv` | Per-case scores and flags for both versions, without the chat text |
| `Review.html` | Offline rating page with excerpts and shuffled predictions |
| `gold.json` | Actual held-out replies and source identifiers |
| `case-*.json` | The history prefix and selected examples supplied for each prediction |

The optional `Review.html` page measures a separate question about what you would endorse. If you want to use it, open it in a local browser. Select every suggestion you'd endorse or choose **None of these**. Skip cases with insufficient context. Identical suggestions count for both versions. Results exclude skipped cases and empty predictions. Ratings use browser storage where available. Use **Export ratings** before moving the file or clearing browser data. This exports only case IDs and the versions shown and endorsed.

To regenerate the three reports from a finished comparison without model calls, run the following.

```sh
python skill/scripts/evaluate.py report trial
```

## Check where useful ideas get lost

After a comparison finishes, an optional diagnostic takes about one additional Codex turn per case. This sends the eight candidate ideas, both drafts and the hidden reply to Astra for a separate shuffled grade.

```sh
python skill/scripts/evaluate.py diagnose trial
```

Read `Diagnostics.md` to see how often one of the first four ideas matched, how often a match appeared only in the last four, and how often all eight missed. Picking the best idea in hindsight requires the real answer. These regrades stay separate from the original comparison. Run the same command to resume an interruption or regenerate a completed diagnostic from saved scores.

## How the comparison works

1. **Choose distinct cases.** Take at most one target from each session. Prefer retained assistant responses and substantive follow-ups. Typed Claude Code or Antigravity CLI histories can supply user-only cases when the assistant side is unavailable. Duplicate targets and threads in earlier runs under this installation are excluded. To exclude another run, pass its `gold.json` with `--exclude` during preparation. The older `gold.jsonl` format is also accepted.
2. **Keep future information out.** Each case receives only the retained conversation up to the preceding request and answer. Retrieval draws on earlier examples from other conversations. It excludes the selected conversations and target texts. Preparation checks for exact normalized target strings in the inputs. Related wording can still occur. Historical replay does not read today's project files or reconstruct what was on your screen.
3. **Make paired predictions.** Astra proposes eight possible messages and synthesizes a V10 draft from the first four. A separate high-effort pass checks that same draft, keeping it or correcting specific claims for V11. Both versions see the same evidence. Generated messages are always suggestions.
4. **Grade anonymously.** Another call scores shuffled messages against the real reply. Main matches earn two points, specific partial matches one, and misses or abstentions zero. Shared topic, generic approval or a vague desire to iterate earns no credit. A separate call flags direct contradictions and negative claims the actual reply neither confirms nor contradicts. The latter are unverified, not automatically wrong.
5. **Compare paired outcomes.** The primary count is a main or partial match without a direct contradiction flag. Inspect main matches and conflict counts separately. Intervals resample whole conversations 10,000 times. Small samples are noisy. The same model family generates and judges the predictions, so the grades are estimates of agreement with past replies.

The original manual method is still available through `skill/scripts/benchmark.py --help` for T3 users comparing single-line control and personalized predictions. It uses a different workload and rubric from the automated V10/V11 comparison.
