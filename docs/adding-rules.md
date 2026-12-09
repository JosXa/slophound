# Adding rules

Scope: adding, widening, or repairing a rule in `rules/*.toml`. Field syntax per layer is documented at the top of each rule file, while this guide covers the judgement around a rule: whether it belongs, which tier it gets, how to write examples that prove it, how to measure the noise it adds, and the escaping traps that have already cost time.

Contract: a rule ships only when `./slophound test` is green, the repo's own documents still pass, and the rule has fired on at least one real generated sentence and stayed silent on at least one real human sentence that looks similar.

## Does it belong

A rule usually catches a construction a model produces where a person would have written something plainer. Use origin, source, or history instead of `provenance`, as appropriate. Existing code and quotation masking still applies.

- Bare words are blacklists. `robust`, `never`, `sits`, `actually`, `framework` appear in human technical prose at the same rate as in generated prose. Gate a word with the company it keeps: `the shape of the problem`, `sits at the intersection of`, `buys us`. If the only pattern you can write is one word, you have a vocabulary preference and not a rule.
- Register is not slop. Tests of passive voice, formal vocabulary (`commence`, `sufficient`), and long sentences flagged human and generated prose at the same rate. Those rules were deleted. If a candidate would flag good human writing as often as generated writing, drop it, or make it a required Jev check (see below) when a typed question separates the two. `verb.hidden-actor-passive` is the example: every passive is a candidate, but Jev keeps only passives that leave out a known actor.
- One occurrence has to be wrong on its own for a phrase or template rule. If a construction is fine once but tiresome when repeated, it is a document statistic (`doc.*`), so the rule is a threshold on a metric in `hound/layer_doc.py`.
- The example must come from somewhere. The best source is a sentence a model wrote, ideally one you or the user just caught. Probe candidates from upstream catalogs (unsloppify, unslop, antislop) individually: most belong to fiction registers or contain bare words.

## Which tier

Severity is a claim about confidence, so pick it by how the match is found.

| Tier | Exit code | How the match is found | Typical categories |
| --- | --- | --- | --- |
| `bite` | fails | exact phrase, sentence template, glyph | `phrase`, `template`, `punct`, `noun.cluster-four` |
| `bark` | passes | parser-inferred, or a phrase family with real false-positive risk | `verb`, `adj`, `phrase.buzzword-vocabulary` |
| `sniff` | passes | document statistic crossing a threshold, or a hint too common in human text to advise on | `doc`, `noun.cluster-three` |

A phrase rule may be a bark when the family is broad and you cannot list every literal sense in `unless`. A verb rule is never a bite: `en_core_web_sm` mis-tags often enough (`lands` as a noun, `token` as a verb, `burns` as a noun) that a grammar finding must stay advisory. When two rules grade the same construction (`noun.cluster-four` and `noun.cluster-three`), the spaCy layer shadows the weaker finding within a category, so the stronger rule needs no exclusion for the weaker shape.

Measure noise (below) before promoting or demoting a tier.

## Which layer

Cheapest layer that can separate the slop from the literal use:

1. `phrase` when the words themselves are the signal. With `nominal_prefix = true`, the regex must match the whole sentence and contain a named `prefix` group. The parser checks that group for a nominal root and no finite verb. Use this for a fixed ending after a noun phrase when parsing the whole sentence mistakes the ending for a finite verb. The regex still bounds the phrase and declares the outcome words, and the rule stays advisory.
2. `template` when the shape is the signal and the content varies ("It's not X. It's Y."). Keep every wildcard bounded (`[^.!?\n]{1,60}`) so a match cannot swallow a paragraph, and anchor to a sentence start with `sentence_start = true` or `(^|(?<=[.!?] ))` when the shape only counts at the start.
3. `punct` when the glyph is the signal. These run on the masked view where typographic characters are still original, so name them with `\u` escapes.

   Regex and parser rules may use `opening_reference = true` for an advisory claim that lacks preceding visible context. The gate keeps every possible preceding referent and skips noun-equality coreference. It excludes headings, lists, quotations, and metadata as candidates. See [Unclear opening references](unclear-references.md) for precise scope and known misses.
