"""Largest even integer representable exactly by the browser JSON number type.
SQLite signed 64-bit integers also cover this range. No policy render ceiling.
"""
MAX_BUDGET = 2**53 - 2
MAX_SEED_CSS_BYTES = 8192
