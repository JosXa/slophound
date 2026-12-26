# WordNet in Slophound

Slophound ships a subset of [Princeton WordNet 3.0](https://wordnet.princeton.edu/) under the [WordNet license](../hound/WORDNET-LICENSE). Linting reads the bundled file locally. Only the script that builds the file needs NLTK.

## How the rules use it

A dependency node can specify `WORDNET = "revision"` beside `RIGHT_ATTRS`. The loader adds the group's lemmas to `LEMMA.IN` or as whole words in `LEMMA.REGEX`. Keep terms that have a special meaning in the rule's field in the TOML.

For exceptions, [the lookup code](../hound/wordnet.py) checks the grammatical role of the word. In `The limestone in the sample fell apart`, the subject is a material. In `The plan for the bridge fell apart`, the subject is a plan. The second sentence still gets a bite.

Four rules can skip a Jev question:

- `verb.inanimate-agency` reports a bark for a natural feature or a measured property acting like a person. It clears known human and institutional subjects as well as software.
- `verb.source-as-subject` reports a bark when a biography narrates a claim. It clears known people, organizations and software.
- `verb.faceless-attribution` clears measurements, instruments and software in the subject position.
- `noun.cluster-three` clears a contiguous three-word term if its lemmas match a dictionary entry.

Other candidates follow the rule's usual review policy. For example, `guide` can refer to a person or a book. Jev still reviews that subject when a key is available. Judging whether a clause states a consequence or whether a passive hides a relevant actor also requires context.

## Compare two versions

Each row in [the evaluation set](../evals/wordnet.tsv) names one rule, gives the expected result (`1` for a finding or `0` for a pass) and supplies a sentence. The cases combine excerpts from the geomorphology PDF, rule examples and constructed contrasts. They target known errors. Use the results to compare changes on these cases. To estimate error rates in ordinary prose, use a separate sample.

Run both commands from the newer checkout so both use the same labels:

```sh
uv run python tools/wordnet_eval.py --checkout /path/to/old/checkout > before.tsv
uv run python tools/wordnet_eval.py > after.tsv
diff -u before.tsv after.tsv
```

Each output row gives the outcome (`TP`, `FP`, `TN` or `FN`), the number of eligible Jev questions, the rule and the sentence. The default counts findings a reader would see offline. Add `--live` to both commands to send unresolved candidates to the configured service. The question count measures candidates before batching.

## Rebuild the bundled data

The [builder](../tools/build_wordnet.py) selects noun senses by their WordNet identifiers and follows their more specific senses. It usually requires the first noun sense. It also checks for competing meanings in selected groups. Review the cases that change whenever you edit the selection.

```sh
mkdir -p .tmp/nltk_data/corpora
curl -fL https://raw.githubusercontent.com/nltk/nltk_data/gh-pages/packages/corpora/wordnet.zip -o .tmp/nltk_data/corpora/wordnet.zip
uv run --no-project --python 3.13 --with nltk==3.10.4 python tools/build_wordnet.py .tmp/nltk_data/corpora/wordnet.zip
```

The builder checks the archive digest before reading it. Commit the generated dictionary and its license together.
