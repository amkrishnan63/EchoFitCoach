import json, time
def now_ts(): return time.time()
def make_msg(t, source, payload=None):
    return {"type": t, "ts": now_ts(), "source": source, "payload": payload or {}}
def encode_jsonl(msg): return (json.dumps(msg) + "\n").encode("utf-8")
def safe_type(msg): return str(msg.get("type",""))
def safe_payload(msg): return msg.get("payload") if isinstance(msg.get("payload"), dict) else {}
