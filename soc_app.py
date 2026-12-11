import os, json, urllib.request
from flask import Flask, request, jsonify, send_file
HERE=os.path.dirname(os.path.abspath(__file__))
OLLAMA="http://127.0.0.1:11434/api/generate"; MODEL="llama3.2:3b"
app=Flask(__name__)
@app.route("/")
def home():
    p=os.path.join(HERE,"soc_dashboard.html")
    if not os.path.exists(p):
        return "soc_dashboard.html not found next to soc_app.py in "+HERE, 500
    return send_file(p)
@app.route("/llm", methods=["POST"])
def llm():
    d=request.get_json(force=True,silent=True) or {}
    v=d.get("variant","adaptive"); op=d.get("op","71"); real=d.get("real","96")
    why=d.get("why","operator level frozen"); prob=d.get("prob","0.99")
    liveness="evaded (heartbeat forged)" if v=="adaptive" else "triggered (heartbeat frozen)"
    prompt=(f"You are an ICS/OT security assistant in an oil-refinery control room. The Layer-8 AI detector just raised an alert.\n\n"
      f"Facts:\n- Attack: {v} false-data-injection via ARP-spoof MITM on the Modbus/TCP HMI-PLC channel.\n"
      f"- The operator HMI shows a frozen safe level of {op} cm, but the TRUE tank level is {real} cm and rising toward overflow.\n"
      f"- AI detector confidence: {prob}. Why it fired: {why}.\n"
      f"- Signature IDS saw nothing. The data-liveness rule was {liveness}. The physical safety interlock tripped.\n"
      f"- MITRE ATT&CK for ICS: T0830, T0855, T0856.\n\n"
      f"Write a concise control-room briefing: 1) a 2-sentence summary, 2) Severity with one reason, "
      f"3) four numbered prioritized response actions. Under 160 words. Use only the facts above.")
    try:
        req=urllib.request.Request(OLLAMA,data=json.dumps({"model":MODEL,"prompt":prompt,"stream":False}).encode(),headers={"Content-Type":"application/json"})
        r=json.loads(urllib.request.urlopen(req,timeout=180).read())
        return jsonify({"ok":True,"text":r.get("response","").strip()})
    except Exception as e:
        return jsonify({"ok":False,"error":str(e)})
if __name__=="__main__":
    print("files here:", [f for f in os.listdir(HERE) if f.startswith("soc_")])
    print("SOC dashboard on http://127.0.0.1:5055")
    app.run(host="127.0.0.1",port=5055)
