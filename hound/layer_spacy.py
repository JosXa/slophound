"""Layer 2: part-of-speech and dependency rules (categories verb, adj, noun).

Each rule is a spaCy DependencyMatcher pattern written as TOML tables. The
model is loaded lazily, only when at least one rule from this layer is active,
and is dropped when the process exits. Nothing stays resident between runs.

Language models are picked by `--lang`. English ships with the entrypoint's
dependency block; other languages are downloaded into the same uv environment
on first use.
"""

from __future__ import annotations

import os
import subprocess
import sys
import warnings

from . import wordnet
from .masking import Document
from .model import SEVERITIES, Finding, Rule
from .references import opening_reference_candidate
from .sentences import containing_sentence, sentence_spans

_MODEL_BY_LANG = {
    "en": "en_core_web_sm",
}


class ModelError(Exception):
    pass


def model_name(lang: str) -> str:
    return _MODEL_BY_LANG.get(lang, f"{lang}_core_news_sm")


def load_model(lang: str):
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    warnings.filterwarnings("ignore", category=UserWarning)
    import spacy

    name = model_name(lang)
    try:
        return spacy.load(name, exclude=["ner"])
    except OSError:
        pass
    _download(name)
    try:
        return spacy.load(name, exclude=["ner"])
    except OSError as exc:
        raise ModelError(f"could not load spaCy model {name} after download: {exc}") from exc


