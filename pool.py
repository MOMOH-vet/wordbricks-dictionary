"""Weekly pilot protocol. All tasks come from the SDK's pinned catalog, never from a peer."""
import json
import re
import secrets

import weekly
from wordbricks import encode, sha

TTL = 15 * 60
REVIEW_TTL = 30 * 60
ATTEMPTS = 3
MAX_BODY = 4096
CAP = 4
IDLE = "Свободных партий пока нет"


class Accepted(str):
    """Receipt status for the desktop, independent of the language of its text."""


class Conflict(ValueError):
    """An old owner, plan or delivery must not replace current work."""


def decode(raw):
    if len(raw) > MAX_BODY:
        raise ValueError("Oversized packet")
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=weekly.unique_keys)
    except RecursionError as exc:
        raise ValueError("Nested packet") from exc
    if not isinstance(value, dict):
        raise ValueError("Expected object")
    return value


class Queue:
    blind = False
    excluded = frozenset()
    def __init__(self, book, week, *, program=None, team=None, reverse=False):
        program = program or weekly.stages(weekly.read(weekly.SCHEDULE, weekly.SCHEDULE_SIZE))
        self.languages = tuple(weekly.allocation(week, program)[0])
        self.original = weekly.plan(book, week, team, program=program, reverse=reverse)
        self.week = week.isoformat()
        self.packets = {}
        self.positions = {}
        for slot, batch in self.original.items():
            for lang in self.languages:
                indices = [i for i, t in enumerate(batch["tasks"]) if t["lang"] == lang]
                for offset in range(0, len(indices), CAP):
                    part = indices[offset:offset + CAP]
                    name = f"{slot}-{lang}-{offset // CAP}"
                    self.positions[name] = part
                    self.packets[name] = dict(batch, packet=name,
                                              tasks=[batch["tasks"][i] for i in part])
        self.plan = sha(encode([1, self.week, weekly.DIGEST, self.packets]))

    def request(self, op, **fields):
        return dict(op=op, week=self.week, plan=self.plan, **fields)

    def check(self, msg):
        if msg.get("week") != self.week or msg.get("plan") != self.plan:
            raise Conflict("Different week or plan")
        if msg.get("op") in ("claim", "claim_review") and set(msg) == {"op", "week", "plan"}:
            return
        if (msg.get("op") not in ("send", "send_review") or set(msg) != {"op", "week", "plan", "packet", "lease", "report"}
                or not isinstance(msg["packet"], str) or msg["packet"] not in self.packets
                or not isinstance(msg["lease"], str) or not re.fullmatch("[0-9a-f]{32}", msg["lease"])):
            raise ValueError("Invalid submission")
        batch = self.packets[msg["packet"]]
        if msg["op"] == "send_review":
            # A deliberate abstention counts as a completed check. Missing positions do not.
            self.check_answers(batch, msg["report"])
            return
        self.validate(batch, msg["report"])

    @staticmethod
    def validate(batch, report):
        return weekly.validate(batch, report)

    @staticmethod
    def collect(batch, fetch):
        return weekly.collect(batch, fetch)

    @staticmethod
    def check_answers(batch, answers):
        if (not isinstance(answers, list) or len(answers) != len(batch["tasks"])
                or any(a is not None and not weekly.term(a) for a in answers)):
            raise ValueError("Incomplete or invalid review")

    def _review(self, entries, member, languages, msg, now):
        if msg["op"] == "send_review":
            name = msg["packet"]
            row = entries.get(name, {})
            vote = next((s for s in row.get("reviews", []) if s["lease"] == msg["lease"]), None)
            if (not vote or vote["owner"] != member or row["owner"] == member
                    or self.packets[name]["tasks"][0]["lang"] not in languages):
                raise Conflict("Not the assigned reviewer")
            if "answers" in vote:
                if vote["answers"] != msg["report"]:
                    raise Conflict("Review already received")
            elif now >= vote["until"]:
                raise Conflict("Review expired")
            else:
                vote["answers"] = msg["report"]
            return {"receipt": sha(encode(msg))}

        def offer(name, vote):
            return {"packet": name, "lease": vote["lease"], "assignment": sha(encode(self.packets[name]))}

        candidates = []
        for name, batch in self.packets.items():
            row = entries.get(name)
            if (not row or "report" not in row or row["owner"] in (member, "import")
                    or not any(row["report"]["items"]) or batch["tasks"][0]["lang"] not in languages):
                continue
            votes = row.get("reviews", [])
            if any(v["owner"] == member and "answers" in v for v in votes):
                continue
            for i, vote in enumerate(votes):
                if "answers" in vote:
                    continue
                if vote["until"] > now:
                    if vote["owner"] == member:
                        return offer(name, vote)
                elif vote["attempt"] < ATTEMPTS:
                    candidates.append((vote["owner"] == member, name, i))
            if len(votes) < 2:
                candidates.append((False, name, len(votes)))
        if not candidates:
            return {"idle": True}
        _, name, index = min(candidates)
        votes = entries[name].setdefault("reviews", [])
        previous = votes[index] if index < len(votes) else {}
        vote = dict(owner=member, lease=secrets.token_hex(16), until=now+REVIEW_TTL,
                    attempt=previous.get("attempt", 0)+1)
        votes[index:index+1] = [vote]
        return offer(name, vote)

    def transact(self, entries, member, languages, msg, now):
        """Mutate entries inside a transaction. No external I/O or callbacks here."""
        self.check(msg)
        if msg["op"] in ("claim_review", "send_review"):
            return self._review(entries, member, languages, msg, now)
        if msg["op"] == "send":
            name = msg["packet"]
            row = entries.get(name)
            if (not row or row["owner"] != member or row["lease"] != msg["lease"]
                    or self.packets[name]["tasks"][0]["lang"] not in languages):
                raise Conflict("Not the current owner")
            if "report" in row:
                if row["report"] != msg["report"]:
                    raise Conflict("Already received a different report")
            elif now >= row["until"]:
                raise Conflict("Expired lease")
            else:
                row["report"] = msg["report"]
            return {"receipt": sha(encode(msg))}
        available, active = [], None
        for name, batch in self.packets.items():
            if batch["tasks"][0]["lang"] not in languages:
                continue
            row = entries.get(name)
            if row and "report" in row:
                continue
            if row and now < row["until"]:
                if row["owner"] == member:
                    active = name
            elif not row or row["attempt"] < ATTEMPTS:
                # Prefer fresh work over letting the same disconnected worker reclaim a lease.
                available.append((bool(row and row["owner"] == member), name))
        if active is None:
            if not available:
                return {"idle": True}
            active = min(available)[1]
            entries[active] = dict(owner=member, lease=secrets.token_hex(16), until=now + TTL,
                                   attempt=entries.get(active, {}).get("attempt", 0) + 1)
        return {"packet": active, "lease": entries[active]["lease"],
                "assignment": sha(encode(self.packets[active]))}

    def seed(self, entries, slot, report):
        """Operator only. Import a local pilot result without repeating its lookups."""
        weekly.validate(self.original[slot], report)
        for name, batch in self.packets.items():
            if batch["slot"] != slot:
                continue
            part = dict(assignment=sha(encode(batch)),
                        items=[report["items"][i] for i in self.positions[name]])
            if name in entries:
                if entries[name].get("report") != part:
                    raise Conflict("Work already in progress or different result")
                continue
            entries[name] = dict(owner="import", lease=None, report=part)

    def completed(self, entries):
        """Only return complete, original-format reports for independent review."""
        for slot, batch in self.original.items():
            items = [None] * len(batch["tasks"])
            names = [k for k, p in self.packets.items() if p["slot"] == slot]
            if not names or not all("report" in entries.get(k, {}) for k in names):
                continue
            for name in names:
                report = weekly.validate(self.packets[name], entries[name]["report"])
                for i, item in zip(self.positions[name], report["items"]):
                    items[i] = item
            yield batch, weekly.validate(batch, {"assignment": sha(encode(batch)), "items": items})

    def evidence(self, entries):
        """Export only completed pairs. Never include an invitation or live lease."""
        for name, row in entries.items():
            votes = row.get("reviews", [])
            if len(votes) == 2 and all("answers" in v for v in votes):
                yield self.review_name(name), dict(plan=self.plan, collector=row["owner"],
                    report=sha(encode(row["report"])), votes={v["owner"]:v["answers"] for v in votes})

    def review_name(self, name):
        return f"WB-{self.week}-{name}.json"

    def compare(self, slot, inbox, fetch=None):
        """Read the operator's own exports only, never participant-supplied identities."""
        batch = self.original[slot]
        report = weekly.validate(batch, weekly.read(inbox / weekly.filename(batch)))
        answers = {}
        for name, packet in self.packets.items():
            if name in self.excluded or packet["slot"] != slot:
                continue
            path = inbox / "reviews" / self.review_name(name)
            if not path.exists():
                continue
            evidence = weekly.read(path, MAX_BODY)
            local = dict(assignment=sha(encode(packet)), items=[report["items"][i] for i in self.positions[name]])
            if (not isinstance(evidence, dict) or set(evidence) != {"plan","collector","report","votes"}
                    or evidence["plan"] != self.plan or evidence["report"] != sha(encode(local))
                    or not isinstance(evidence["votes"], dict) or len(evidence["votes"]) != 2
                    or not all(isinstance(k, str) and re.fullmatch("[0-9a-f]{64}", k)
                               for k in [evidence["collector"], *evidence["votes"]])
                    or (not self.blind and evidence["collector"] in evidence["votes"])):
                raise ValueError("Conflicting review evidence")
            for reviewer, values in evidence["votes"].items():
                self.check_answers(packet, values)
                answers.setdefault(reviewer, {}).update({weekly.ticket(t): value
                    for t, value in zip(packet["tasks"], values) if value is not None})
        return weekly.compare(batch, report, answers, fetch)

    def summary(self, entries, now):
        state = dict(ready=0, active=0, received=0, held=0)
        reviews = dict(ready=0, active=0, received=0, held=0, paired=0)
        for name in self.packets:
            row = entries.get(name, {})
            if name in self.excluded and "report" not in row:
                continue
            key = ("received" if "report" in row else "active" if row.get("until", 0) > now
                   else "held" if row.get("attempt", 0) >= ATTEMPTS else "ready")
            state[key] += 1
            if name not in self.excluded and key == "received" and row["owner"] != "import" and any(row["report"]["items"]):
                votes = row.get("reviews", [])
                reviews["ready"] += 2 - len(votes)
                for vote in votes:
                    status = ("received" if "answers" in vote else "active" if vote["until"] > now
                              else "held" if vote["attempt"] >= ATTEMPTS else "ready")
                    reviews[status] += 1
                if len(votes) == 2 and all("answers" in vote for vote in votes):
                    reviews["paired"] += 1
        state["reviews"] = reviews
        return state


