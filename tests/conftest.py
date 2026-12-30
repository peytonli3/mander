"""Puts every pipeline folder on the path, as the pipeline's own scripts do."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(p) for p in (ROOT / "pipeline").glob("[!_.]*/")]
