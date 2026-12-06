"""Stand-in for `concat --mcp` in tests: answers the tools concat_bridge uses with
summaries shaped like Concat's, and appends every tool call to $FAKE_CONCAT_LOG."""

import json
import os
import sys

LOG = os.environ.get("FAKE_CONCAT_LOG")
DURATIONS = json.loads(os.environ.get("FAKE_CONCAT_DURATIONS", "{}"))  # file name -> seconds

state = {"clips": {}, "media": {}, "tracks": ["t1"], "n": 0}


def new(prefix: str) -> str:
    state["n"] += 1
    return f"{prefix}{state['n']}"


def summary(created=None) -> dict:
    clips = sorted(state["clips"].values(), key=lambda c: c["start"])
    out = {"project": {"name": "x"}, "timeline": {"id": "tl1", "tracks": [{"id": t} for t in state["tracks"]],
                                                  "clips": [{**c, "end": c["start"] + c["duration"]} for c in clips]}}
    if created:
        out["createdId"] = created
    return out


def apply(op: str, a: dict):
    c = state["clips"].get(a.get("clipId"))
    if op == "batch":
        for cmd in a["command"]["commands"]:
            apply(cmd["op"], cmd)
        return
    if op == "trimClip":
        if a["edge"] == "end":
            c["duration"] += a["delta"]
        else:
            c["duration"] -= a["delta"]
            c["sourceStart"] += a["delta"]
            if not a.get("ripple"):
                c["start"] += a["delta"]
    elif op == "updateClip" and "text" in a["patch"]:
        c["textStyle"] = a["patch"]["text"]


def call(name: str, a: dict) -> dict:
    if name == "project_create":
        os.makedirs(os.path.join(a["location"], a["name"]))
        return summary()
    if name == "media_import":
        mid = new("m")
        state["media"][mid] = DURATIONS.get(os.path.basename(a["file"]), 40.0)
        return summary(mid)
    if name in ("clips_add_sequence", "clip_add"):
        mid = a["mediaIds"][0] if name == "clips_add_sequence" else a["mediaId"]
        cid = new("c")
        state["clips"][cid] = {"id": cid, "kind": "video", "track": a.get("trackId", "t1"), "start": a["start"], "duration": state["media"][mid], "sourceStart": 0.0}
        return summary(cid)
    if name == "clip_trim":
        apply("trimClip", a)
        return summary()
    if name == "clips_move":
        for m in a["moves"]:
            state["clips"][m["clipId"]]["start"] = m["start"]
        return summary()
    if name == "track_add":
        tid = new("t")
        state["tracks"].append(tid)
        return summary(tid)
    if name == "captions_add":
        lane = new("t")
        for cap in a["captions"]:
            cid = new("c")
            state["clips"][cid] = {"id": cid, "kind": "text", "track": lane, "start": cap["start"], "duration": cap["end"] - cap["start"], "text": cap["text"]}
        return summary(lane)
    if name == "edit_apply":
        apply(a["command"]["op"], a)
        return summary()
    if name == "project_close":
        with open(os.path.join(a["path"], "project.concat"), "w") as f:
            json.dump(state, f)
        return {}
    return summary()


for line in sys.stdin:
    msg = json.loads(line)
    if "id" not in msg:
        continue
    if msg["method"] == "initialize":
        result = {"protocolVersion": msg["params"]["protocolVersion"], "capabilities": {"tools": {}}, "serverInfo": {"name": "fake"}}
    else:
        name, args = msg["params"]["name"], msg["params"]["arguments"]
        if LOG:
            with open(LOG, "a") as f:
                f.write(json.dumps({"name": name, "args": args}) + "\n")
        if name == "clip_speed":
            result = {"content": [{"type": "text", "text": "nope (code: invalid)"}], "isError": True}
        else:
            s = call(name, args)
            result = {"content": [{"type": "text", "text": json.dumps(s)}], "structuredContent": s, "isError": False}
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}) + "\n")
    sys.stdout.flush()
