"""WordBricks cloud participation. The transport never accepts a URL or a task from the network."""
from datetime import timedelta
from http_body import checked_body
import http.client
from pathlib import Path
import re
import secrets
import ssl
import time

import dialogue_pool
import instance
import pool
import weekly
from diagnostics import SDK
from wordbricks import encode, sha, save_result

HOST = "us-central1-wordbricks-87497.cloudfunctions.net"
SECONDARY = "europe-west1-wordbricks-87497.cloudfunctions.net"
ROUTE = "/dictionaryDiscussion"
WEEKS = 8
PERIOD = 900
EFFORTS = (1, 2, 10, 20, 100)
BATCH_SIZE = 20
PROGRAM = [(weekly.START, {"de":224, "fr":2})]
TEAM = {**{str(i):("de",) for i in range(1,8)}, "8":("fr",)}


def queue(book, week):
    if not weekly.START <= week < weekly.START + timedelta(weeks=WEEKS):
        raise ValueError("Update the published task catalog")
    # Reserve the head for existing numbered assignments and work from the tail.
    return pool.Queue(book, week, program=PROGRAM, team=TEAM, reverse=True)


def plans(book):
    output, seen = {}, set()
    for i in range(WEEKS):
        week = weekly.START + timedelta(weeks=i)
        q = queue(book, week)
        for b in [*weekly.plan(book, week).values(), *q.original.values()]:
            for task in b["tasks"]:
                ticket = weekly.ticket(task)
                if ticket in seen:
                    raise ValueError("Overlapping cloud and numbered plans")
                seen.add(ticket)
        output[q.week] = dict(plan=q.plan, packets={name: [sha(encode(b)), len(b["tasks"])]
                                                    for name,b in q.packets.items()})
    return output


def device():
    path = instance.home() / "contributor.json"
    if not path.exists():
        weekly.write_once(path, secrets.token_hex(32))
    value = weekly.read(path, 128)
    if not isinstance(value,str) or not re.fullmatch("[a-f0-9]{64}",value):
        raise ValueError("Invalid local installation")
    return value


def scope():
    return [HOST, SECONDARY, ROUTE, sha(device().encode()), weekly.DIGEST]


def post(msg, installation):
    # Rotate routing IDs weekly. Keep one pseudonym for each page across Mondays.
    day_key = sha(encode([installation,msg["week"],"wordbricks-queue-v1"]))
    body = dict(action="contributeV1", device=day_key, stamp=int(time.time()*1000), message=msg)
    # Outside the signed receipt material. The queue rechecks the original
    # owner, lease, packet and assignment before accepting an offline result.
    if msg["op"] in ("send","send_batch","send_review","send_group"):
        body["recover"] = True
    raw = encode(dict(data=body))
    if len(raw) > (8192 if msg["op"] in ("send_group","send_batch") else pool.MAX_BODY):
        raise ValueError("Queue request too large")
    context = ssl.create_default_context()
    if Path("/etc/ssl/cert.pem").is_file():
        context.load_verify_locations("/etc/ssl/cert.pem")
    try:
        return exchange(HOST, raw, context)
    except (OSError, http.client.HTTPException):
        # Same message, pseudonym and timestamp. Both regions share the same
        # transaction, so losing the reply cannot turn a retry into another job.
        return exchange(SECONDARY, raw, context)


class UnsupportedRequest(ValueError):
    """An older region may not understand the optional route capability."""


def exchange(host, raw, context):
    conn = http.client.HTTPSConnection(host, timeout=25, context=context)
    try:
        conn.request("POST", ROUTE, body=raw, headers={"Content-Type":"application/json",
                     "Accept-Encoding":"identity","User-Agent":f"WordBricks-Dictionary/{SDK}"})
        response = conn.getresponse()
        if response.status == 400:
            raise UnsupportedRequest("Unsupported queue request")
        if response.status in (500,502,503,504):
            raise ConnectionError("Transient queue outage")
        if response.status != 200 or response.getheader("Content-Encoding","identity") != "identity":
            raise ValueError("Cloud service unavailable")
        reply = pool.decode(checked_body(response, pool.MAX_BODY))
        if set(reply) != {"result"} or not isinstance(reply["result"],dict):
            raise ValueError("Invalid cloud response")
        result = reply["result"]
        if result == {"expired":True}:
            raise pool.Conflict("Expired lease")
        return result
    finally:
        conn.close()


def pulse(root, scope, stage):
    """Optional queue liveness only. Never create an installation or claim work."""
    import cloud_stream
    if stage not in ("waiting","reviewing","collecting","checking","load","retry","limit","peer"):
        raise ValueError("Unknown participation state")
    if (not scope or weekly.enabled(root)!=weekly.CLOUD or
            not (instance.home()/"contributor.json").is_file() or weekly.resume_scope(root)!=scope):
        return False
    return post(dict(op="pulse", week=weekly.monday().isoformat(), plan=cloud_stream.BANK,
                     stage=stage), device()) == {"ok": True}


class Status(str):
    def __new__(cls, text, seconds, collected=0, stage="waiting"):
        item = super().__new__(cls, text)
        item.stage = stage
        item.seconds = seconds
        item.collected = collected
        return item


