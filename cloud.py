"""WordBricks cloud participation. The transport never accepts a URL or a task from the network."""
from datetime import timedelta
import http.client
from pathlib import Path
import re
import secrets
import ssl
import time

import instance
import pool
import pool_link
import weekly
from diagnostics import SDK
from wordbricks import encode, sha, save_result

HOST = "us-central1-wordbricks-87497.cloudfunctions.net"
SECONDARY = "europe-west1-wordbricks-87497.cloudfunctions.net"
ROUTE = "/dictionaryDiscussion"
WEEKS = 8
PERIOD = 900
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
    # Only send a week-specific random pseudonym over verified HTTPS.
    day_key = sha(encode([installation,msg["week"],"wordbricks-queue-v1"]))
    raw = encode(dict(data=dict(action="contributeV1", device=day_key,
                                stamp=int(time.time()*1000), message=msg)))
    if len(raw) > pool.MAX_BODY:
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


def exchange(host, raw, context):
    conn = http.client.HTTPSConnection(host, timeout=25, context=context)
    try:
        conn.request("POST", ROUTE, body=raw, headers={"Content-Type":"application/json",
                     "Accept-Encoding":"identity","User-Agent":f"WordBricks-Dictionary/{SDK}"})
        response = conn.getresponse()
        if response.status in (500,502,503,504):
            raise ConnectionError("Transient queue outage")
        if response.status != 200 or response.getheader("Content-Encoding","identity") != "identity":
            raise ValueError("Cloud service unavailable")
        reply = pool.decode(response.read(pool.MAX_BODY+1))
        if set(reply) != {"result"} or not isinstance(reply["result"],dict):
            raise ValueError("Invalid cloud response")
        result = reply["result"]
        if result == {"expired":True}:
            raise pool.Conflict("Expired lease")
        return result
    finally:
        conn.close()


class Status(str):
    def __new__(cls, text, seconds):
        item = super().__new__(cls, text)
        item.seconds = seconds
        return item


def tick(root, paused, checkpoint, *, review, scope):
    week = weekly.monday()
    if week >= weekly.START + timedelta(weeks=WEEKS):
        return Status("Облачный план завершён · Проверьте обновление SDK", 21600)
    q = queue(weekly.Dictionary(checkpoint=checkpoint),week)
    installation = device()
    if scope is not None and scope != weekly.resume_scope(root):
        raise ValueError("Contributor profile changed")
    directory = root / "cloud" / q.week / sha(installation.encode())[:16]
    def call(msg):
        if paused() or weekly.monday()!=week or (scope is not None and scope!=weekly.resume_scope(root)):
            raise ValueError("Inactive cloud session")
        response = post(msg,installation)
        if msg["op"].startswith("send") and response == {"receipt":sha(encode(msg))}:
            count = (sum(a is not None for a in msg["report"]["items"]) if msg["op"]=="send"
                     else sum(a is not None for a in msg["report"]))
            weekly.write_once(directory/"receipts"/(msg["op"]+"-"+msg["packet"]+".json"),
                              dict(packet=msg["packet"],operation=msg["op"],found=count,**response))
        return response
    result = pool_link.process(q,directory,call,paused,review)
    if not result:
        return ""
    reviewed = len(list((directory/"receipts").glob("send_review-*.json")))
    received = len(list((directory/"receipts").glob("send-*.json")))
    text = f"Облако · сдано {received} · проверено {reviewed}"
    if result == pool.IDLE:
        text += " · ждём задания"
    elif not isinstance(result,pool.Accepted):
        text += " · " + result
    if review and getattr(review,"cancelled",False) is not True and not review.available(q.week):
        text += " · лимит ИИ"
    return Status(text, 25 if isinstance(result,pool.Accepted) and review else PERIOD)