def deliver(queue, directory, call, paused=lambda: False, fetch=None, *, review=None):
    """Durably queue a result before sending. Resume an interrupted delivery first."""
    if paused():
        return ""
    send_op = "send_review" if review else "send"
    pending = next(directory.glob("*.pending.json"), None)
    if pending is not None:
        msg = weekly.read(pending, MAX_BODY)
        queue.check(msg)
        if msg["op"] != send_op or pending.name != msg["lease"] + ".pending.json":
            raise ValueError("Invalid saved result")
    else:
        offer = call(queue.request("claim_review" if review else "claim"))
        if offer == {"idle": True}:
            return IDLE
        if (set(offer) != {"packet", "lease", "assignment"}
                or not isinstance(offer["packet"], str) or offer["packet"] not in queue.packets
                or not isinstance(offer["lease"], str) or not re.fullmatch("[0-9a-f]{32}", offer["lease"])):
            raise ValueError("Unknown assignment")
        batch = queue.packets[offer["packet"]]
        if offer["assignment"] != sha(encode(batch)):
            raise ValueError("Wrong assignment")
        if paused():
            return ""
        report = review(batch, offer["lease"]) if review else queue.collect(batch, fetch)
        msg = queue.request(send_op, packet=offer["packet"], lease=offer["lease"], report=report)
        queue.check(msg)
        pending = directory / (msg["lease"] + ".pending.json")
        weekly.write_once(pending, msg)
    if paused():
        return "Сохранено на компьютере"
    try:
        receipt = call(msg)
    except Conflict:
        # Do not retry an expired lease or discard a late report.
        weekly.write_once(directory / (msg["lease"] + ".late.json"), msg["report"])
        pending.unlink(missing_ok=True)
        return "Срок партии истёк  ·  Ответ сохранён"
    if receipt != {"receipt": sha(encode(msg))}:
        raise ValueError("Wrong receipt")
    pending.unlink(missing_ok=True)
    if review:
        return Accepted(f"Проверка принята  ·  {msg['packet']}")
    items = msg["report"]["items"]
    return Accepted(f"Принято  ·  {msg['packet']}  ·  найдено {sum(bool(i) for i in items)} из {len(items)}")
