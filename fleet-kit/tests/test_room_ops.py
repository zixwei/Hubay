import json
import os
import sys


# --- Split parts (move-only, 2027-01-01, wuse) ---------------------
# Implementation lives in room_ops_test_part*.py beside this facade and
# is exec'd into this namespace in order: shared globals, private
# access and monkeypatching unchanged, import surface unchanged.
_PART_FILES = (
    "room_ops_test_part1.py",
    "room_ops_test_part2.py",
    "room_ops_test_part3.py",
    "room_ops_test_part4.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
