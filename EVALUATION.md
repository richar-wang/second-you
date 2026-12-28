# Does it predict the right objection?

Compare the user's actual next message with two predictions of equal length. This tests whether prior examples help recover the substance of feedback. It does not measure the full review experience or how much editing time a revision loop saves.

## Build a private set

This optional benchmark needs a compatible local T3 Code database and some substantive follow-ups. The review skill itself also supports other histories. Use a fresh directory outside any repository. The files contain private messages, assistant replies and file names.

```sh
python skill/scripts/history.py --refresh --stats
python skill/scripts/benchmark.py /private/path/to/run --count 100
```

The sampler chooses longer follow-ups with common feedback phrases after completed work. It can include questions or changes of direction. Cases contain excerpts from the preceding request and assistant reply, plus changed file names where available. Historical project binaries, screenshots and full file contents are absent.

The personalized arm adds earlier user examples and an earlier edit chain where available. It excludes selected target texts from retrieval, uses dates before the source request and requires a completed earlier exchange. A later request can reveal an earlier answer. The generator writes **one case per file** for this reason.

## Predict without seeing the answer

Run each case in a fresh context, or commit each prediction before exposing the next case in chronological order. Keep the arms separate. Don't give predictors access to later inputs, live projects, other tools, chat history, scores or the answer key. Use the same model, effort and one-line limit in both arms.

* **Control** sees only `control-NNNN.jsonl`. Predict the user's single most likely next message from the visible exchange. Choose the concrete action or judgment that best continues their intent, in their own voice.
* **Personal** sees only the matching `personal-NNNN.jsonl`. Give the same task with the earlier examples. Use relevant past corrections to reason about tradeoffs and unrelated examples for tone only.

For each arm, record one JSON object per line in `control-out.jsonl` or `personal-out.jsonl`. Use the numeric ID inside each input. Keep the prediction to 240 characters or fewer. Use null for a skipped prediction.

```json
{"id":1,"prediction":"Can we put the final price on the button?"}
```

## Blind the comparison

```sh
python skill/scripts/benchmark.py /private/path/to/run --step blind
```

An independent judge should see only `blind.jsonl`. Score A and B separately against the actual response. Ignore voice, shared topic alone, generic agreement and generic requests for more work.

| Score | Criterion |
| --- | --- |
| 2 | Same main issue or object and same direction of change or question |
| 1 | Specific secondary hit or same concrete issue with the direction missing |
| 0 | No substantive match, contradiction or skip |

Write `scores.jsonl` with one object per case, such as `{"id":1,"A":2,"B":0}`. Then run the following command.

```sh
python skill/scripts/benchmark.py /private/path/to/run --step results
```

Report both score distributions, paired wins, ties and losses. The interval resamples whole threads so that many related turns from the same conversation stay together. Interpret small sets cautiously. One judge can be inconsistent and the sampler favors longer English replies. This is a prompt comparison using a proxy for autocomplete, independent of the production Composer Predictions service.
