import datetime as dt
import hashlib
import http.client
import json
from pathlib import Path
import random
import re
import shutil
import socket
import subprocess
import tempfile
import time
import tomllib

root = Path.cwd()
scratch = Path(__file__).parent
dest = root / "evals/runs/2026-11-22-ubatch-visible"
config_path = root / "config.local.toml"
config = tomllib.loads(config_path.read_text())["local_models"]
names = ["TwIL-8B-Q8_0-verbose.gguf", "Qwen3.8-27B-UD-IQ3_XXS.gguf"]
binary = shutil.which(config["executable"])
opener = "Use the synthetic freight register below as your only source. Answer with the color word alone."
colors = ["amber", "blue", "green", "red", "purple", "yellow", "silver", "orange"]
def fixture(idx):
    rng = random.Random(4180 + idx)
    lines = []
    keys = []
    for i in range(112):
        color = rng.choice(colors)
        keys.append(color)
        lines.append(f"Depot {i:03d} | crate seal: {color} | carrier: {rng.choice(['River','Field','Stone','Grove'])} | dispatch window: day {rng.randint(10,29)} | inspection: logged.")
    a, b = rng.sample(range(10, 102), 2)
    fresh = [{"role":"system","content":opener}, {"role":"user","content":"Freight register\n" + "\n".join(lines) + f"\nWhat color is the crate seal at depot {a:03d}?"}]
    follow = f"In that same register, what color is the crate seal at depot {b:03d}? Answer with the color word alone."
    return fresh, follow, keys[a], keys[b]

def utc():
    return dt.datetime.now(dt.timezone.utc).isoformat()

def state():
    def output(*args):
        return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT, timeout=8).strip()
    return {"power": output("/usr/bin/pmset","-g","batt").splitlines()[0],
            "pressure": int(output("/usr/sbin/sysctl","-n","kern.memorystatus_vm_pressure_level")),
            "swap": output("/usr/sbin/sysctl","-n","vm.swapusage"),
            "thermal": output("/usr/bin/pmset","-g","therm")}

def record(row):
    row["utc"] = utc()
    with (dest/"records.jsonl").open("a") as f:
        f.write(json.dumps(row,ensure_ascii=False) + "\n")

def json_request(conn, method, route):
    conn.request(method, route, body=b"" if method == "POST" else None)
    response = conn.getresponse()
    raw = response.read()
    if response.status != 200:
        raise RuntimeError(f"{route}: HTTP {response.status}, {raw[:300]!r}")
    return json.loads(raw)

def chat(conn, model, messages):
    payload = {"model":model, "messages":messages, "stream":True, "max_tokens":48, "temperature":0,
               "seed":90210, "cache_prompt":True, "id_slot":0}
    body = json.dumps(payload,ensure_ascii=False).encode()
    # Each measured turn opens its own connection. The reusable model state is
    # the server's slot and survives closing HTTP after the preceding request.
    conn.close()
    t0 = time.perf_counter()
    conn.request("POST","/v1/chat/completions",body,{"Content-Type":"application/json","Connection":"close"})
    response = conn.getresponse()
    if response.status != 200:
        raise RuntimeError(f"chat HTTP {response.status}: {response.read()[:360]!r}")
    text_parts = []
    first_delta = first_visible = None
    timing = {}
    reasoning = 0
    finish = None
    done = False
    for line in response:
        if not line.startswith(b"data:"):
            continue
        data = line[5:].strip()
        if data == b"[DONE]":
            done = True
            continue
        event = json.loads(data)
        if event.get("error"):
            raise RuntimeError(repr(event["error"]))
        if event.get("timings"):
            timing = event["timings"]
        for choice in event.get("choices",[]):
            d = choice.get("delta",{})
            piece = d.get("content") or ""
            reasoning += len(d.get("reasoning_content") or d.get("reasoning") or "")
            if piece:
                elapsed = time.perf_counter()-t0
                if first_delta is None:
                    first_delta = elapsed
                if first_visible is None and piece.strip():
                    first_visible = elapsed
                text_parts.append(piece)
            finish = choice.get("finish_reason") or finish
    if not done or not finish or first_visible is None or not all(k in timing for k in ("cache_n","prompt_n","prompt_ms","predicted_n")):
        raise RuntimeError(f"incomplete stream: {done=} {finish=} {first_visible=} {timing=}")
    return {"first_visible_s":first_visible,"first_text_delta_s":first_delta,"total_s":time.perf_counter()-t0,
            "text":"".join(text_parts),"reasoning_chars":reasoning,"finish_reason":finish,"timings":timing}

