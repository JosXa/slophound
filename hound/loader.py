"""Load and validate the TOML rule files in `rules/`.

The file name is the category (`rules/verb.toml` holds `verb.*` rules) and the
category decides which detection layer executes the rule. Validation is strict
on purpose: a malformed rule is a tool failure (exit 2), never a silent skip.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from . import wordnet
from .model import (
    CATEGORIES,
    DOC_CATEGORIES,
    REGEX_CATEGORIES,
    SEVERITIES,
    SEVERITY_ALIASES,
    SPACY_CATEGORIES,
    JevVeto,
    JevReference,
    Rule,
)

_PACKAGE_DIR = Path(__file__).resolve().parent
# Installed wheels place the catalog beside this module. The repository keeps it
# at the root so authors can edit rules without importing a Python package.
RULES_DIR = _PACKAGE_DIR / "rules"
if not RULES_DIR.is_dir():
    RULES_DIR = _PACKAGE_DIR.parent / "rules"


class RuleError(Exception):
    pass


def load_rules(rules_dir: Path = RULES_DIR) -> list[Rule]:
    rules: list[Rule] = []
    seen: set[str] = set()
    for category in CATEGORIES:
        path = rules_dir / f"{category}.toml"
        if not path.exists():
            continue
        with path.open("rb") as fh:
            try:
                data = tomllib.load(fh)
            except tomllib.TOMLDecodeError as exc:
                raise RuleError(f"{path}: {exc}") from exc
        for raw in data.get("rule", []):
            rule = _build_rule(raw, category, path)
            if rule.id in seen:
                raise RuleError(f"{path}: duplicate rule id {rule.id}")
            seen.add(rule.id)
            rules.append(rule)
    if not rules:
        raise RuleError(f"no rules found in {rules_dir}")
    return rules


def _as_list(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return value
    raise RuleError("expected a string or list of strings")


def _build_rule(raw: dict, category: str, path: Path) -> Rule:
    rid = raw.get("id")
    if not isinstance(rid, str) or not rid.startswith(category + "."):
        raise RuleError(f"{path}: rule id {rid!r} must start with '{category}.'")
    where = f"{path} [{rid}]"
    if not re.fullmatch(r"[a-z]+\.[a-z0-9][a-z0-9-]*", rid):
        raise RuleError(f"{where}: id must be lowercase kind.slug")

    severity = raw.get("severity")
    severity = SEVERITY_ALIASES.get(severity, severity)
    if severity not in SEVERITIES:
        raise RuleError(f"{where}: severity must be one of {SEVERITIES}")

    message = raw.get("message")
    if not isinstance(message, str) or not message.strip():
        raise RuleError(f"{where}: message is required")
    repeat_message = raw.get("repeat_message")
    if "repeat_message" in raw:
        if not isinstance(repeat_message, str) or not repeat_message.strip():
            raise RuleError(f"{where}: repeat_message must be a nonempty string")
        repeat_message = repeat_message.strip()

    try:
        example = _as_list(raw.get("example", []))
        acceptable = _as_list(raw.get("acceptable", []))
        most_common_in = _as_list(raw.get("most_common_in", []))
    except RuleError as exc:
        raise RuleError(f"{where}: {exc}") from exc
    if not example:
        raise RuleError(f"{where}: at least one example is required")
    if not acceptable:
        raise RuleError(f"{where}: at least one acceptable sentence is required")

    rule = Rule(
        id=rid,
        category=category,
        severity=severity,
        message=message.strip(),
        repeat_message=repeat_message,
        example=example,
        acceptable=acceptable,
        source_file=path,
        most_common_in=most_common_in,
        headings=bool(raw.get("headings", category == "phrase")),
    )

    nominal_prefix = raw.get("nominal_prefix", False)
    if not isinstance(nominal_prefix, bool):
        raise RuleError(f"{where}: nominal_prefix must be a boolean")
    if nominal_prefix and category != "phrase":
        raise RuleError(f"{where}: nominal_prefix is for phrase rules")
    rule.nominal_prefix = nominal_prefix
    opening_reference = raw.get("opening_reference", False)
    if not isinstance(opening_reference, bool):
        raise RuleError(f"{where}: opening_reference must be a boolean")
    if opening_reference and category not in REGEX_CATEGORIES + SPACY_CATEGORIES:
        raise RuleError(f"{where}: opening_reference requires a regex or parser rule")
    rule.opening_reference = opening_reference

    if 'reference_check' in raw:
        check = raw['reference_check']
        if category != 'noun' or not isinstance(check, dict) or set(check) != {'instructions', 'criteria', 'confidence_floor'}:
            raise RuleError(f'{where}: reference_check needs instructions, criteria, confidence_floor on a noun rule')
        criteria = check['criteria']
        if not isinstance(criteria, dict) or set(criteria) != {'clear', 'unclear', 'uncertain'}:
            raise RuleError(f'{where}: reference_check.criteria needs clear, unclear, uncertain')
        if any(not isinstance(s, str) or not s.strip() for s in [check['instructions'], *criteria.values()]):
            raise RuleError(f'{where}: reference_check descriptions must be nonempty strings')
        floor = check['confidence_floor']
        if type(floor) not in (int, float) or not 0.5 < floor <= 1:
            raise RuleError(f'{where}: reference_check.confidence_floor must be greater than 0.5 and at most 1')
        if any(k in raw for k in ('dependency', 'jev_veto', 'opening_reference')):
            raise RuleError(f'{where}: reference_check cannot also declare a dependency, veto or opening-only gate')
        rule.reference_check = JevReference(check['instructions'], criteria, float(floor))
    elif category in REGEX_CATEGORIES:
        construction = raw.get("construction")
        if construction is not None:
            if category != "template" or construction != "contrastive-negation":
                raise RuleError(f"{where}: unknown template construction {construction!r}")
            if any(key in raw for key in ("pattern", "unless", "sentence_start", "nominal_prefix", "heading_only", "opening_reference")):
                raise RuleError(f"{where}: construction cannot be combined with regex options")
            rule.construction = construction
            if "jev_veto" in raw:
                rule.jev_veto = _build_jev_veto(raw["jev_veto"], where)
            return rule
        pattern = raw.get("pattern")
        if not isinstance(pattern, str):
            raise RuleError(f"{where}: pattern (regex string) is required")
        try:
            compiled = re.compile(pattern, re.I | re.M)
        except re.error as exc:
            raise RuleError(f"{where}: invalid regex: {exc}") from exc
        rule.pattern = pattern
        sentence_start = raw.get("sentence_start", False)
        if not isinstance(sentence_start, bool):
            raise RuleError(f"{where}: sentence_start must be a boolean")
        rule.sentence_start = sentence_start
        if nominal_prefix and "prefix" not in compiled.groupindex:
            raise RuleError(f"{where}: nominal_prefix needs a named prefix regex group")
        heading_only = raw.get("heading_only", False)
        if not isinstance(heading_only, bool):
            raise RuleError(f"{where}: heading_only must be a boolean")
        if heading_only and category != "phrase":
            raise RuleError(f"{where}: heading_only is for phrase rules; templates never run in headings")
        rule.heading_only = heading_only
        if heading_only:
            rule.headings = True
        unless = raw.get("unless")
        if unless is not None:
            if not isinstance(unless, str):
                raise RuleError(f"{where}: unless must be a regex string")
            try:
                re.compile(unless, re.I)
            except re.error as exc:
                raise RuleError(f"{where}: invalid unless regex: {exc}") from exc
            rule.unless = unless
    elif category in SPACY_CATEGORIES:
        dependency = raw.get("dependency")
        # One pattern is a list of node tables; a rule may also give several
        # alternative patterns as a list of such lists. Normalise to the latter.
        if isinstance(dependency, list) and dependency and all(isinstance(n, dict) for n in dependency):
            dependency = [dependency]
        if (
            not isinstance(dependency, list)
            or not dependency
            or not all(isinstance(p, list) and p and all(isinstance(n, dict) for n in p) for p in dependency)
        ):
            raise RuleError(f"{where}: dependency must be a non-empty list of node tables (or a list of such lists)")
        for pattern in dependency:
            for node in pattern:
                if "RIGHT_ID" not in node or "RIGHT_ATTRS" not in node:
                    raise RuleError(f"{where}: every dependency node needs RIGHT_ID and RIGHT_ATTRS")
                if "WORDNET" in node:
                    group = node.pop("WORDNET")
                    lemma = node["RIGHT_ATTRS"].get("LEMMA")
                    if not isinstance(group, str) or group not in wordnet.categories():
                        raise RuleError(f"{where}: unknown WordNet group {group!r}")
                    words = sorted(wordnet.categories()[group])
                    if isinstance(lemma, dict) and "IN" in lemma:
                        lemma["IN"] = sorted(set(lemma["IN"]).union(words))
                    elif isinstance(lemma, dict) and "REGEX" in lemma:
                        lemma["REGEX"] += "|^(?:" + "|".join(words) + ")$"
                    else:
                        raise RuleError(f"{where}: WORDNET requires LEMMA.IN or LEMMA.REGEX")
        rule.dependency = dependency
        unless = raw.get("unless")
        if unless is not None:
            if not isinstance(unless, str):
                raise RuleError(f"{where}: unless must be a regex string")
            rule.unless = unless
        match_unless = raw.get("match_unless")
        if match_unless is not None:
            if not isinstance(match_unless, str):
                raise RuleError(f"{where}: match_unless must be a regex string")
            try:
                re.compile(match_unless, re.I)
            except re.error as exc:
                raise RuleError(f"{where}: invalid match_unless regex: {exc}") from exc
            rule.match_unless = match_unless
        if "anchor_without" in raw:
            try:
                rule.anchor_without = _as_list(raw["anchor_without"])
            except RuleError as exc:
                raise RuleError(f"{where}: anchor_without: {exc}") from exc
    elif category in DOC_CATEGORIES:
        metric = raw.get("metric")
        if not isinstance(metric, str):
            raise RuleError(f"{where}: metric name is required")
        threshold = raw.get("threshold")
        if not isinstance(threshold, (int, float)):
            raise RuleError(f"{where}: numeric threshold is required")
        rule.metric = metric
        rule.threshold = float(threshold)
        rule.min_sentences = int(raw.get("min_sentences", 0))
        rule.min_paragraphs = int(raw.get("min_paragraphs", 0))
    if "jev_veto" in raw:
        rule.jev_veto = _build_jev_veto(raw["jev_veto"], where)
    return rule


def _build_jev_veto(raw: dict, where: str) -> JevVeto:
    if not isinstance(raw, dict) or not {"instructions", "criteria", "threshold"} <= set(raw) <= {
        "instructions", "criteria", "threshold", "required",
    }:
        raise RuleError(f"{where}: jev_veto needs instructions, criteria, and threshold (and optionally required)")
    required = raw.get("required", False)
    if not isinstance(required, bool):
        raise RuleError(f"{where}: jev_veto.required must be a boolean")
    criteria = raw["criteria"]
    if not isinstance(criteria, dict) or set(criteria) != {"true", "false"}:
        raise RuleError(f"{where}: jev_veto.criteria needs true and false descriptions")
    if any(not isinstance(s, str) or not s.strip() for s in (raw["instructions"], criteria["true"], criteria["false"])):
        raise RuleError(f"{where}: jev_veto instructions and criteria must be nonempty strings")
    threshold = raw["threshold"]
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not 0 < threshold <= 1:
        raise RuleError(f"{where}: jev_veto.threshold must be greater than 0 and at most 1")
    return JevVeto(raw["instructions"], criteria["true"], criteria["false"], float(threshold), required)
