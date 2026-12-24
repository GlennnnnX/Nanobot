"""Local model backend. The separate pilot uses only an invented schema."""
from hashlib import file_digest
from time import monotonic
from pathlib import Path
from unittest.mock import patch
import socket
from local4.packet import MODEL,WEIGHT,render
from study.runner_replay import offline

def model(folder):
    import llama_cpp
    assert llama_cpp.__version__=="0.3.16"
    src=folder/(MODEL+".gguf")
    with src.open("rb")as f:assert file_digest(f,"sha256").hexdigest()==WEIGHT
    assert llama_cpp.llama_supports_gpu_offload()
    return llama_cpp.Llama(model_path=str(src),n_ctx=4096,n_batch=512,n_gpu_layers=-1,
                           seed=48116,n_threads=2,n_threads_batch=2,verbose=False)

if __name__=="__main__":
    from report4.runner import infer
    with patch.object(socket.socket,"connect",offline),patch.object(socket,"getaddrinfo",offline):
        backend=model(Path("work.nosync/grounding"))
        for criteria in ("busiest week per route","periods without traffic"):
            msg=[dict(role="system",content="Write one DuckDB SQL query for the following request. Output only SQL."),
                 dict(role="user",content="Table: paths(route VARCHAR, visits INTEGER, day DATE). Show "+criteria+
                      " in 2023. Use weekly totals starting on Monday and all matching rows including ties. Weekly groups require at least two active days.")]
            tokens=backend.tokenize(render(msg).encode(),add_bos=False,special=True)
            start=monotonic()
            output=infer(backend,tokens)
            print(output["usage"],output["finish"],round(monotonic()-start,3),flush=True)
