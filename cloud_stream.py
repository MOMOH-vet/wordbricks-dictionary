"""Cloud queue v2. Batch proofs refer only to locally pinned public words."""
from pathlib import Path
import re
import time
import cloud
import dialogue_pool
import pool
import weekly
from wordbricks import PUBLICATION, encode, sha, save_result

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


def pinned_offers(q, reply, limit):
    offers = reply.get("offers") if isinstance(reply,dict) else None
    if not isinstance(offers,list) or set(reply)!={"offers"} or not 1<=len(offers)<=limit:
        raise ValueError("Invalid group")
    names, leases = set(), set()
    for offer in offers:
        if (not isinstance(offer,dict) or set(offer)!={"packet","assignment","lease"}
                or not isinstance(offer["packet"],str) or offer["packet"] not in q.packets
                or offer["packet"] in q.excluded or offer["packet"] in names
                or not isinstance(offer["lease"],str) or not re.fullmatch("[a-f0-9]{32}",offer["lease"])
                or offer["lease"] in leases):
            raise ValueError("Unknown assignment")
        if sha(encode(q.packets[offer["packet"]])) != offer["assignment"]:
            raise ValueError("Unpinned task")
        names.add(offer["packet"])
        leases.add(offer["lease"])
    return offers


def collect_parts(q, offers, paused):
    # One sequential request per 32 titles. Overlap local matching with the
    # next fetch. Always assemble complete packets in their original order.
    from concurrent.futures import ThreadPoolExecutor
    def match(offer, entities):
        batch = q.packets[offer["packet"]]
        report = weekly.collect(batch, lambda _: entities)
        weekly.validate(batch, report)
        return dict(packet=offer["packet"], lease=offer["lease"], report=report)
    futures = []
    with ThreadPoolExecutor(max_workers=min(4,len(offers))) as workers:
        for start in range(0,len(offers),8):
            chunk = offers[start:start+8]
            jobs = [job for offer in chunk for job in q.packets[offer["packet"]]["tasks"]]
            if paused():
                return []
            entities = weekly.wikidata([j["en"].capitalize() for j in jobs], {j["lang"] for j in jobs})
            if paused():
                return []
            futures.extend(workers.submit(match, offer, entities) for offer in chunk)
        return [f.result() for f in futures]


def collect_batch(q, directory, call, paused, turbo, effort, count):
    path = directory/"collection.pending"
    if path.exists():
        message = weekly.read(path)
        if (not isinstance(message,dict) or set(message)!={"op","plan","week","parts"}
                or message["op"]!="send_batch" or not isinstance(message["parts"],list)
                or not 1<=len(message["parts"])<=cloud.BATCH_SIZE):
            raise ValueError("Malformed saved collection")
        parts = message["parts"]
        for part in parts:
            if not isinstance(part,dict) or set(part)!={"packet","lease","report"}:
                raise ValueError("Invalid saved part")
            q.check(dict(op="send",plan=message["plan"],week=message["week"],**part))
        pinned_offers(q,dict(offers=[dict(packet=p["packet"],lease=p["lease"],
                      assignment=p["report"]["assignment"]) for p in parts]),cloud.BATCH_SIZE)
    else:
        reply = call(q.request("claim_batch",stream=q.stream,turbo=turbo,effort=effort,count=count))
        if reply == {"idle":True}:
            return pool.IDLE
        parts = collect_parts(q, pinned_offers(q,reply,count), paused)
        if not parts:
            return ""
        weekly.write_once(path,q.request("send_batch",parts=parts))
    accepted = 0
    while parts:
        if paused():
            return "Сохранено на компьютере"
        # Leave space for the transport envelope. Split only between packets.
        end = len(parts)
        while end and len(encode(q.request("send_batch",parts=parts[:end]))) > 7800:
            end -= 1
        if not end:
            raise ValueError("Oversize collection")
        message = q.request("send_batch",parts=parts[:end])
        try:
            receipt = call(message)
        except pool.Conflict:
            late = q.request("send_batch",parts=parts)
            weekly.write_once(directory/(sha(encode(late))+".late.json"),late)
            path.unlink(missing_ok=True)
            return "Срок партии истёк · Ответ сохранён"
        if receipt != {"receipt":sha(encode(message))}:
            raise ValueError("Wrong collection receipt")
        for part in parts[:end]:
            items = part["report"]["items"]
            weekly.write_once(directory/"receipts"/("send-"+part["packet"]+".json"),
                              dict(packet=part["packet"],operation="send_batch",found=sum(map(bool,items)),
                                   positions=len(items),**receipt))
        accepted += end
        parts = parts[end:]
        if parts:
            save_result(path,encode(q.request("send_batch",parts=parts)))
        else:
            path.unlink(missing_ok=True)
    result = pool.Accepted("Принято партий · "+str(accepted))
    result.collected = accepted
    return result


