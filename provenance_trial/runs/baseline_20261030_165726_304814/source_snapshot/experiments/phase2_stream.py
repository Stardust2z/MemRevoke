"""Live SSE transport with intervention after first actual content chunk."""
import json
import os
import time
import urllib.request
from datetime import datetime, timezone
from llm_bridge import ModelClient
from memory_store import encode

class IntervenedStreamClient(ModelClient):
    def __init__(self, callback, evidence_file, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.callback, self.evidence_file = callback, evidence_file
        self.evidence = {"callback_executed":False,"raw_sse":[]}
    def request(self, inputs):
        req = super().request(inputs)
        req["stream"] = True
        req["stream_options"] = {"include_usage":True}
        return req
    def complete(self, request):
        headers={"Content-Type":"application/json"}
        key=os.environ.get("MEMREVOKE_API_KEY")
        if key:
            headers["Authorization"]="Bearer "+key
        req=urllib.request.Request(self.endpoint,data=encode(request).encode("utf-8"),headers=headers)
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.evidence["request_started_utc"]=datetime.now(timezone.utc).isoformat()
        self.evidence["monotonic_started"]=time.perf_counter()
        parts,finish,usage=[],None,None
        try:
            with opener.open(req,timeout=self.timeout) as response:
                for raw in response:
                    line=raw.decode("utf-8").strip()
                    if not line.startswith("data:"):
                        continue
                    data=line[5:].strip()
                    if data=="[DONE]":
                        self.evidence["done_received_utc"]=datetime.now(timezone.utc).isoformat()
                        break
                    chunk=json.loads(data)
                    self.evidence["raw_sse"].append(chunk)
                    if chunk.get("usage"):
                        usage=chunk["usage"]
                    for choice in chunk.get("choices",[]):
                        content=choice.get("delta",{}).get("content")
                        if content:
                            parts.append(content)
                            if not self.evidence["callback_executed"]:
                                self.evidence["first_content_utc"]=datetime.now(timezone.utc).isoformat()
                                self.evidence["intervention"]=self.callback()
                                self.evidence["callback_executed"]=True
                                self.evidence["intervention_finished_utc"]=datetime.now(timezone.utc).isoformat()
                        if choice.get("finish_reason"):
                            finish=choice["finish_reason"]
            self.evidence["response_finished_utc"]=datetime.now(timezone.utc).isoformat()
            if not self.evidence["callback_executed"]:
                raise RuntimeError("No actual streamed content; in-flight intervention not demonstrated")
            return {"model":self.model,"choices":[{"message":{"role":"assistant","content":"".join(parts)},
                                                   "finish_reason":finish}],"usage":usage,
                    "transport":"normalized_sse; original chunks retained separately"}
        finally:
            self.evidence_file.write_text(json.dumps(self.evidence,ensure_ascii=False,indent=2),encoding="utf-8")