def _download(name: str) -> None:
    """Install a spaCy model wheel into the running environment via uv."""
    from spacy.cli.download import get_compatibility, get_model_filename, get_version

    try:
        compat = get_compatibility()
        version = get_version(name, compat)
    except SystemExit as exc:  # spaCy exits on unknown models
        raise ModelError(f"no spaCy model named {name}; check the --lang code") from exc
    filename = get_model_filename(name, version)
    url = f"https://github.com/explosion/spacy-models/releases/download/{name}-{version}/{filename}"
    print(f"slophound: downloading spaCy model {name} {version}", file=sys.stderr)
    result = subprocess.run(
        ["uv", "pip", "install", "--quiet", "--python", sys.executable, url],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise ModelError(f"model download failed: {result.stderr.strip()}")


def run(doc: Document, rules: list[Rule], nlp) -> list[Finding]:
    from spacy.matcher import DependencyMatcher

    matcher = DependencyMatcher(nlp.vocab)
    by_key: dict[int, Rule] = {}
    for rule in rules:
        matcher.add(rule.id, rule.dependency)
        by_key[nlp.vocab.strings[rule.id]] = rule

    findings: list[Finding] = []
    blocks = doc.blocks_of("paragraph", "list", "quote", "field")
    texts = [doc.parse[b.start : b.end] for b in blocks]
    spans = sentence_spans(doc)
    import re

    for block, parsed in zip(blocks, nlp.pipe(texts, batch_size=32)):
        for key, token_ids in matcher(parsed):
            rule = by_key[key]
            tokens = [parsed[i] for i in token_ids]
            if rule.id in {"verb.and-splice", "verb.repeated-object"} and _continues_clause_list(tokens[0]):
                continue
            if rule.id == "verb.and-splice" and _new_subject_acts_on_object(tokens):
                continue
            # token_ids follow the pattern's node order, so index 0 is the anchor
            # in every alternative pattern.
            if rule.anchor_without and any(
                c.dep_ in rule.anchor_without or f"{c.dep_}:{c.lower_}" in rule.anchor_without
                for c in tokens[0].children
            ):
                continue
            marks = sorted(_token_span(doc, block.start + t.idx, len(t.text)) for t in tokens)
            start = marks[0][0]
            end = max(mark_end for _, mark_end in marks)
            if rule.opening_reference and not opening_reference_candidate(doc, start):
                continue
            if rule.match_unless and re.search(rule.match_unless, doc.prose[start:end], re.I):
                continue
            if rule.unless:
                sent = containing_sentence(spans, start)
                context = doc.prose[sent[0] : sent[1]] if sent else doc.prose[start:end]
                if re.search(rule.unless, context, re.I):
                    continue
            # Hyphenated compounds ("em-dash density", "pre-commit hook") and
            # slash-joined alternatives ("device/customer IDs") are tokenised
            # as separate nouns, yet the punctuation already groups them for
            # the reader. Noun-cluster rules leave those alone.
            if rule.category == "noun" and ("-" in doc.prose[start:end] or "/" in doc.prose[start:end]):
                continue
            # The parser tags a separator such as "|" as a noun ("high | medium | low").
            if rule.category == "noun" and any(not any(c.isalpha() for c in t.text) for t in tokens):
                continue
            if rule.category == "noun" and any(block.start + t.idx in doc.code_spans for t in tokens):
                continue
            # Include intervening tokens: a smaller matcher pattern can omit
            # the mis-tagged verb while still joining nouns on either side.
            if rule.category == "noun" and any(
                _cannot_be_noun(t.text) for t in parsed[min(token_ids):max(token_ids) + 1]
            ):
                continue
            if rule.category == "noun" and any(t.lower_.endswith("ing") for t in tokens):
                # Surrounding lists can make the small model read a participle
                # and its object as compound nouns. If the isolated span has
                # that verbal reading, the noun-cluster finding is uncertain.
                isolated = nlp(doc.parse[start:end])
                if any(
                    t.pos_ == "VERB" and t.tag_ == "VBG"
                    and any(child.dep_ == "dobj" for child in t.children)
                    for t in isolated
                ):
                    continue
            resolved = wordnet.resolve(rule, tokens)
            if resolved is not None:
                findings.append(Finding(resolved, start, end, marks=marks))
    return _shadow_weaker(_merge_overlaps(findings))


def _new_subject_acts_on_object(tokens) -> bool:
    first = tokens[0]
    if not any(child.dep_ == "dobj" for child in first.children):
        return False
    for verb in tokens:
        if verb.dep_ != "conj" or verb.head != first:
            continue
        if not any(child.dep_ == "nsubj" and child.pos_ != "PRON" for child in verb.lefts):
            continue
        if any(child.dep_ == "dobj" and child.lower_ in {"it", "them"} for child in verb.rights):
            return True
    return False


def _continues_clause_list(predicate) -> bool:
    subjects = {"nsubj", "nsubjpass", "csubj", "expl"}
    for subject in predicate.lefts:
        if subject.dep_ not in subjects or subject.left_edge.i < 2:
            continue
        comma = subject.left_edge.nbor(-1)
        if comma.text != ",":
            continue
        for clause in predicate.lefts:
            if clause.dep_ not in {"ccomp", "parataxis", "conj"} or clause.right_edge.i != comma.i - 1:
                continue
            if any(child.dep_ in subjects for child in clause.children):
                return True
    return False


def _token_span(doc: Document, start: int, length: int) -> tuple[int, int]:
    return start, doc.code_spans.get(start, start + length)


def _cannot_be_noun(word: str) -> bool:
    """True for a known adjective or verb with no noun reading.

    The small parser tags an adjective in front of a noun pair as a third noun
    ("concise conversion notes" -> concise/NOUN), or a finite verb as a
    compound ("documentation weaken attribution"). A morphological lexicon
    knows "concise" and "weaken" have no noun reading, while "primary" or
    "build" do and keep the parser's call. Words
    the lexicon has never seen return False, so this check can only silence a
    finding, never create one.
    """
    from lemminflect import getAllLemmas

    lemmas = getAllLemmas(word.lower())
    return bool({"ADJ", "VERB"} & lemmas.keys()) and not {"NOUN", "PROPN"} & lemmas.keys()


def _merge_overlaps(findings: list[Finding]) -> list[Finding]:
    """Collapse overlapping matches of the same rule into one finding.

    A rule with several alternative patterns (or several token orders) can hit the
    same construction more than once; one sentence deserves one finding per rule.
    """
    merged: list[Finding] = []
    for f in sorted(findings, key=lambda f: (f.rule.id, f.start, f.end)):
        last = merged[-1] if merged else None
        if last and last.rule.id == f.rule.id and f.start <= last.end:
            marks = sorted(set(last.marks) | set(f.marks))
            merged[-1] = Finding(last.rule, last.start, max(last.end, f.end), last.detail, marks=marks)
        else:
            merged.append(f)
    return merged


def _shadow_weaker(findings: list[Finding]) -> list[Finding]:
    """Drop a finding that overlaps a stronger finding of another rule in the
    same category.

    Graded rules (noun.cluster-three inside noun.cluster-four) match the same
    tokens; the matcher cannot say "and no further compound child", so the
    weaker grade is removed here. The engine's own dedupe only handles spans
    that are fully contained, and sibling patterns can produce spans that
    overlap without nesting.
    """
    order = {s: i for i, s in enumerate(SEVERITIES)}
    kept: list[Finding] = []
    for f in sorted(findings, key=lambda f: (order[f.severity], f.start)):
        shadowed = any(
            k.rule.category == f.rule.category
            and k.rule.id != f.rule.id
            and order[k.severity] < order[f.severity]
            and k.start < f.end
            and f.start < k.end
            for k in kept
        )
        if not shadowed:
            kept.append(f)
    return kept
