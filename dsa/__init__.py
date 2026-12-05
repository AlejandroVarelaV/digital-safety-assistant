"""Digital safety assistant: deterministic rule pipeline (no LLM calls by default).

Pipeline: signals -> facts (keyword extractor) -> policy (situations.yaml) -> compose -> validate.
"""
import sys

sys.dont_write_bytecode = True  # never leave __pycache__ inside third_party/
