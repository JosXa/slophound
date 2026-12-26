from __future__ import annotations

import gzip
import json
from dataclasses import replace
from functools import cache
from pathlib import Path

from .model import Rule


@cache
def categories() -> dict[str, frozenset[str]]:
    with gzip.open(Path(__file__).with_name("wordnet.json.gz")) as source:
        return {key: frozenset(words) for key, words in json.load(source).items()}


def in_group(token, *groups: str) -> bool:
    lemma = token.lemma_.lower()
    return any(lemma in categories()[group] for group in groups)


def physical_subject(sentence: str, offset: int, nlp) -> bool:
    verb = next((token for token in nlp(sentence) if token.idx == offset), None)
    return verb is not None and any(
        subject.dep_ == "nsubj" and subject.pos_ == "NOUN" and in_group(subject, "physical")
        for subject in verb.children
    )


def _object_matches(head, dependency, *groups):
    return any(child.dep_ == dependency and in_group(child, *groups) for child in head.children)


def resolve(rule: Rule, tokens) -> Rule | None:
    anchor = tokens[0]
    if rule.id == "verb.inanimate-agency":
        subject = tokens[1]
        if subject.pos_ == "NOUN" and not subject.conjuncts:
            if in_group(subject, "person", "actor", "software"):
                return None
            if in_group(subject, "nature", "measure"):
                return replace(rule, jev_veto=None)
    elif rule.id == "verb.source-as-subject":
        subject = tokens[1]
        if in_group(subject, "person", "actor", "software"):
            return None
        if in_group(subject, "biography") and not subject.conjuncts:
            return replace(rule, jev_veto=None)
    elif rule.id == "verb.faceless-attribution":
        if tokens[1].dep_ == "nsubj" and in_group(tokens[1], "instrument", "software"):
            return None
    elif rule.id == "noun.cluster-three":
        ordered = sorted(tokens, key=lambda token: token.i)
        if ordered[-1].i - ordered[0].i == 2:
            term = " ".join(token.lemma_.lower() for token in ordered)
            if term in categories()["term"]:
                return None
    elif rule.id == "verb.buys-us":
        if _object_matches(anchor, "dobj", "purchase"):
            return None
    elif rule.id == "verb.pays-for":
        if _object_matches(anchor, "dobj", "payment") or any(
            prep.dep_ == "prep" and prep.lower_ == "for" and _object_matches(prep, "pobj", "purchase")
            for prep in anchor.children
        ):
            return None
    elif rule.id == "verb.unlocks":
        if _object_matches(anchor, "dobj", "lockable"):
            return None
    elif rule.id == "verb.leans-on":
        if _object_matches(tokens[1], "pobj", "support"):
            return None
    elif rule.id == "verb.sits":
        if _object_matches(tokens[2], "pobj", "place"):
            return None
    elif rule.id == "verb.copula-cleft":
        if tokens[3].lower_ == "where" and in_group(tokens[1], "place"):
            return None
    elif rule.id == "verb.carries":
        if tokens[2].lemma_ == "weight" and in_group(tokens[1], "vehicle"):
            return None
    elif rule.id in {"adj.self-appraisal-attributive", "adj.self-appraisal-predicative"}:
        if tokens[-1].lemma_ == "surgical" and in_group(tokens[-2], "revision"):
            return None
    return rule
