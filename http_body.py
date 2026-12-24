"""Strict bounded HTTP/1.1 response handling, including older CPython releases."""
from http.client import IncompleteRead
import re


def framing(headers, limit):
    # HTTPMessage.items retains duplicate lines. getheader may combine them.
    lengths, encodings = [], []
    for key, value in headers.items():
        if key.lower() == "content-length":
            lengths.append(value.strip(" \t"))
        elif key.lower() == "transfer-encoding":
            encodings.append(value.strip(" \t").lower())
    if encodings and (lengths or encodings != ["chunked"]):
        raise ValueError("Ambiguous HTTP transfer encoding")
    if not lengths:
        return None
    if len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,16}", lengths[0]):
        raise ValueError("Invalid HTTP length")
    size = int(lengths[0])
    if size > limit:
        raise ValueError("Oversized HTTP body")
    return size


def checked_body(response, limit):
    size = framing(response.headers, limit)
    data = response.read(limit + 1)
    if size is not None and len(data) < size:
        # Bounded reads can silently return a prefix at EOF. Preserve the
        # ValueError contract for senders, without retaining partial payloads.
        raise ValueError("Truncated HTTP body") from IncompleteRead(b"", size - len(data))
    if len(data) > limit or size is not None and len(data) != size:
        raise ValueError("Wrong HTTP body size")
    return data
