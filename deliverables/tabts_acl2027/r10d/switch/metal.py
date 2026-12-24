"""Nanobot run with the same local Metal backend as the SQL study."""
import asyncio
from pathlib import Path
from unittest.mock import patch
from .instruction import checked,WORK
from selectqa.apple import model
from local4 import collect

if __name__=="__main__":
    with patch.multiple(collect,local=model,checked=checked):
        asyncio.run(collect.run(Path("work.nosync/grounding"),False,WORK))
