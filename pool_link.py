"""Explicitly paired local pilot. No database credential or project data on the wire."""
import hashlib
from http_body import checked_body
import hmac
import http.client
import re
import secrets
import time

import weekly
from pool import Conflict, IDLE, MAX_BODY, Queue, decode
from wordbricks import encode, sha

ROUTE = "/weekly/v1"


def signature(secret, nonce, data):
    return hmac.new(bytes.fromhex(secret), nonce.encode("ascii") + b"\0" + data, hashlib.sha256).hexdigest()


def identity(secret):
    return sha(bytes.fromhex(secret))


def credentials(root):
    invite = weekly.read(weekly.invitation(root), 1024)
    if (not isinstance(invite, dict) or set(invite) - {"review"} != {"week", "secret", "port"}
            or invite.get("review", True) is not True
            or not isinstance(invite["secret"], str) or not re.fullmatch("[0-9a-f]{64}", invite["secret"])
            or type(invite["port"]) is not int or not 1024 <= invite["port"] <= 65535
            or invite["week"] != weekly.monday().isoformat()):
        raise ValueError("Inactive pilot")
    return invite


def post(port, secret, msg):
    raw = encode(msg)
    if len(raw) > MAX_BODY:
        raise ValueError("Oversized submission")
    nonce = str(int(time.time())) + "-" + secrets.token_hex(16)
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        conn.request("POST", ROUTE, body=raw, headers={
            "Content-Type": "application/json", "X-Member": identity(secret),
            "X-Nonce": nonce, "X-Signature": signature(secret, nonce, raw)})
        response = conn.getresponse()
        result = checked_body(response, MAX_BODY)
        proof = response.getheader("X-Receipt", "")
        if (len(result) > MAX_BODY or not re.fullmatch("[a-f0-9]{64}", proof)
                or not hmac.compare_digest(proof, signature(secret, nonce, str(response.status).encode()+result))):
            raise ValueError("Unconfirmed delivery")
        if response.status == 409:
            raise Conflict("Rejected delivery")
        if response.status != 200:
            raise ValueError("Queue unavailable")
        return decode(result)
    finally:
        conn.close()


def tick(root, paused, checkpoint, program, *, review=None):
    invite = credentials(root)
    queue = Queue(weekly.Dictionary(checkpoint=checkpoint), weekly.monday(), program=program)
    if queue.week != invite["week"]:
        return "Проверьте приглашение"
    directory = root / "outbox" / queue.week / identity(invite["secret"])
    def call(msg):
        return post(invite["port"], invite["secret"], msg)

    return process(queue, directory, call, paused, review if invite.get("review") else None)


def process(queue, directory, call, paused, review):
    from pool import deliver
    if review is not None and getattr(review,"cancelled",False) is not True and not any(directory.glob("*.pending.json")):
        pending = directory / "reviews"
        if any(pending.glob("*.pending.json")) or review.available(queue.week):
            result = deliver(queue, pending, call, paused, review=review)
            if result != IDLE:
                return result
    return deliver(queue, directory, call, paused)