4. `verb`, `adj`, `noun` when the same words are fine in one grammatical role and slop in another. Before writing a DependencyMatcher pattern, look at the actual parse:

   ```sh
   tools/parse.py "That holds even under load." "The worker holds a mutex."
   ```

   It prints `i text lemma pos tag dep head` per token from the same model the linter uses. Write the pattern against what the parser produces for your examples, then check each `acceptable` sentence parses differently. A pattern cannot say that a token lacks a child, so `anchor_without` drops a match whose first node has a subject, a by-agent, or another listed dependent. If the parser gets your best example wrong, fall back to a `phrase` rule for that surface form instead of fighting the parser.
5. `doc` when only aggregate counts tell. Add the metric function to `hound/layer_doc.py` under the `@metric` decorator, document it in the `rules/doc.toml` header, then add the rule with `threshold` and `min_sentences` or `min_paragraphs` so short texts cannot trip it.

For a surface template that varies across arbitrary content words, a deterministic
token scanner may replace the regex. Declare `construction` in its TOML rule and
implement matching in `hound/constructions.py`. Keep sentence and Markdown block
boundaries, code masking, and source offsets. The scanner for
`template.contrastive-negation` reports bites based on deterministic grammatical
markers, with no statistical part-of-speech or dependency inference.

## Examples and acceptables

`./slophound test` runs every rule alone against its own `example` and `acceptable` lists, so a rule is exactly as good as those lists.

- Each `example` is one sentence the rule must fire on. Use the sentence that motivated the rule, verbatim. Add one per alternation branch you care about, because a branch without an example is a branch nobody has verified.
- Each `acceptable` is one sentence that shares surface material with the pattern and must stay silent: the literal sense (`The worker holds a mutex`), the same words in a different grammatical role (`The climbing holds are loose`), the honest rewrite the message recommends. The rewrite belongs in `acceptable` so a fix suggested by the message can never itself be flagged.
- A rule with an empty `acceptable` list is rejected by the loader on purpose.
- Prefer `unless` over a longer `pattern` for carving out literal senses. `unless` is tested against the whole containing sentence, so it can look at words far from the match. Check that `unless` does not suppress your own example: `phrase.cliche-metaphors` once listed `paint` in `unless` and silenced its own `fresh coat of paint` example.
- Messages state the problem, quote the shape in parentheses, and give the fix in the same voice the rule enforces. The report has no second lookup, so the message carries everything.

## Jev review

Use Jev for a judgment that a regex, a parse, or a count cannot settle. A rule of any severity can declare a `jev_veto` table to ask whether its finding should be removed. This runs automatically during linting when a key resolves. Two rules use it today: `noun.cluster-three` asks whether the stacked nouns are an established term, and `punct.semicolon-splice` asks whether the semicolon belongs between its two clauses. The second is a bark, so a run with a key and a run without one can exit differently under `--strict`; that is the intended trade.

```toml
[rule.jev_veto]
instructions = "Is the complete matched expression an established term in this sentence's field?"
threshold = 0.7
criteria.true = "The complete expression names a recognized concept in conventional usage."
criteria.false = "The expression is improvised or merely understandable from its parts."
```

The table belongs to the preceding `[[rule]]`; put it after that rule's other fields. All fields shown are required. The threshold is P(yes), must be greater than 0 and at most 1, and includes equality. Jev often answers a cautious low yes on legitimate text, so a calibrated threshold below 0.5 is fine when the motivating examples score clearly lower. Unknown fields are rejected.

Add `required = true` when the deterministic candidate alone is register and would break the human corpus ceiling. A required check keeps a finding only when Jev answered below the threshold. Without a key, after a request failure, or for a missing answer, the finding is dropped. The human corpus ceiling skips these candidates, because no reader sees them without Jev. Calibrate the threshold before committing: score candidates from several human documents and from the motivating text, and pick a value that separates them. Record the measurement in the comment above the rule.

Each question gets one finding's `sentence`, `matched_text`, and `tokens` from the masked prose. Small batches stay within a document block, with a question referring to its own item. Write criteria about the complete expression in that context. A yes removes the finding only at or above the threshold. Uncertain, missing, or invalid answers keep it. A request failure keeps the document's deterministic findings.

