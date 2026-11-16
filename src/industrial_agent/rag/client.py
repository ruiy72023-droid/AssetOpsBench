import json
from pathlib import Path
import queue
import subprocess
import threading


class RagClient:
    def __init__(self,*,device='cpu',log_path='/tmp/industrial-rag-worker.log',corpus=None):
        root=Path(__file__).resolve().parents[3]
        self.log=Path(log_path).open('a')
        command=['/opt/industrial-envs/env-train/bin/python','-u',str(root/'scripts/industrial/rag_worker.py'),'--device',device]
        if corpus is not None:command+=['--corpus',str(Path(corpus).resolve())]
        self.process=subprocess.Popen(command,
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=self.log,text=True,bufsize=1)
        self.queue=queue.Queue()
        def read():
            for line in self.process.stdout:self.queue.put(line)
            self.queue.put(None)
        self.thread=threading.Thread(target=read,daemon=True);self.thread.start()
        ready=self._receive()
        if not ready.get('ready'):raise RuntimeError('retrieval worker failed to initialize')
        self.metadata=ready
        self.lock=threading.Lock()

    def _receive(self):
        line=self.queue.get(timeout=900)
        if line is None:raise RuntimeError('retrieval worker terminated; inspect component log')
        return json.loads(line)

    def search(self,asset,query,*,top_k=16):
        with self.lock:
            self.process.stdin.write(json.dumps({'asset':asset,'query':query,'top_k':top_k})+'\n');self.process.stdin.flush()
            response=self._receive()
        if not response['ok']:raise RuntimeError(response)
        return response['result']

    def close(self):
        self.process.stdin.close()
        try:self.process.wait(timeout=15)
        except subprocess.TimeoutExpired:self.process.terminate();self.process.wait(timeout=15)
        self.log.close()
