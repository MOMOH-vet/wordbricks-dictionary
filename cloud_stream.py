"""Cloud queue v2. Batch proofs refer only to locally pinned public words."""
from pathlib import Path
import re
import cloud
import pool
import weekly
from wordbricks import PUBLICATION, encode, sha

CATALOG = Path(__file__).resolve().parent / "catalog/cloud-v2.json"


def catalog():
    if CATALOG.is_symlink() or CATALOG.stat().st_size>2*1024*1024:
        raise ValueError("Unexpected task catalog")
    raw = CATALOG.read_bytes()
    if sha(raw)!="f62e43bfb2adf7fb4a931da10cd67b8bded9115b9127f02e6d16b06e627a3acc":
        raise ValueError("Task catalog checksum mismatch")
    import json
    spec = json.loads(raw)
    if spec["dataset"] != weekly.DIGEST or spec["manifest"] != PUBLICATION["manifestSha256"]:
        raise ValueError("Different cloud catalog")
    return spec


def queue(book, day):
    q = cloud.queue(book,day)
    page = catalog()["weeks"][q.week]
    q.excluded = set(page["skip"])
    q.blind = True
    extra = {}
    for i in range(0,len(page["tasks"]),32):
        tasks = page["tasks"][i:i+32]
        slot = "s"+str(i//32)
        batch = dict(schema=2,week=q.week,dataset=book.digest,slot=slot,plan=q.plan,tasks=tasks)
        q.original[slot] = batch
        for start in range(0,len(tasks),pool.CAP):
            name = slot+"-"+str(start//pool.CAP)
            part = dict(batch,packet=name,tasks=tasks[start:start+pool.CAP])
            q.packets[name] = part
            q.positions[name] = list(range(start,start+len(part["tasks"])))
            extra[name] = [sha(encode(part)),len(part["tasks"])]
    q.spec = dict(skip=sorted(q.excluded),packets=extra)
    q.stream = sha(encode(q.spec))
    return q


def group(q, directory, call, paused, review, turbo):
    path = directory/"group.pending"
    if path.exists():
        message = weekly.read(path, 8192)
        if set(message) != {"op","plan","week","parts"} or message["op"]!="send_group":
            raise ValueError("Malformed pending group")
        parts = message["parts"]
        if not isinstance(parts,list) or not 1<=len(parts)<=8:
            raise ValueError("Invalid group size")
        names = set()
        for part in parts:
            q.check(dict(op="send_review",plan=message["plan"],week=message["week"],**part))
            if part["packet"] in names:
                raise ValueError("Duplicate group entry")
            names.add(part["packet"])
    else:
        reply = call(q.request("claim_group",stream=q.stream,turbo=turbo))
        if reply == {"idle": True}:
            return pool.IDLE
        offers = reply.get("offers")
        if set(reply)!={"offers"} or not isinstance(offers,list) or not 1<=len(offers)<=8:
            raise ValueError("Invalid group")
        names, tasks, parts = set(), [], []
        for offer in offers:
            if (not isinstance(offer,dict) or set(offer)!={"packet","assignment","lease"}
                    or not isinstance(offer["packet"],str) or offer["packet"] not in q.packets
                    or offer["packet"] in q.excluded or offer["packet"] in names
                    or not isinstance(offer["lease"],str) or not re.fullmatch("[a-f0-9]{32}",offer["lease"])):
                raise ValueError("Unknown assignment")
            batch = q.packets[offer["packet"]]
            if sha(encode(batch)) != offer["assignment"]:
                raise ValueError("Unpinned task")
            names.add(offer["packet"])
            tasks.extend(batch["tasks"])
        if paused() or review.cancelled:
            return ""
        # No server-provided text, review answers, project paths or leases in the prompt.
        job = dict(week=weekly.monday().isoformat(),plan=q.plan,tasks=tasks)
        answers = review(job,None)
        q.check_answers(job,answers)
        offset = 0
        for offer in offers:
            end = offset+len(q.packets[offer["packet"]]["tasks"])
            parts.append(dict(packet=offer["packet"],lease=offer["lease"],report=answers[offset:end]))
            offset = end
        message = q.request("send_group",parts=parts)
        weekly.write_once(path,message)
    if paused() or review.cancelled:
        return "Сохранено на компьютере"
    try:
        receipt = call(message)
    except pool.Conflict:
        weekly.write_once(directory/(sha(encode(message))+".late.json"),message)
        path.unlink(missing_ok=True)
        return "Срок проверки истёк · Ответ сохранён"
    if receipt != {"receipt":sha(encode(message))}:
        raise ValueError("Unknown group receipt")
    for part in parts:
        weekly.write_once(directory.parent/"receipts"/("send_review-"+part["packet"]+".json"),
                          dict(packet=part["packet"],operation="send_group",found=sum(bool(x) for x in part["report"]),
                               positions=len(part["report"]),**receipt))
    path.unlink(missing_ok=True)
    return pool.Accepted("Проверено позиций · "+str(sum(len(p["report"]) for p in parts)))


def process(q,directory,call,paused,review,turbo):
    pending = directory/"reviews"
    if not any(directory.glob("*.pending.json")) and review and not review.cancelled:
        if any(pending.glob("*.pending.json")):
            return pool.deliver(q,pending,call,paused,review=review)
        if (pending/"group.pending").exists() or review.available(weekly.monday().isoformat()):
            result = group(q,pending,call,paused,review,turbo)
            if result != pool.IDLE:
                return result
    def collect(message):
        if message["op"]=="claim":
            message = dict(message,stream=q.stream,turbo=turbo)
        return call(message)
    return pool.deliver(q,directory,collect,paused)

BANK = "66a9fcc3500796c87f4199bac76fb240e2e2d68d52a261abac4bf61655a655b9"
PAGE_COUNT = 400
PAGE_SIZE = 200


def words():
    path = CATALOG.with_name("discovery-v1.json")
    if path.is_symlink() or path.stat().st_size>2*1024*1024:
        raise ValueError("Invalid discovery catalog")
    raw = path.read_bytes()
    if sha(raw)!=BANK:
        raise ValueError("Discovery catalog checksum mismatch")
    import json
    return json.loads(raw)["words"]


class Page(pool.Queue):
    """Same validated groups and delivery as a weekly queue, with a stable page ID."""
    blind = True
    languages = ("ru",)
    plan = BANK

    def __init__(self, name, bank=None):
        if not isinstance(name,str) or not re.fullmatch(r"b[0-3][0-9]{2}",name):
            raise ValueError("Unknown discovery page")
        self.week=name
        start = int(name[1:])*PAGE_SIZE
        if bank is None:
            bank = words()
        tasks = [dict(id="discover-"+word, en=word, ru="", lang="ru", sense="English noun",
                      kind="base", lemma=word) for word in bank[start:start+PAGE_SIZE]]
        if len(tasks)!=PAGE_SIZE:
            raise ValueError("Short discovery page")
        self.original, self.packets, self.positions = {}, {}, {}
        for i in range(0,PAGE_SIZE,32):
            slot="s"+str(i//32)
            batch=dict(schema=3,week=name,dataset=weekly.DIGEST,slot=slot,plan=BANK,tasks=tasks[i:i+32])
            self.original[slot]=batch
            for pos in range(0,len(batch["tasks"]),pool.CAP):
                key="p"+str((i+pos)//pool.CAP)
                self.packets[key]=dict(batch,packet=key,tasks=batch["tasks"][pos:pos+pool.CAP])
                self.positions[key]=list(range(pos,pos+pool.CAP))
        self.spec=[sha(encode(p)) for p in self.packets.values()]
        self.stream=sha(encode(self.spec))


def select(name, book, monday):
    # Validate a returned identifier before using it as a local directory.
    if not isinstance(name,str):
        raise ValueError("Invalid queue identifier")
    if name.startswith("b"):
        return Page(name)
    if not re.fullmatch("[0-9]{4}-[0-9]{2}-[0-9]{2}",name):
        raise ValueError("Invalid queue identifier")
    day=weekly.date.fromisoformat(name)
    if day>monday or day.weekday()!=0:
        raise ValueError("Unreleased scheduled catalog")
    return queue(book,day)


def pending_page(base,profile,review):
    if not base.is_dir():
        return None
    for page in sorted(base.iterdir()):
        if page.is_symlink() or not page.is_dir():
            continue
        folder=page/profile
        if folder.is_symlink() or (folder/"reviews").is_symlink():
            raise ValueError("Unexpected queue folder")
        if any(folder.glob("*.pending.json")):
            return page.name
        if review and ((folder/"reviews/group.pending").exists() or
                       any((folder/"reviews").glob("*.pending.json"))):
            return page.name
    return None
