"""Weekly pilot protocol. All tasks come from the SDK's pinned catalog, never from a peer."""
import json
import re
import secrets

import weekly
from wordbricks import encode, sha

TTL = 30 * 60
ATTEMPTS = 3
MAX_BODY = 4096
CAP = 4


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
    def __init__(self, book, week, *, program=None):
        program = program or weekly.stages(weekly.read(weekly.SCHEDULE, weekly.SCHEDULE_SIZE))
        self.languages = tuple(weekly.allocation(week, program)[0])
        self.original = weekly.plan(book, week, program=program)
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
        if msg.get("op") == "claim" and set(msg) == {"op", "week", "plan"}:
            return
        if (msg.get("op") != "send" or set(msg) != {"op", "week", "plan", "packet", "lease", "report"}
                or not isinstance(msg["packet"], str) or msg["packet"] not in self.packets
                or not isinstance(msg["lease"], str) or not re.fullmatch("[0-9a-f]{32}", msg["lease"])):
            raise ValueError("Invalid submission")
        weekly.validate(self.packets[msg["packet"]], msg["report"])

    def transact(self, entries, member, languages, msg, now):
        """Mutate entries inside a transaction. No external I/O or callbacks here."""
        self.check(msg)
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

    def summary(self, entries, now):
        state = dict(ready=0, active=0, received=0, held=0)
        for name in self.packets:
            row = entries.get(name, {})
            key = ("received" if "report" in row else "active" if row.get("until", 0) > now
                   else "held" if row.get("attempt", 0) >= ATTEMPTS else "ready")
            state[key] += 1
        return state


def deliver(queue, directory, call, paused=lambda: False, fetch=None):
    """Durably queue a result before sending. Resume an interrupted delivery first."""
    if paused():
        return ""
    pending = next(directory.glob("*.pending.json"), None)
    if pending is not None:
        msg = weekly.read(pending, MAX_BODY)
        queue.check(msg)
        if msg["op"] != "send" or pending.name != msg["lease"] + ".pending.json":
            raise ValueError("Invalid saved result")
    else:
        offer = call(queue.request("claim"))
        if offer == {"idle": True}:
            return "Свободных партий пока нет"
        if (set(offer) != {"packet", "lease", "assignment"}
                or not isinstance(offer["packet"], str) or offer["packet"] not in queue.packets
                or not isinstance(offer["lease"], str) or not re.fullmatch("[0-9a-f]{32}", offer["lease"])):
            raise ValueError("Unknown assignment")
        batch = queue.packets[offer["packet"]]
        if offer["assignment"] != sha(encode(batch)):
            raise ValueError("Wrong assignment")
        if paused():
            return ""
        report = weekly.collect(batch, fetch)
        msg = queue.request("send", packet=offer["packet"], lease=offer["lease"], report=report)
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
    items = msg["report"]["items"]
    return f"Принято  ·  {msg['packet']}  ·  найдено {sum(bool(i) for i in items)} из {len(items)}"
