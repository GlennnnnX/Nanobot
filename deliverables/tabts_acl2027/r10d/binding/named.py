"""Apply the same two frozen cell readers and input limits to controlled language."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import limits,reader,record,tokens
from .exact import entries


def requests(home,split):
    yield from entries(split,home)


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("home",type=Path)
    p.add_argument("dest",type=Path)
    p.add_argument("split",choices=("test","dev"))
    p.add_argument("reader",choices=(*reader.READERS,"limits","lengths"))
    p.add_argument("--models",type=Path)
    a=p.parse_args()
    a.dest.mkdir(parents=True,exist_ok=True)
    with patch.object(limits,"load_keys",requests),patch.object(tokens,"load_keys",requests),\
            patch.object(record,"load_keys",requests),patch.object(reader,"load_keys",requests):
        if a.reader=="limits":
            limits.collect(a.home,a.models,a.dest/"limits.json")
        elif a.reader=="lengths":
            tokens.collect(a.home,a.models,a.dest)
        elif a.models:
            record.collect(a.home,a.dest,a.split,a.reader,a.models)
        else:
            record.finalize(a.home,a.dest,a.split,a.reader)
