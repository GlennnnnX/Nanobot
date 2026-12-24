"""Run the unchanged local archive comparator with a batch-specific input iterator."""
import asyncio,sys
from unittest.mock import patch
from focus import run,single
from local4 import archive,limited,collect
from . import repeat,scoped

def verify(kind,batch):
    src={"readers":repeat,"focus":run,"single":single,"scoped":scoped}[kind]
    assert batch in repeat.BATCHES and (kind=="readers"or batch.endswith("50"))
    model=repeat.MODELS[batch[:-2]][0]
    with patch.multiple(archive,checked=lambda:src.checked(batch),WORK=src.WORK/batch,OUT=src.OUT/batch,
                        check=limited.check),patch.object(collect,"MODEL",model):
        asyncio.run(archive.replay())

if __name__=="__main__":verify(*sys.argv[1:])
