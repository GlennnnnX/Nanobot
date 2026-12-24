"""Minimal changes to the earlier offline writer. Never execute any generated text here."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch
from hashlib import sha256
import asyncio,socket
from report4 import runner
from . import packet,apple


def load():
    for line in (packet.HERE/"frozen.sha256").read_text().splitlines():
        digest,name=line.split("  ")
        if sha256((packet.ROOT/name).read_bytes()).hexdigest()!=digest:
            raise ValueError(name)
    return packet.jobs()


if __name__=="__main__":
    if not __debug__:raise SystemExit("Enable assertions")
    p=ArgumentParser()
    p.add_argument("--collect",action="store_true")
    p.add_argument("--through",type=int,choices=(1,2,3),default=3)
    args=p.parse_args()
    runner.logger.remove()
    assert packet.LIMIT==runner.LIMIT
    dest=packet.WORK/"responses"
    jobs=[x for x in load()if x["block"]<=args.through]
    runner.OUT=packet.OUT
    runner.jobs=lambda:jobs
    runner.local=apple.model
    with patch.object(socket.socket,"connect",runner.offline),patch.object(socket,"getaddrinfo",runner.offline):
        print("Frozen requests",len(jobs),"in",args.through,"blocks",flush=True)
        folder=Path("work.nosync/grounding")if args.collect else None
        asyncio.run(runner.run(folder,dest))
