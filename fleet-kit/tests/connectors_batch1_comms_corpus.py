"""Mutation/legal corpora (r10-r23 matrices) for the batch-1 comms
semantic guard.
Move-only split from test_connectors_batch1_comms.py; data unchanged.
"""

import os

# --- Split parts (move-only, 2027-01-01, wuse) ---------------------
# Implementation lives in connectors_batch1_comms_corpus_part*.py beside this facade and
# is exec'd into this namespace in order: shared globals, private
# access and monkeypatching unchanged, import surface unchanged.
_PART_FILES = (
    "connectors_batch1_comms_corpus_part1.py",
    "connectors_batch1_comms_corpus_part2.py",
    "connectors_batch1_comms_corpus_part3.py",
    "connectors_batch1_comms_corpus_part4.py",
    "connectors_batch1_comms_corpus_part5.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
