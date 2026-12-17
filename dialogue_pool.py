"""Immutable public dialogue candidates. No projects, authors' files or web lookups."""
import json
from pathlib import Path
import re

from pool import CAP, Queue
from wordbricks import encode, sha

PAGE = "x001"
PLAN = "4e2b9836b363ffe9f598288514e1e7f3bdcaf9af8d6750c1c674b0fdd4320018"
CATALOG = Path(__file__).resolve().parent / "catalog/dialogue-v1.json"


def line(text):
    return (isinstance(text, str) and 1 <= len(text) <= 64
            and text == text.strip() and text[0].isalpha()
            and all(c.isalpha() or c in " '-’.,!?…" for c in text))


class Dialogue(Queue):
    blind = True
    week = PAGE
    plan = PLAN

    def __init__(self):
        if CATALOG.is_symlink() or CATALOG.stat().st_size > 16384:
            raise ValueError("Invalid dialogue file")
        raw = CATALOG.read_bytes()
        if sha(raw) != PLAN:
            raise ValueError("Untrusted dialogue catalog")
        rows = json.loads(raw)["rows"]
        self.packets = {}
        self.sources = {}
        self.proposals = {}
        for lang, column in (("ru", 3), ("fr", 4)):
            for start in range(0, len(rows), CAP):
                name = lang + str(start // CAP)
                tasks, answers = [], []
                for row in rows[start:start + CAP]:
                    key, en, sense, ru, fr = row
                    if (not re.fullmatch("[a-z]+", key) or not all(map(line, (en, sense, ru, fr)))):
                        raise ValueError("Bad dialogue row")
                    task = dict(id="dialogue1-"+key, en=en, sense=sense, lang=lang)
                    ticket = (task["id"], lang)
                    if ticket in self.sources:
                        raise ValueError("Duplicate dialogue row")
                    self.sources[ticket] = task
                    tasks.append(task)
                    answers.append(row[column])
                packet = dict(schema=5, week=PAGE, plan=PLAN, packet=name, tasks=tasks)
                self.packets[name] = packet
                self.proposals[name] = dict(assignment=sha(encode(packet)), items=answers)
        self.spec = {k: [v["assignment"], len(v["items"])] for k, v in self.proposals.items()}
        self.stream = sha(encode(self.spec))

    def manifest(self):
        return dict(page=PAGE, plan=PLAN, packets=self.spec,
                    reports={k: sha(encode(v)) for k, v in self.proposals.items()})

    def collect(self, batch, fetch=None):
        report = self.proposals[batch["packet"]]
        self.validate(batch, report)
        return report

    def validate(self, batch, report):
        if (report != self.proposals[batch["packet"]]
                or report["assignment"] != sha(encode(batch))):
            raise ValueError("Unexpected dialogue proposal")

    @staticmethod
    def check_answers(batch, answers):
        if (not isinstance(answers, list) or len(answers) != len(batch["tasks"])
                or any(a is not None and not line(a) for a in answers)):
            raise ValueError("Invalid dialogue answers")


def approved(rows):
    """Only local source lines enter the model, with no target text or peer votes."""
    known, tasks = Dialogue().sources, []
    for row in rows:
        if (not isinstance(row, dict) or not isinstance(row.get("id"), str)
                or not isinstance(row.get("lang"), str) or row != known.pop((row["id"], row["lang"]), None)):
            raise ValueError("Unverified or repeated dialogue")
        tasks.append({k: row[k] for k in ("en", "sense", "lang")})
    return tasks


if __name__ == "__main__":
    print(encode(Dialogue().manifest()).decode())