def group(q, directory, call, paused, review, turbo):
    path = directory/"group.pending"
    if path.exists():
        # An older pending envelope cannot tell us which reservations were skipped.
        skip_review = True
        message = weekly.read(path, 8192)
        if not isinstance(message,dict) or set(message) != {"op","plan","week","parts"} or message["op"]!="send_group":
            raise ValueError("Malformed pending group")
        parts = message["parts"]
        if not isinstance(parts,list) or not 1<=len(parts)<=8:
            raise ValueError("Invalid group size")
        names,leases = set(),set()
        for part in parts:
            if not isinstance(part,dict) or set(part)!={"packet","lease","report"}:
                raise ValueError("Invalid saved review")
            q.check(dict(op="send_review",plan=message["plan"],week=message["week"],**part))
            if part["packet"] in names or part["lease"] in leases:
                raise ValueError("Duplicate group entry")
            names.add(part["packet"])
            leases.add(part["lease"])
    else:
        from reviewer import GROUP_SIZE, ReviewDeferred, Reviewer, TIMEOUT
        claim = q.request("claim_group",stream=q.stream,turbo=turbo)
        limit = GROUP_SIZE
        started = time.time()
        ttl = pool.REVIEW_TTL
        if isinstance(review, Reviewer):
            limit = review.allocation()
            if not limit:
                return pool.IDLE
            try:
                reply = call(dict(claim, effort=review.effort or 1, count=limit))
                if isinstance(reply, dict) and "remainingMs" in reply:
                    remaining = reply["remainingMs"]
                    if type(remaining) is not int or not 0 < remaining <= pool.REVIEW_TTL*1000:
                        raise ValueError("Invalid review lease duration")
                    ttl = remaining/1000
                    reply = {k:v for k,v in reply.items() if k!="remainingMs"}
            except cloud.UnsupportedRequest:
                # Older region. Enforce both limits locally even during rollout.
                if limit < GROUP_SIZE:
                    return pool.IDLE
                reply = call(claim)
        else:
            reply = call(claim)
        if reply == {"idle": True}:
            return pool.IDLE
        offers = pinned_offers(q,reply,limit)
        packets = [q.packets[offer["packet"]]["tasks"] for offer in offers]
        parts = []
        if paused() or review.cancelled:
            return ""
        # Sleep, a slow connection or the load gate can cost most of a lease.
        # Leave time for the CLI and submission. Pending replies bypass this guard.
        elapsed = time.time()-started
        if elapsed < 0 or elapsed+TIMEOUT+60 >= ttl:
            raise ReviewDeferred("Бронь заканчивается · ждём новую партию")
        # No server-provided text, review answers, project paths or leases in the prompt.
        selected,answers = review.review_group(weekly.monday().isoformat(),q.plan,packets)
        if (not selected or any(type(i) is not int or not 0<=i<len(offers) for i in selected)
                or selected != sorted(set(selected))):
            raise ValueError("Invalid review selection")
        skip_review = len(selected) < len(offers)
        q.check_answers({"tasks":[t for i in selected for t in packets[i]]},answers)
        offset = 0
        for i in selected:
            offer = offers[i]
            end = offset+len(packets[i])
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
    positions = sum(len(p["report"]) for p in parts)
    result = pool.Accepted("Проверено позиций · "+str(positions))
    result.positions = positions
    result.skip_review = skip_review
    return result


def process(q,directory,call,paused,review,turbo,effort=1,count=1):
    if (directory/"collection.pending").exists():
        return collect_batch(q,directory,call,paused,turbo,effort,count)
    pending = directory/"reviews"
    if not any(directory.glob("*.pending.json")) and review and not review.cancelled:
        if any(pending.glob("*.pending.json")):
            return pool.deliver(q,pending,call,paused,review=review)
        if (pending/"group.pending").exists() or review.available(weekly.monday().isoformat()):
            result = group(q,pending,call,paused,review,turbo)
            if result != pool.IDLE:
                return result
    if effort>1 and q.week != dialogue_pool.PAGE and not any(directory.glob("*.pending.json")):
        return collect_batch(q,directory,call,paused,turbo,effort,count)
    def collect(message):
        if message["op"]=="claim":
            message = dict(message,stream=q.stream,turbo=turbo)
        return call(message)
    result = pool.deliver(q,directory,collect,paused)
    if isinstance(result,pool.Accepted):
        result.collected = 1
    return result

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
    if name == dialogue_pool.PAGE:
        return dialogue_pool.Dialogue()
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
        if (folder/"collection.pending").exists() or any(folder.glob("*.pending.json")):
            return page.name
        if review and ((folder/"reviews/group.pending").exists() or
                       any((folder/"reviews").glob("*.pending.json"))):
            return page.name
    return None


