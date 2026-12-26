import gzip
import hashlib
import json
import os
import sys
from pathlib import Path
from zipfile import ZipFile

archive = Path(sys.argv[1])
os.environ["NLTK_DATA"] = str(archive.resolve().parent.parent)
if hashlib.sha256(archive.read_bytes()).hexdigest() != "cbda5ea6eef7f36a97a43d4a75f85e07fccbb4f23657d27b4ccbc93e2646ab59":
    sys.exit("Expected the WordNet 3.0 archive from nltk_data")

from nltk.corpus.reader import WordNetCorpusReader
from nltk.data import ZipFilePathPointer

wn = WordNetCorpusReader(ZipFilePathPointer(str(archive.resolve()), "wordnet/"), None)
roots = {
    "revision": "revision.n.01 correction.n.01 alteration.n.02",
    "delay": "delay.n.01",
    "software": "software.n.01",
    "writing": "writing.n.02 reference_book.n.01",
    "biography": "biography.n.01",
    "dispute": "dispute.n.01",
    "duty": "duty.n.01",
    "purchase": "food.n.01 food.n.02 beverage.n.01 instrument.n.01 tool.n.01 clothing.n.01 vehicle.n.01 furniture.n.01 ticket.n.01",
    "payment": "payment.n.01 fixed_charge.n.01 bill.n.02",
    "support": "barrier.n.01 walking_stick.n.01 furniture.n.01 wall.n.01",
    "lockable": "movable_barrier.n.01 lock.n.01",
    "place": "building.n.01 room.n.01 furniture.n.01 dwelling.n.01 geological_formation.n.01",
    "vehicle": "vehicle.n.01 public_transport.n.01",
    "nature": "geological_formation.n.01 natural_phenomenon.n.01 body_of_water.n.01 tide.n.01 vent.n.03",
    "measure": "size.n.01 length.n.01 height.n.01 viscosity.n.01 temperature.n.01 scale.n.01 speed.n.01",
    "physical": "material.n.01 geological_formation.n.01 natural_object.n.01 clothing.n.01 structure.n.01 food.n.01 food.n.02 furniture.n.01 vehicle.n.01 block.n.01 building_material.n.01 fabric.n.01 box.n.01",
    "actor": "social_group.n.01",
    "instrument": "measuring_instrument.n.01 measurement.n.01",
}


def competing_sense(group, word, senses):
    if group not in {"nature", "measure", "physical", "place"}:
        return False
    for sense in senses:
        kind = sense.lexname()
        if kind == "noun.group" and group in {"nature", "measure"}:
            return True
        if kind in {"noun.group", "noun.communication"} or (
            kind == "noun.cognition" and group in {"physical", "place"}
        ):
            if any(lemma.name() == word and lemma.count() for lemma in sense.lemmas()):
                return True
    return False


groups = {}
for group, names in roots.items():
    words = set()
    for name in names.split():
        root = wn.synset(name)
        for sense in [root, *root.closure(lambda s: s.hyponyms())]:
            for word in sense.lemma_names():
                if not word.isalpha() or not word.islower():
                    continue
                senses = wn.synsets(word, "n")
                if sense != senses[0] and name not in {"bill.n.02", "tool.n.01"}:
                    continue
                if competing_sense(group, word, senses[1:]):
                    continue
                words.add(word)
    groups[group] = words
groups["person"] = set()
groups["term"] = set()
for word in wn.all_lemma_names(pos="n"):
    if word.isalpha():
        senses = wn.synsets(word, "n")
        if senses[0].lexname() == "noun.person" and not any(
            sense.lexname() == "noun.communication" for sense in senses[1:]
        ):
            groups["person"].add(word)
    if word.count("_") == 2 and word.replace("_", "").isalpha():
        groups["term"].add(word.replace("_", " "))

destination = Path(__file__).resolve().parents[1] / "hound"
with ZipFile(archive) as source:
    license_text = source.read("wordnet/LICENSE").decode()
(destination / "WORDNET-LICENSE").write_text("\n".join(line.rstrip() for line in license_text.splitlines()) + "\n")
data = json.dumps({k: sorted(v) for k, v in groups.items()}, separators=(",", ":"), sort_keys=True)
(destination / "wordnet.json.gz").write_bytes(gzip.compress(data.encode(), mtime=0))