The rule's `example` and `acceptable` lists still test deterministic detection. `./slophound test` uses `Engine.lint_deterministic` so a configured key cannot hide a broken rule or change the corpus checks. Cover the veto separately in `tests/test_jev.py` with mock responses for both sides of the threshold and failures. Check the prompt against real terms and improvised phrases through the pinned Jev model before changing its criteria or threshold.

## Measure noise before locking the tier

Run the candidate on real text with `--only <id> --no-footer` and read every hit:

```sh
./slophound --only phrase.new-rule --no-footer README.md AGENTS.md docs/*.md
./slophound --only phrase.new-rule --no-footer tests/corpus/human/*.md
./slophound --only phrase.new-rule --no-footer tests/corpus/generated/*.md
printf 'One sentence to try.\n' | ./slophound --only phrase.new-rule --no-footer -
```

Also run it on whatever human-written documents are at hand outside the repo (wiki exports, slide decks with `--disable-category doc`, older READMEs). The human corpus in `tests/corpus/human/` must stay at zero unexpected bites and under one bark per hundred words. `./slophound test` enforces that ceiling. Ordinarily, a human hit becomes an `acceptable` with a tighter pattern, or evidence that the rule is a register preference and should go.

The explicit policy against corrective contrasts also applies to factual human
writing. Preserve original corpus documents and record reviewed positive spans
in `tests/corpus/human-findings.json`, with their rule IDs and exact text.
Selftests require every recorded finding and reject additional findings.
These expectations apply only to tests. Linting still reports every match.
Measure and report external human matches as the cost of the editorial policy.

The repo's own Markdown must pass with zero bites. When a new rule catches a sentence in `README.md` or `AGENTS.md`, fix the sentence, do not weaken the rule, unless the sentence is a false positive by the standard above.

## Escaping traps

- TOML basic strings (`"..."`) process backslashes: `\b` becomes a backspace. Either double every backslash (`"\\b"`) or use a literal string (`'\b'`). Literal strings cannot contain `'`; write `\x27` for an apostrophe inside one.
- A trailing `\b` after an alternation whose last branch ends in punctuation (`:`, `!`, `?`, `\.`, `,`) never matches. Close such groups with `(?!\w)` instead.
- Generating TOML through a shell heredoc or a Python string doubles backslashes silently. Read the file back after writing it.
- The prose view blanks Markdown syntax: `#`, `**`, `*`, `_`, list bullets, `>` are spaces. A phrase or template pattern must not expect them. Only `punct` rules see the original glyphs on the masked view. Headings run phrase rules only, so a template that needs a heading has to be a phrase rule with `headings = true`. Add `heading_only = true` when the shape is ordinary in a sentence and only odd as a heading.
- Inline code, fenced code, URLs, link targets, tables, HTML comments, and text inside double quotes are masked. Quoting a bad phrase in backticks or quotes is how the repo's own documents talk about slop without tripping the linter, so use that in messages and docs. The parser reads each inline code span as a proper name, so `AGENTS.md` can be the subject of a clause. A grammar finding that includes the name marks the whole code span.
- The engine drops a weaker finding when a stronger one marks all of its words. When two rules should both fire on overlapping text, verify each with `--only`, because the combined report may show only one.

## Ship it

1. `./slophound test` green (every rule solo, masking checks, corpus ceilings, own docs).
2. `./slophound README.md AGENTS.md docs/*.md` prints no findings.
3. Commit the rule with its motivating sentence in the message body. Use `git -c commit.gpgsign=false commit` in this repo.
4. If the rule corrects a false positive reported by a user, explain the change and offer to contribute it. Ask before submitting a PR.

## Repairing a false positive

A false positive is a rule bug. Preserve the legitimate wording and recommend a correction to the operator. After they approve preparing one, locate the rule by ID in a repository checkout. Reported paths are for inspection and may point into a package cache, which must remain unchanged.

Add the sentence to `acceptable` and confirm the test fails. Tighten `pattern`, add an `unless` for the legitimate sense, or adjust the severity according to the evidence. Delete a rule if it cannot distinguish the target from acceptable writing. Rerun `./slophound test` and check the original document with the corrected checkout. Follow the operator's authorization for contribution work.
