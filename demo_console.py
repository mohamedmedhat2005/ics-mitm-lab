#!/usr/bin/env python3
# ICS Refinery Demo Control Console - single file, Python stdlib only.
# Run on the Kali host:  python3 demo_console.py   then open  http://localhost:8090
import http.server, socketserver, json, socket, struct, subprocess, threading, time, os

LAB_DIR = os.path.expanduser("~/ics-mitm-lab")
PLC_IP  = "172.20.0.10"
PORT    = 8090
ATTACKER = "ics-mitm-lab-attacker-1"
FIREWALL = "modbusfw-modbusfw-1"
OT_NET   = "ics-mitm-lab_ics_net"

state = {
    "real": {}, "attack": False, "watchdog": False, "segmented": False,
    "residual": 0, "op_level": None, "replay": False, "op_hb": None,
    "op_hb_stall": 0.0, "attack_base": None, "benchmark": None, "msg": "ready",
}

# ---------- minimal Modbus/TCP over raw socket ----------
def mb_read(start, count, ip=PLC_IP, timeout=2):
    try:
        s = socket.create_connection((ip, 502), timeout=timeout)
        s.sendall(struct.pack(">HHHBBHH", 1, 0, 6, 1, 3, start, count))
        d = s.recv(256); s.close()
        bc = d[8]
        return list(struct.unpack(">%dH" % (bc // 2), d[9:9 + bc]))
    except Exception:
        return None

def mb_write(reg, val, ip=PLC_IP, timeout=2):
    try:
        s = socket.create_connection((ip, 502), timeout=timeout)
        s.sendall(struct.pack(">HHHBBHH", 1, 0, 6, 1, 6, reg, val))
        s.recv(256); s.close(); return True
    except Exception:
        return False

def sh(cmd, bg=False, timeout=150):
    try:
        if bg:
            subprocess.Popen(cmd, cwd=LAB_DIR, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return ""
        r = subprocess.run(cmd, cwd=LAB_DIR, capture_output=True, text=True, timeout=timeout)
        return (r.stdout or "") + (r.stderr or "")
    except Exception as e:
        return "ERR %s" % e

# operator (spoofed) view via the dashboard container = the ARP victim
def read_operator():
    code = ("from pymodbus.client import ModbusTcpClient as M;"
            "c=M('172.20.0.10',port=502,timeout=3);c.connect();"
            "r=c.read_holding_registers(0,count=6);"
            "print('OK '+','.join(map(str,r.registers)) if not r.isError() else 'ERR')")
    out = sh(["docker", "exec", "dashboard-dashboard-1", "python3", "-c", code], timeout=12)
    for ln in out.splitlines():
        if ln.startswith("OK "):
            try: return [int(x) for x in ln[3:].split(",")]
            except Exception: return None
    return None

# ---------- background pollers ----------
def poll_truth():
    while True:
        r = mb_read(0, 6)
        if r:
            state["real"] = {"level": r[0], "pump": r[1], "valve": r[2],
                             "setpoint": r[3], "safety": r[4], "hb": r[5]}
        time.sleep(1)

def poll_operator():
    while True:
        if state["attack"]:
            op = read_operator()
            if op:
                state["op_level"] = op[0]
                rl = state["real"].get("level", op[0])
                state["residual"] = rl - op[0]
                if state["op_hb"] == op[5]:
                    state["op_hb_stall"] += 2.0
                else:
                    state["op_hb_stall"] = 0.0
                    state["op_hb"] = op[5]
                if state["op_hb_stall"] >= 4.0:
                    state["replay"] = True
        else:
            state.update({"op_level": None, "residual": 0, "replay": False,
                          "op_hb": None, "op_hb_stall": 0.0})
        time.sleep(2)

# ---------- actions ----------
def act_reset():
    mb_write(4, 0); mb_write(2, 0)
    for _ in range(80):
        lvl = (mb_read(0, 1) or [0])[0]
        if lvl >= 76: mb_write(1, 0); break
        if lvl < 76: mb_write(1, 1)
        time.sleep(0.25)
    mb_write(1, 0); mb_write(2, 0)
    state["attack_base"] = None
    return "tank reset to normal (~76)"

def act_attack_start():
    if state["segmented"]:
        return "switch to FLAT topology first (attacker is isolated)"
    sh(["docker", "compose", "exec", "-d", "attacker", "python3", "/app/false_data_injection.py"], bg=True)
    state["attack"] = True
    return "stealth attack launched"

def act_attack_stop():
    sh(["docker", "compose", "restart", "attacker"])
    state["attack"] = False; state["replay"] = False
    return "attack stopped"

def act_wd_start():
    sh(["docker", "compose", "exec", "-d", "ids", "python3", "/app/defense/watchdog.py"], bg=True)
    state["watchdog"] = True
    return "SIS watchdog started"

def act_wd_stop():
    sh(["docker", "compose", "restart", "ids"])
    state["watchdog"] = False
    return "watchdog stopped"

def act_segment():
    sh(["docker", "network", "create", "it_zone"])
    sh(["docker", "network", "connect", "it_zone", FIREWALL])
    sh(["docker", "network", "connect", "it_zone", ATTACKER])
    sh(["docker", "network", "disconnect", OT_NET, ATTACKER])
    state["segmented"] = True
    return "SEGMENTED: attacker isolated, firewall is the only conduit"

def act_flat():
    sh(["docker", "network", "connect", OT_NET, ATTACKER])
    sh(["docker", "network", "disconnect", "it_zone", ATTACKER])
    state["segmented"] = False
    return "FLAT: attacker back on OT network"

def act_benchmark():
    code = ("import time,statistics\n"
            "from pymodbus.client import ModbusTcpClient as M\n"
            "def once(ip,p,n=150):\n"
            " c=M(ip,port=p,timeout=5)\n"
            " if not c.connect(): return None\n"
            " c.read_holding_registers(0,count=1)\n"
            " t=time.perf_counter()\n"
            " [c.read_holding_registers(0,count=1) for _ in range(n)]\n"
            " c.close(); return (time.perf_counter()-t)/n*1000\n"
            "o={}\n"
            "for nm,ip,p in [('direct','172.20.0.10',502),('firewall','172.20.0.5',502),('mtls','172.20.0.6',502)]:\n"
            " xs=[once(ip,p) for _ in range(10)]; xs=[x for x in xs if x]\n"
            " o[nm]=round(statistics.mean(xs),3)\n"
            "print('BENCH '+str(o))")
    out = sh(["docker", "compose", "exec", "attacker", "python3", "-c", code], timeout=90)
    for ln in out.splitlines():
        if ln.startswith("BENCH "):
            try: state["benchmark"] = eval(ln[6:]); return "benchmark done"
            except Exception: pass
    return "benchmark failed"

ACTIONS = {"reset": act_reset, "attack_start": act_attack_start, "attack_stop": act_attack_stop,
           "wd_start": act_wd_start, "wd_stop": act_wd_stop, "segment": act_segment,
           "flat": act_flat, "benchmark": act_benchmark}

# ---------- web ----------
PAGE = """<!doctype html><html><head><meta charset=utf-8><title>ICS Demo Console</title>
<meta name=viewport content="width=device-width,initial-scale=1"><style>
:root{--bg:#0d1117;--card:#161b22;--line:#30363d;--tx:#e6edf3;--mut:#8b949e;--ok:#2ea043;--red:#f85149;--amb:#e3b341;--blu:#58a6ff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--tx);font:14px/1.4 system-ui,Segoe UI,Arial}
h1{font-size:18px;margin:0}.wrap{max-width:1180px;margin:0 auto;padding:16px}
.top{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:12px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px}
.card h2{font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:var(--mut);margin:0 0 12px}
.lvl{font-size:54px;font-weight:700;line-height:1}.unit{font-size:16px;color:var(--mut)}
.row{display:flex;justify-content:space-between;padding:7px 0;border-top:1px solid var(--line)}
.pill{padding:2px 10px;border-radius:999px;font-weight:600;font-size:13px}
.on{background:rgba(46,160,67,.15);color:var(--ok)}.off{background:rgba(139,148,158,.15);color:var(--mut)}
.danger{background:rgba(248,81,73,.15);color:var(--red)}
.alerts{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin:14px 0}
.alert{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px;text-align:center}
.alert .dot{width:12px;height:12px;border-radius:50%;background:#30363d;margin:0 auto 8px}
.alert.hot{border-color:var(--red)}.alert.hot .dot{background:var(--red);box-shadow:0 0 12px var(--red)}
.alert small{color:var(--mut);display:block;font-size:11px}
.ctrls{display:flex;flex-wrap:wrap;gap:10px;margin-top:6px}
button{background:#21262d;color:var(--tx);border:1px solid var(--line);border-radius:8px;padding:10px 14px;font-size:13px;font-weight:600;cursor:pointer}
button:hover{border-color:var(--blu)}button.red{border-color:var(--red);color:#ffb4ae}
button.grn{border-color:var(--ok);color:#7ee787}button.blu{border-color:var(--blu);color:#79c0ff}
iframe{width:100%;height:330px;border:0;border-radius:8px;background:#000}
.bar{height:26px;background:#21262d;border-radius:6px;overflow:hidden;margin-top:6px}
.bar>span{display:block;height:100%;background:linear-gradient(90deg,#3b2b2b,#f85149)}
.bench{font-family:monospace;font-size:13px;color:var(--mut)}.msg{color:var(--mut);font-size:12px}
.banner{padding:8px 14px;border-radius:8px;font-weight:700}
</style></head><body><div class=wrap>
<div class=top><h1>🛢️ ICS Refinery — Demo Control Console</h1><span id=banner class="banner off">SYSTEM NOMINAL</span></div>

<div class=alerts>
 <div class=alert id=a_blind><div class=dot></div><b>Operator Blinded</b><small id=s_blind>residual 0 cm</small></div>
 <div class=alert id=a_trip><div class=dot></div><b>SIS Watchdog Trip</b><small id=s_trip>safety armed</small></div>
 <div class=alert id=a_replay><div class=dot></div><b>Replay Detected</b><small id=s_replay>heartbeat fresh</small></div>
</div>

<div class=grid>
 <div class=card><h2>Ground Truth (PLC)</h2>
  <div><span class=lvl id=rlevel>--</span> <span class=unit>/100 cm</span></div>
  <div class=bar><span id=rbar style=width:0%></span></div>
  <div class=row><span>Pump</span><span id=rpump class="pill off">--</span></div>
  <div class=row><span>Valve</span><span id=rvalve class="pill off">--</span></div>
  <div class=row><span>Safety latch</span><span id=rsafety class="pill off">--</span></div>
  <div class=row><span>Heartbeat</span><span id=rhb class=pill>--</span></div>
 </div>
 <div class=card><h2>Operator View (HMI, port 8080)</h2>
  <iframe src="http://localhost:8080"></iframe>
  <div class=row><span>Reported level</span><span id=oplevel class="pill off">--</span></div>
 </div>
</div>

<div class=card style=margin-top:14px><h2>Controls</h2>
 <div class=ctrls>
  <button class=grn onclick=go('reset')>⟳ Reset / Normal</button>
  <button class=red onclick=go('attack_start')>☠ Launch Stealth Attack</button>
  <button onclick=go('attack_stop')>■ Stop Attack</button>
  <button class=grn onclick=go('wd_start')>🛡 Watchdog ON</button>
  <button onclick=go('wd_stop')>Watchdog OFF</button>
  <button class=blu onclick=go('segment')>🔒 Segment (isolate OT)</button>
  <button class=blu onclick=go('flat')>Flat network</button>
  <button onclick=go('benchmark')>⏱ Overhead Benchmark</button>
 </div>
 <div style=margin-top:12px><span class=msg id=msg>ready</span></div>
 <div class=bench id=bench></div>
 <div style=margin-top:8px>
  Attack <span id=st_atk class="pill off">off</span>
  Watchdog <span id=st_wd class="pill off">off</span>
  Topology <span id=st_seg class="pill off">flat</span>
 </div>
</div>
</div><script>
function go(a){document.getElementById('msg').textContent='...';
 fetch('/action/'+a,{method:'POST'}).then(r=>r.json()).then(d=>{document.getElementById('msg').textContent=d.msg});}
function pill(el,on,txt,danger){el.textContent=txt;el.className='pill '+(danger?'danger':(on?'on':'off'));}
function tick(){fetch('/api/telemetry').then(r=>r.json()).then(d=>{
 var R=d.real||{};var lv=R.level==null?'--':R.level;
 document.getElementById('rlevel').textContent=lv;
 document.getElementById('rbar').style.width=Math.min(100,(R.level||0))+'%';
 pill(document.getElementById('rpump'),R.pump==1,R.pump==1?'ON':'OFF');
 pill(document.getElementById('rvalve'),R.valve==1,R.valve==1?'OPEN':'CLOSED');
 pill(document.getElementById('rsafety'),false,R.safety==1?'TRIPPED':'armed',R.safety==1);
 document.getElementById('rhb').textContent=R.hb==null?'--':R.hb;
 document.getElementById('oplevel').textContent=d.op_level==null?'(not under attack)':d.op_level;
 var ov=(R.level||0)>100;
 var b=document.getElementById('banner');
 if(ov){b.textContent='⚠ TANK OVERFLOW — OIL SPILL';b.className='banner danger';}
 else if(d.attack){b.textContent='☠ ATTACK ACTIVE';b.className='banner danger';}
 else{b.textContent='SYSTEM NOMINAL';b.className='banner on';}
 // alerts
 var ab=document.getElementById('a_blind');ab.className='alert'+(d.residual>5?' hot':'');
 document.getElementById('s_blind').textContent='residual '+d.residual+' cm';
 var at=document.getElementById('a_trip');at.className='alert'+(R.safety==1?' hot':'');
 document.getElementById('s_trip').textContent=R.safety==1?'SAFETY TRIPPED':'safety armed';
 var ar=document.getElementById('a_replay');ar.className='alert'+(d.replay?' hot':'');
 document.getElementById('s_replay').textContent=d.replay?'HEARTBEAT FROZEN':'heartbeat fresh';
 pill(document.getElementById('st_atk'),d.attack,d.attack?'ON':'off',d.attack);
 pill(document.getElementById('st_wd'),d.watchdog,d.watchdog?'ON':'off');
 pill(document.getElementById('st_seg'),d.segmented,d.segmented?'segmented':'flat');
 if(d.benchmark){var x=d.benchmark;document.getElementById('bench').textContent=
   'latency ms/req — direct '+x.direct+'  |  firewall '+x.firewall+'  |  mTLS '+x.mtls;}
}).catch(e=>{});}
setInterval(tick,1000);tick();
</script></body></html>"""

class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, code, body, ctype="application/json"):
        b = body.encode() if isinstance(body, str) else body
        self.send_response(code); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if self.path == "/" or self.path.startswith("/index"):
            self._send(200, PAGE, "text/html; charset=utf-8")
        elif self.path == "/api/telemetry":
            self._send(200, json.dumps(state))
        else:
            self._send(404, "{}")
    def do_POST(self):
        if self.path.startswith("/action/"):
            name = self.path.split("/action/", 1)[1]
            fn = ACTIONS.get(name)
            msg = fn() if fn else "unknown action"
            state["msg"] = msg
            self._send(200, json.dumps({"msg": msg}))
        else:
            self._send(404, "{}")

class TS(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True

if __name__ == "__main__":
    threading.Thread(target=poll_truth, daemon=True).start()
    threading.Thread(target=poll_operator, daemon=True).start()
    print("ICS Demo Console on http://localhost:%d  (Ctrl+C to stop)" % PORT)
    TS(("0.0.0.0", PORT), H).serve_forever()
