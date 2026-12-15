"""Reproducible, self-contained browser contributor. No remote code, installer or SDK at runtime."""
from datetime import timedelta
import base64
import html
import hashlib
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import weekly
import cloud
import cloud_stream
from wordbricks import encode,sha


def tasks():
    bank = cloud_stream.words()
    book = weekly.Dictionary()
    pages = {}
    for i in range(cloud.WEEKS):
        q=cloud_stream.queue(book,weekly.START+timedelta(weeks=i))
        packets={}
        for name,packet in q.packets.items():
            if name in q.excluded:
                continue
            rows=[]
            for job in packet["tasks"]:
                en,ru,lang = (job[k] for k in ("en","ru","lang"))
                if job.get("kind") in ("base","form") and lang=="ru":
                    ru=""
                if not re.fullmatch("[a-z]{3,28}",en) or lang not in ("de","fr","ru"):
                    raise ValueError("Review new reference language or word")
                rows.append([en,ru,lang])
            packets[name]=[sha(encode(packet)),rows]
        pages[q.week]=[q.plan,q.stream,packets]
    # Discovery pages all consist of four simple English anchors per packet.
    for i in range(cloud_stream.PAGE_COUNT):
        q=cloud_stream.Page(f"b{i:03}",bank)
        packets={}
        for name,p in q.packets.items():
            if len(p["tasks"])!=4:
                raise ValueError("Update the browser batch format")
            packets[name]=[sha(encode(p)),[j["en"] for j in p["tasks"]]]
        pages[q.week]=[q.plan,q.stream,packets]
    return pages


def digest(script):
    return "'sha256-"+base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()+"'"


def generate():
    web = ROOT/"web"
    script = (web/"volunteer.js").read_text(encoding="utf-8")
    host = (web/"volunteer_host.js").read_text(encoding="utf-8")
    style = (web/"volunteer.css").read_text(encoding="utf-8")
    catalog = encode(tasks()).decode().replace("<",r"\u003c").replace(">",r"\u003e").replace("&",r"\u0026")
    image = base64.b64encode((ROOT/"brand/icon.png").read_bytes()).decode()
    html_body = (web/"volunteer.html").read_text(encoding="utf-8").replace("@ICON@",image)
    meta = ('<meta charset="utf-8"><meta name="referrer" content="no-referrer">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">')
    child = (f'<!doctype html><html lang="ru"><head>{meta}<style>{style}</style></head><body>{html_body}'
             f'<script type="application/json" id="tasks">{catalog}</script><script>{script}</script></body></html>')
    frame = "body{margin:0;background:#152449}iframe{border:0;width:100%;height:100vh;display:block}"
    endpoints = " ".join("https://"+h+cloud.ROUTE for h in (cloud.HOST,cloud.SECONDARY))
    policy = (f"default-src 'none'; frame-src 'self' about:; base-uri 'none'; form-action 'none'; "
              f"connect-src {endpoints} {weekly.API}; img-src data:; script-src {digest(script)} {digest(host)}; "
              f"style-src {digest(frame)} {digest(style)}")
    deny = "; ".join(key+" 'none'" for key in ("camera","microphone","geolocation","clipboard-read",
                             "clipboard-write","display-capture","usb","serial","payment","fullscreen"))
    return (f'<!doctype html><html lang="ru"><head>{meta}<title>WordBricks · Помочь словарю</title>'
            f'<meta http-equiv="Content-Security-Policy" content="{policy}"><style>{frame}</style></head>'
            f'<body><iframe title="WordBricks" sandbox="allow-scripts" referrerpolicy="no-referrer" allow="{deny}" '
            f'srcdoc="{html.escape(child,quote=True)}"></iframe><script>{host}</script></body></html>').encode()


if __name__ == "__main__":
    data = generate()
    dest = Path(sys.argv[1])
    dest.write_bytes(data)
    print(dest.name, len(data), sha(data))
