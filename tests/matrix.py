"""Writes docs/requirements-tested.md from the last test run.

docker compose run --rm -e PROOF=/tmp/proof.json test sh -c "pytest -q && python -m tests.matrix"
"""

import json
import os
from collections import defaultdict
from pathlib import Path

from tests.catalogue import DESIGN, FR, MEASURED, OTHER, UC

proof = json.loads(Path(os.environ["PROOF"]).read_text())
out = ["# Requirements and the tests that prove them", "",
       "Written by `tests/matrix.py` from a test run, so don't edit it by hand. A row passes only if every test listed for it passed.", ""]
total = passed = 0


def table(title, entries):
    global total, passed
    out.extend([f"## {title}", "", "| ID | What must be true | Result | Tests |", "| --- | --- | --- | --- |"])
    for key, text in entries.items():
        runs = defaultdict(list)
        for node, ok in proof.get(key, {}).items():
            path, name = node.split("::", 1)
            runs[f"`{Path(path).name}` {name.split('[')[0]}"].append(ok)
        good = bool(runs) and all(all(v) for v in runs.values())
        total, passed = total + 1, passed + good
        names = "<br>".join(f"{n}{f' ({len(v)} cases)' if len(v) > 1 else ''}" for n, v in runs.items())
        out.append(f"| {key} | {text} | {'Pass' if good else 'FAIL' if runs else 'NOT TESTED'} | {names} |")
    out.append("")


table("Functional requirements", {f"FR-{n:03d}": t for n, t in FR.items()})
table("Use cases in the SRS", UC)
table("Error flows in the design document", DESIGN)
table("Business rules, safety, security and correctness", OTHER)
out.extend(["## Measured on a running copy", "", "Results are in [technical-notes.md](technical-notes.md).", "",
            "| ID | What must be true | Checked by |", "| --- | --- | --- |"])
out.extend(f"| {k} | {t} | `{s}` |" for k, (t, s) in MEASURED.items())
out.insert(4, f"**{passed} of {total} pass.** Another {len(MEASURED)} are measured on a running copy, listed at the end.\n")
Path("docs/requirements-tested.md").write_text("\n".join(out) + "\n")
print(f"{passed} of {total} pass")
