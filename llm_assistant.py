import sys, json, urllib.request, argparse, re, os
OLLAMA="http://127.0.0.1:11434/api/generate"; MODEL="llama3.2:3b"
def last_alert(path):
    prob=why=None
    if os.path.exists(path):
        for ln in open(path, errors="ignore"):
            m=re.search(r"ALERT.*prob=([0-9.]+).*WHY:\s*(.+?)\s*\|", ln)
            if m: prob, why=m.group(1), m.group(2)
    return prob, why
ap=argparse.ArgumentParser()
ap.add_argument("--variant", default="adaptive")
ap.add_argument("--op-level", default="71")
ap.add_argument("--real-level", default="96")
ap.add_argument("--log", default="ai_detector.log")
a=ap.parse_args()
prob, why=last_alert(a.log)
prob=prob or "0.99"; why=why or "operator level frozen with no variation"
liveness="evaded (heartbeat forged)" if a.variant=="adaptive" else "triggered (heartbeat frozen)"
prompt=f"""You are an ICS/OT security assistant in an oil-refinery control room. The Layer-8 AI detector just raised an alert.

Facts:
- Attack: {a.variant} false-data-injection via ARP-spoof man-in-the-middle on the Modbus/TCP HMI-PLC channel.
- The operator HMI shows a frozen safe level of {a.op_level} cm, but the TRUE tank level is {a.real_level} cm and rising toward overflow.
- AI detector confidence: {prob}. Why it fired: {why}.
- Signature IDS saw nothing. The data-liveness rule was {liveness}. The physical safety interlock tripped.
- MITRE ATT&CK for ICS: T0830 Adversary-in-the-Middle, T0855 Unauthorized Command, T0856 Spoof Reporting Message.

Write a concise control-room briefing:
1. A 2-sentence plain-English summary.
2. Severity (Low/Medium/High/Critical) with one reason.
3. Four prioritized response actions, numbered, each a short imperative line.
Keep it under 160 words. Use only the facts above."""
req=urllib.request.Request(OLLAMA, data=json.dumps({"model":MODEL,"prompt":prompt,"stream":False}).encode(),
                           headers={"Content-Type":"application/json"})
print(f"querying local LLM ({MODEL}) ... please wait\n")
resp=json.loads(urllib.request.urlopen(req, timeout=180).read())
print(resp.get("response","(no response)").strip())