def receipt_summary(root, week, *, verify=None, expressions=False):
    """Local files only. Old acknowledgements have no date or position count."""
    from collections import Counter, defaultdict
    from datetime import datetime, timedelta
    from wordbricks import VERSION
    start = datetime.combine(week, datetime.min.time(), weekly.ZONE)
    end = start + timedelta(days=7)
    groups = defaultdict(dict)
    result = dict(week=week.isoformat(), dateSource="fileMtime+05:00", duplicates=0,
                  byDirection={}, totals={})
    base = root / ("expressions" if expressions else "cloud")
    if root.is_symlink() or base.is_symlink():
        raise ValueError("Unexpected local receipt folder")
    for page in base.glob("*"):
        if page.is_symlink() or not page.is_dir():
            continue
        for profile in page.glob("*"):
            folder = profile/"receipts"
            if profile.is_symlink() or folder.is_symlink() or not folder.is_dir():
                continue
            for path in folder.glob("*.json"):
                if path.is_symlink() or not start.timestamp() <= path.stat().st_mtime < end.timestamp():
                    continue
                row = weekly.read(path, 1024)
                if (not isinstance(row,dict) or set(row)-{"positions"} != {"operation","found","receipt","packet"}
                        or row["operation"] not in ("send","send_batch","send_review","send_group")
                        or not isinstance(row["receipt"],str) or not re.fullmatch("[0-9a-f]{64}",row["receipt"])
                        or not isinstance(row["packet"],str)):
                    raise ValueError("Invalid local receipt")
                prefix = "send_review" if row["operation"] in ("send_review","send_group") else "send"
                if path.name != prefix+"-"+row["packet"]+".json":
                    raise ValueError("Unexpected local receipt name")
                group = groups[page.name,row["operation"],row["receipt"]]
                if row["packet"] in group:
                    if group[row["packet"]][1] != row:
                        raise ValueError("Conflicting local receipts")
                    result["duplicates"] += 1
                else:
                    group[row["packet"]] = (path.stat().st_mtime_ns,row)
    book = queue_page = None
    for (page,op,digest), group in sorted(groups.items()):
        if expressions != (page == dialogue_pool.PAGE):
            raise ValueError("Wrong receipt catalog")
        if not expressions and not page.startswith("b") and book is None:
            # Do not let archive() download or populate a participant's cache.
            book = weekly.Dictionary(data=(root.parent/(VERSION+".zip")).read_bytes())
        if not queue_page or queue_page.week != page:
            queue_page = select(page,book,week)
        rows = [row for _,row in sorted(group.values(),key=lambda item:item[0])]
        if len(rows) > {"send_batch":cloud.BATCH_SIZE, "send_group":8}.get(op,1):
            raise ValueError("Too many local receipts for one submission")
        kind = "reviews" if op in ("send_review","send_group") else "collection"
        matched = verify(queue_page,op,digest,rows) if verify else None
        total = result["totals"].setdefault(kind,Counter())
        total["submissions"] += 1
        for row in rows:
            tasks = queue_page.packets.get(row["packet"],{}).get("tasks",[])
            if (not tasks or type(row["found"]) is not int or not 0 <= row["found"] <= len(tasks)
                    or type(row.get("positions",0)) is not int or row.get("positions",len(tasks)) != len(tasks)):
                raise ValueError("Receipt does not match the pinned packet")
            languages = {t["lang"] for t in tasks}
            if len(languages) != 1:
                raise ValueError("Unexpected mixed-language packet")
            delta = Counter(packets=1,positions=len(tasks),nonempty=row["found"])
            if verify:
                delta["matchedPackets"] = int(bool(matched))
            direction = result["byDirection"].setdefault("en-"+languages.pop(),{})
            direction.setdefault(kind,Counter()).update(delta)
            total.update(delta)
    return result