def block(path, name, label, size):
    # A fresh scratch slot directory also prevents cross-block slot-file access.
    slotdir = Path(tempfile.mkdtemp(dir=scratch))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port = sock.getsockname()[1]
    args = list(config["args"])
    args[args.index("--port")+1] = str(port)
    args[args.index("--slot-save-path")+1] = str(slotdir)
    argv = [binary,"-m",str(path),*args,"--reasoning","off","--ubatch-size",str(size),"--verbosity","4"]
    logpath = scratch / f"{name}-{label}.log"
    start_state = state()
    if "AC Power" not in start_state["power"] or start_state["pressure"] >= 4:
        raise RuntimeError(f"host unavailable for measurement: {start_state}")
    with logpath.open("w") as log:
        proc = subprocess.Popen(argv,stdout=log,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL)
        try:
            deadline = time.monotonic()+200
            while time.monotonic()<deadline and proc.poll() is None:
                probe = http.client.HTTPConnection("127.0.0.1",port,timeout=2)
                try:
                    json_request(probe,"GET","/health")
                    break
                except (OSError,RuntimeError,http.client.HTTPException):
                    time.sleep(.35)
                finally:
                    probe.close()
            else:
                raise RuntimeError(f"server startup failure, see {logpath}")
            conn = http.client.HTTPConnection("127.0.0.1",port,timeout=180)
            try:
                models = json_request(conn,"GET","/v1/models")["data"]
                props = json_request(conn,"GET","/props")
                match = re.search(r"\bn_ubatch\s*[=:]\s*(\d+)", logpath.read_text(errors="replace"))
                if (match and int(match[1])!=size) or Path(props.get("model_path","")).name!=name or props["total_slots"]!=1:
                    raise RuntimeError(f"unexpected server identity/size: {props.get('model_path')} {match} {props.get('total_slots')}")
                model = models[0]["id"]
                record({"kind":"block_start","model":name,"block":label,"ubatch":size,"effective_ubatch":int(match[1]) if match else None,"served_id":model,
                        "server_build":props.get("build_info"),"slot_ctx":props.get("default_generation_settings",{}).get("n_ctx"),
                        "host_state":start_state})
                print(f"{name} {label} startup ubatch {size}, log reports {match[1] if match else 'unavailable'}, warming",flush=True)
                for i in range(7):
                    fresh, follow, gold1, gold2 = fixture(i)
                    erased = json_request(conn,"POST","/slots/0?action=erase")
                    answer = None
                    for kind,gold in [("fresh",gold1),("follow_up",gold2)]:
                        messages = fresh if kind=="fresh" else fresh+[{"role":"assistant","content":answer},{"role":"user","content":follow}]
                        res = chat(conn,model,messages)
                        answer = res["text"]
                        correct = answer.strip().strip(".").casefold()==gold
                        t = res["timings"]
                        valid_cache = t["cache_n"]==0 if kind=="fresh" else t["cache_n"]>0
                        record({"kind":"sample","model":name,"block":label,"ubatch":size,"pair":i,"warmup":i==0,"workload":kind,
                                "messages_sha256":hashlib.sha256(json.dumps(messages,ensure_ascii=False).encode()).hexdigest(),
                                "erased":erased if kind=="fresh" else None,"gold":gold,"correct":correct,"valid_cache":valid_cache,**res})
                        print(f"{name[:8]} {label} pair {i} {kind} {res['first_visible_s']:.3f}s cache={t['cache_n']} prompt={t['prompt_n']} correct={correct}",flush=True)
                        if not valid_cache or res["reasoning_chars"] or "<think>" in answer:
                            raise RuntimeError(f"workload verification failed: {valid_cache=} {res['reasoning_chars']=}")
                    host = state()
                    record({"kind":"host_sample","model":name,"block":label,"pair":i,"host_state":host})
                    if "AC Power" not in host["power"] or host["pressure"]>=4:
                        raise RuntimeError(f"host condition changed: {host}")
            finally:
                conn.close()
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=45)
        record({"kind":"block_end","model":name,"block":label,"ubatch":size,"host_state":state()})

def run():
    paths = {}
    for name in names:
        hits = [p for folder in config["folders"] for p in Path(folder).expanduser().rglob(name)]
        if len(hits)!=1:
            raise RuntimeError(f"ambiguous model: {name}")
        paths[name] = hits[0]
    dest.mkdir(exist_ok=True)
    if (dest/"records.jsonl").exists():
        raise RuntimeError("output directory already contains an experiment")
    shutil.copyfile(__file__,dest/"run.py")
    record({"kind":"protocol","config_sha256":hashlib.sha256(config_path.read_bytes()).hexdigest(),
            "build":subprocess.check_output([binary,"--version"],stderr=subprocess.STDOUT,text=True).strip(),
            "native_args":config["args"],"extra_args":["--reasoning","off","--ubatch-size","512/256/512"],
            "repetitions":6,"warmup_pairs":1,"token_count_source":"llama-server timings (server-reported)",
            "hypothesis":"256 faster if median beats both 512 controls by more than the separation of those controls",
            "files":{n:{"size":p.stat().st_size,"mtime_ns":p.stat().st_mtime_ns} for n,p in paths.items()},
            "scope":"Synthetic single-slot chat stream; independent of search, store, startup and Phase 0 artifacts."})
    for name in names:
        for label,size in (("A1",512),("B",256),("A2",512)):
            block(paths[name],name,label,size)
    record({"kind":"complete","config_sha256":hashlib.sha256(config_path.read_bytes()).hexdigest()})

if __name__=="__main__":
    run()