def tick(root, paused, checkpoint, *, review, scope, turbo=False, effort=1, count=None):
    import cloud_stream
    from reviewer import ReviewDeferred, RepeatReview
    if type(effort) is not int or effort not in EFFORTS:
        raise ValueError("Invalid effort")
    if count is None:
        count = min(effort,BATCH_SIZE)
    if type(count) is not int or not 1<=count<=min(effort,BATCH_SIZE):
        raise ValueError("Invalid request size")
    week = weekly.monday()
    if week<weekly.START or paused():
        return ""
    book = weekly.Dictionary(checkpoint=checkpoint)
    installation = device()
    if scope is not None and scope != weekly.resume_scope(root):
        raise ValueError("Contributor profile changed")
    profile = sha(installation.encode())[:16]
    base = root / "cloud"
    cursor = base / (profile+".json")
    checking = bool(review and not review.cancelled)
    # Keep pending replies and cursors readable after rolling back to a word-only client.
    expressions = root / "expressions"
    if expressions.is_symlink():
        raise ValueError("Unexpected expression folder")
    cooldown = expressions / (profile+".skip")
    page = cloud_stream.pending_page(base,profile,checking)
    if page is None:
        page = cloud_stream.pending_page(expressions,profile,checking)
        if page is not None and page != dialogue_pool.PAGE:
            raise ValueError("Unknown expression page")
    directory = None
    def call(msg):
        if paused() or weekly.monday()!=week or (scope is not None and scope!=weekly.resume_scope(root)):
            raise ValueError("Inactive cloud session")
        response = post(msg,installation)
        if msg["op"] in ("send","send_review") and response == {"receipt":sha(encode(msg))}:
            count = (sum(a is not None for a in msg["report"]["items"]) if msg["op"]=="send"
                     else sum(a is not None for a in msg["report"]))
            weekly.write_once(directory/"receipts"/(msg["op"]+"-"+msg["packet"]+".json"),
                              dict(packet=msg["packet"],operation=msg["op"],found=count,**response))
        return response
    can_review = checking and review.available(week.isoformat())
    skip = ""
    if page is None:
        skip = weekly.read(cursor,64) if can_review and cursor.exists() else ""
        if skip:
            cloud_stream.select(skip,book,week)
        route = dict(op="route",week=week.isoformat(),plan=cloud_stream.BANK,
                     review=bool(can_review),skip=skip or "")
        # Give the word stream a turn after dialogue. Only advertise support
        # for research if this installation can take an independent check.
        words_only = cooldown.exists()
        request = route if words_only else dict(route, dialogue=dialogue_pool.PLAN)
        try:
            reply = call(dict(request, resolve=True) if can_review else request)
        except UnsupportedRequest:
            reply = call(route)
        if words_only:
            cooldown.unlink(missing_ok=True)
        if reply=={"idle":True}:
            if skip:
                cursor.unlink(missing_ok=True)
            if checking and not can_review:
                return Status("Лимит ИИ до полуночи по Ташкенту · сбор включён",
                              180 if turbo else PERIOD, stage="limit")
            return Status("Облако · ждём задания", 180 if skip or turbo else PERIOD, stage="peer" if skip else "waiting")
        if not isinstance(reply,dict) or set(reply)!={"page"}:
            raise ValueError("Unexpected queue route")
        page=reply["page"]
    q = cloud_stream.select(page,book,week)
    dialogue = page == dialogue_pool.PAGE
    if dialogue:
        base = expressions
        save_result(cooldown, b"1")
    directory = base / q.week / profile
    if any(path.is_symlink() for path in (base,directory.parent,directory,directory/"reviews",directory/"receipts")):
        raise ValueError("Unexpected queue folder")
    try:
        # When the router falls back to the same unfinished page, use this turn
        # for collection instead of reclaiming the known blocked reservation.
        result = cloud_stream.process(q,directory,call,paused,None if page==skip else review,turbo,effort,count)
    except RepeatReview as refusal:
        if not dialogue:
            save_result(cursor, encode(page))
        return Status(str(refusal),180,stage="peer")
    except ReviewDeferred as refusal:
        return Status(str(refusal),180)
    if can_review and result and not dialogue:
        if (result==pool.IDLE and page != skip) or getattr(result,"skip_review",False):
            save_result(cursor, encode(page))
        else:
            cursor.unlink(missing_ok=True)
    if not result:
        return ""
    reviewed = len(list((directory/"receipts").glob("send_review-*.json")))
    received = len(list((directory/"receipts").glob("send-*.json")))
    title = "Пачка "+str(int(page[1:])+1) if page.startswith("b") else "План "+page
    if dialogue:
        title = "Выражения"
    text = f"{title} · сдано {received} · проверено {reviewed}"
    if getattr(result,"positions",0):
        text += f" · принято позиций ИИ {result.positions}"
    if result == pool.IDLE:
        text += " · ждём задания"
    elif not isinstance(result,pool.Accepted):
        text += " · " + result
    limited = review and not review.cancelled and not review.available(week.isoformat())
    if limited:
        text += " · лимит ИИ"
    # Two machines can share an IP. Pace even fast mode under the network guard.
    delay = PERIOD
    if isinstance(result,pool.Accepted) and (turbo or can_review):
        delay = 80 if can_review else 60
    elif result == pool.IDLE and can_review:
        delay = 180
    collected = getattr(result,"collected",0)
    if collected > 1:
        text += f" · принято за раз {collected}"
    stage = "limit" if limited else "peer" if result==pool.IDLE and can_review else "waiting"
    return Status(text, delay, collected, stage)
