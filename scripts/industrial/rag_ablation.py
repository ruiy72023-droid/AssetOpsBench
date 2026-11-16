"""Common corpus/applicability; retrieval mode changes only in this baseline."""
import json
from industrial_agent.rag.client import RagClient


class ModeRagClient(RagClient):
    def __init__(self,mode,**kwargs):
        self.mode=mode
        if mode!='none':super().__init__(**kwargs)
    def search(self,asset,query,*,top_k=16):
        if self.mode=='none':return {'status':'INSUFFICIENT_EVIDENCE','document_status':'RAG_DISABLED','answer_status':'NOT_VERIFIED','evidence':[],'missing_conditions':[]}
        with self.lock:
            self.process.stdin.write(json.dumps({'asset':asset,'query':query,'top_k':top_k,'mode':self.mode})+'\n');self.process.stdin.flush();response=self._receive()
        if not response['ok']:raise RuntimeError(response)
        return response['result']
    def close(self):
        if self.mode!='none':super().close()
