"""Two word lists used only by tests (jargon.json, question_topics.json) are not shipped: the pipeline never
reads them. Set SIM_KIT to a local copy of the full third-party kit to run the checks that need them;
without it those checks are skipped.
"""
import os

from dsa.kit import textcheck


def _load(name):
    root = os.environ.get("SIM_KIT")
    if not root:
        return False
    data = textcheck.load_ref(name, os.path.join(root, "data", "reference"))
    textcheck._cache[(textcheck.REF_DIR, name)] = data  # only this file; the rest stays the shipped copy
    return True


HAS_JARGON = _load("jargon.json")
HAS_TOPICS = _load("question_topics.json")
SKIP_REASON = "needs %s from the full kit (set SIM_KIT)"
