"""llm_test.py - check the LLM planner end to end (needs ANTHROPIC_API_KEY in the environment). No MULTI runs."""
import json, os, urllib.request, urllib.error
import agent

if __name__ == "__main__":
    print("backend:", agent.llm_backend(), "model:", agent.MODEL)
    try:
        req = urllib.request.Request(
            "https://api.anthropic.com/v1/messages",
            data=json.dumps({"model": agent.MODEL, "max_tokens": 20, "messages": [{"role": "user", "content": "Say ok"}]}).encode(),
            headers={"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01", "content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            print("raw call:", r.status, json.loads(r.read())["content"][0]["text"])
    except urllib.error.HTTPError as e:
        print("raw call failed:", e.code, e.read().decode()[:300])
    plan = agent.make_plan("Is the gold pusher too thick? Scan its thickness from 8 to 16 um.", 351)
    print("planner used:", plan.get("_planner", "offline"))
    print(json.dumps(plan, indent=1)[:1500])
    out = []
    jobs = agent.expand(plan, lambda *a, **k: out.append((a, k)))
    print("designs after guard/expand:", len(jobs))
