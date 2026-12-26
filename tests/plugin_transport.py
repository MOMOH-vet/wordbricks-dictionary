"""Optional direct transport comparison, with no model calls, accounts or project access.

Use a disposable Python 3.12 environment with mcp==1.30.0. The stdio research
server owns only one read-only lookup tool. Do not ship it in the plugin.
"""
import argparse
import asyncio
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "plugins/wordbricks/skills/wordbricks-localize/scripts/wb.py"
TERMS = dict(ru="яблоко", en="apple", fr="pomme", uz="olma", de="Apfel", ja="りんご", kk="алма")
QUERIES = [{"from":a, "to":b, "text":word, "concept":"apple"}
           for a,word in TERMS.items() for b in TERMS if a != b]


def serve():
    from mcp.server.fastmcp import FastMCP
    from mcp.types import ToolAnnotations
    sys.path.append(str(HELPER.parent))
    import wb
    lib, core, _ = wb.runtime(ROOT)
    server = FastMCP("wordbricks-local-test", log_level="ERROR")

    @server.tool(structured_output=False, annotations=ToolAnnotations(
        readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False))
    def lookup(queries: list[dict]) -> str:
        """Query local UI and Core by from, to, text and optional sense or concept."""
        return lib.encode(wb.batch(lib, core, queries)).decode()

    server.run(transport="stdio")


def cli(queries):
    proc = subprocess.run([sys.executable, "-I", "-B", "-S", HELPER, "--sdk", ROOT, "batch"],
                          input=json.dumps(queries).encode(), capture_output=True, check=True, timeout=20)
    return json.loads(proc.stdout)


def elapsed(start):
    return round((perf_counter() - start) * 1000, 2)


def verify(rows):
    assert len(rows) == len(QUERIES) == 42
    for query, row in zip(QUERIES, rows):
        assert (row["from"], row["to"]) == (query["from"], query["to"])
        assert row["core"][0]["translation"] == TERMS[query["to"]]


async def measure():
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    times = {}
    start = perf_counter()
    expected = cli(QUERIES)
    times["cliBatch42"] = elapsed(start)
    verify(expected)
    start = perf_counter()
    singles = []
    for q in QUERIES:
        tick = perf_counter()
        singles.extend(cli([q]))
        if len(singles)==1:
            times["cliOne"] = elapsed(tick)
    times["cliSeparate42"] = elapsed(start)
    assert singles == expected
    params = StdioServerParameters(command=sys.executable,
                    args=["-I", "-B", str(Path(__file__).resolve()), "--serve"], cwd=ROOT)
    start = perf_counter()
    async with stdio_client(params) as pipes, ClientSession(*pipes) as session:
        await session.initialize()
        tools = (await session.list_tools()).tools
        assert [tool.name for tool in tools] == ["lookup"] and tools[0].annotations.readOnlyHint

        async def remote(queries):
            reply = await session.call_tool("lookup", {"queries":queries})
            assert not reply.isError and len(reply.content) == 1
            return json.loads(reply.content[0].text)

        times["mcpReady"] = elapsed(start)
        first = await remote(QUERIES[:1])
        times["mcpColdOne"] = elapsed(start)
        assert first == expected[:1]
        tick = perf_counter()
        assert await remote(QUERIES) == expected
        times["mcpFirstBatchAfterOne"] = elapsed(tick)
        # Now all 42 resolvers have been touched. Time both warm cases
        # against the same indexes instead of warming only the singles.
        tick = perf_counter()
        assert await remote(QUERIES) == expected
        times["mcpWarmBatch42"] = elapsed(tick)
        tick = perf_counter()
        actual, hot = [], []
        for query in QUERIES:
            before = perf_counter()
            actual.extend(await remote([query]))
            hot.append(elapsed(before))
        times["mcpWarmSeparate42"] = elapsed(tick)
        times["mcpWarmOne"] = median(hot)
        assert actual == expected
        rejected = await session.call_tool("lookup", {"queries":[{"from":"ru","to":"ja","text":"a","path":"."}]})
        assert rejected.isError
    start = perf_counter()
    async with stdio_client(params) as pipes, ClientSession(*pipes) as session:
        await session.initialize()
        await session.list_tools()
        reply = await session.call_tool("lookup", {"queries":QUERIES})
        assert not reply.isError and json.loads(reply.content[0].text) == expected
        times["mcpColdBatch42"] = elapsed(start)
    return times


async def compare(blocks):
    results = [await asyncio.wait_for(measure(), timeout=180) for _ in range(blocks)]
    report = {}
    for key in results[0]:
        values = [r[key] for r in results]
        report[key] = [min(values), median(values), max(values)]
    print(json.dumps({"unit":"ms","order":["min","median","max"],"blocks":blocks,
                      "directions":len(QUERIES), "timings":report}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--blocks", type=int, default=3, choices=range(1,11))
    args = parser.parse_args()
    if args.serve:
        serve()
    else:
        asyncio.run(compare(args.blocks))
