"""Exercise real Tk controls, without opening a browser."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import developer

finished = []


def ready(root, consent, block, run, send, log):
    root.after(30000, root.destroy)
    assert not consent.get()
    assert send.instate(["disabled"])
    block.set(0)
    run.invoke()

    def check():
        if run.instate(["disabled"]):
            root.after(100, check)
            return
        text = log.get("1.0","end")
        if not consent.get():
            assert "Участие выключено" in text and send.instate(["disabled"]), text
            consent.set(True)
            run.invoke()
            root.after(100,check)
        else:
            assert "проверено пар" in text and send.instate(["!disabled"]), text
            finished.append(True)
            root.destroy()
    root.after(100,check)


developer.main(ready)
assert finished
