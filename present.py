#!/usr/bin/env python3
"""
ICS Live Simulator - refinery edition (local-only, 127.0.0.1:5000).

Interactive real-time crude-oil tank simulation for the demo:
- Drive the HMI (setpoint, pump, valve).
- Launch the MITM false-data-injection attack live.
- Toggle each defense and see its effect, with an explain button for each.
- Preset scenario buttons, each with an explanation.
- A "Project Layers" view that breaks the project into numbered layers
  (environment -> attack -> defense).

Pure client-side physics (no Docker needed). Run:  python3 present.py
"""
from flask import Flask, Response

APP = Flask(__name__)
HOST, PORT = "127.0.0.1", 5000


@APP.route("/")
def index():
    return Response(PAGE, mimetype="text/html")


PAGE = r"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ICS Refinery Simulator</title>
<style>
:root{
  --bg:#0a0f16;--panel:#111a26;--panel2:#0c141e;--line:#243445;--txt:#e8eef6;
  --mut:#93a4b8;--accent:#3b82f6;--good:#22c55e;--bad:#ef4444;--warn:#f5a524;
  --real:#38bdf8;--op:#f472b6;--teal:#17876f;--steel:#5b6b7d;--hazard:#f5c518;
}
*{box-sizing:border-box}
body{margin:0;background:
  radial-gradient(1200px 500px at 70% -10%,rgba(59,130,246,.07),transparent),
  radial-gradient(900px 500px at 10% 110%,rgba(245,165,36,.05),transparent),var(--bg);
  color:var(--txt);font-family:-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif}
header{display:flex;align-items:center;gap:14px;padding:12px 20px;position:relative;
  background:linear-gradient(90deg,#0e1a2b,#0a0f16);border-bottom:1px solid var(--line)}
header .logo{width:34px;height:34px;border-radius:8px;flex:none;
  background:linear-gradient(135deg,#f5a524,#b8701a);display:flex;align-items:center;justify-content:center;font-size:18px}
header h1{font-size:17px;margin:0;font-weight:700;letter-spacing:.2px}
header .sub{color:var(--mut);font-size:12px}
.sys{margin-left:auto;display:flex;align-items:center;gap:10px}
.sysbadge{padding:7px 16px;border-radius:999px;font-weight:700;font-size:14px;letter-spacing:.3px}
.s-nominal{background:rgba(34,197,94,.14);color:#86efac}
.s-attack{background:rgba(239,68,68,.18);color:#fca5a5;animation:pulse 1.1s infinite}
.s-prevented{background:rgba(245,165,36,.18);color:#fcd34d}
.s-overflow{background:var(--bad);color:#fff;animation:flash .6s infinite}
@keyframes pulse{0%,100%{box-shadow:0 0 0 0 rgba(239,68,68,.5)}50%{box-shadow:0 0 0 7px rgba(239,68,68,0)}}
@keyframes flash{0%,100%{opacity:1}50%{opacity:.55}}
button{font-family:inherit;cursor:pointer;border:1px solid var(--line);border-radius:10px;
  color:#fff;font-size:14px;padding:10px 15px;background:var(--panel);transition:.15s}
button:hover{border-color:var(--accent)}
.btn-reset{background:transparent}
.btn-layers{background:linear-gradient(135deg,#1f3550,#152538);border-color:#2d4a63}
.btn-report{background:linear-gradient(135deg,#123528,#0c211a);border-color:#1c5042;font-weight:650}
.btn-attack{background:#3a1620;border-color:#7a2435;font-weight:650}
.btn-attack.on{background:var(--bad);border-color:var(--bad);animation:pulse 1.1s infinite}
.info{width:26px;height:26px;min-width:26px;padding:0;border-radius:50%;font-size:13px;
  background:var(--panel2);border:1px solid var(--line);color:var(--mut);line-height:1}
.info:hover{border-color:var(--accent);color:#fff}
main{display:grid;grid-template-columns:400px 1fr;gap:16px;padding:16px 20px 36px}
@media(max-width:1050px){main{grid-template-columns:1fr}}
.card{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px;position:relative}
.card.attacking{border-color:rgba(239,68,68,.6);box-shadow:0 0 22px rgba(239,68,68,.14)}
h2{font-size:12px;margin:0 0 12px;color:var(--mut);text-transform:uppercase;letter-spacing:.6px;display:flex;align-items:center;gap:8px}
/* ---- refinery tank ---- */
.rig{display:flex;gap:18px;align-items:flex-end}
.tankcol{position:relative}
.tankroof{height:14px;margin:0 6px;border-radius:40px 40px 6px 6px;
  background:linear-gradient(180deg,#8a98a8,#48566a);border:1px solid #2a3647;border-bottom:none}
.tank{position:relative;width:150px;height:300px;overflow:hidden;
  border:3px solid #41536b;border-top:none;border-radius:0 0 10px 10px;
  background:repeating-linear-gradient(180deg,#0e1620,#0e1620 24px,#0c131c 24px,#0c131c 48px)}
.tank .rim{position:absolute;inset:0;border-radius:0 0 8px 8px;pointer-events:none;
  box-shadow:inset 6px 0 14px rgba(0,0,0,.5),inset -6px 0 14px rgba(0,0,0,.5)}
.liquid{position:absolute;left:0;right:0;bottom:0;height:60%;transition:height .12s linear;
  background:linear-gradient(180deg,#242428 0%,#141417 18%,#070708 100%)}
.liquid:after{content:"";position:absolute;left:0;right:0;top:0;height:7px;
  background:linear-gradient(180deg,rgba(120,130,145,.55),rgba(120,130,145,0));border-radius:50%}
.tank.hot{border-color:#b83b3b;box-shadow:0 0 20px rgba(239,68,68,.35)}
.line-of{position:absolute;left:-6px;right:-6px;border-top:2px dashed var(--bad);z-index:4}
.line-tr{position:absolute;left:-6px;right:-6px;border-top:2px solid var(--warn);z-index:4}
.hazard{height:12px;margin:8px 2px 0;border-radius:4px;opacity:0;transition:.2s;
  background:repeating-linear-gradient(45deg,#f5c518,#f5c518 12px,#1a1a1a 12px,#1a1a1a 24px);
  background-size:200% 100%}
.hazard.on{opacity:1;animation:haz 1s linear infinite}
@keyframes haz{to{background-position:48px 0}}
.pipe{height:12px;background:linear-gradient(180deg,#6b7a8c,#3a4656);border-radius:6px;position:relative}
.gauge{border:1px solid var(--line);border-radius:12px;padding:12px;background:var(--panel2);min-width:150px}
.gauge .k{font-size:11px;color:var(--mut);text-transform:uppercase;letter-spacing:.4px}
.gauge .v{font-size:32px;font-weight:700;font-variant-numeric:tabular-nums;line-height:1.1}
.gauge .s{font-size:11px;color:var(--mut)}
.chip{display:inline-flex;align-items:center;gap:6px;font-size:12px;padding:4px 10px;border-radius:999px;
  background:var(--panel2);border:1px solid var(--line);margin:3px 4px 0 0}
.dot{width:8px;height:8px;border-radius:50%}
.d-on{background:var(--good)}.d-off{background:#55657a}.d-warn{background:var(--warn)}
canvas{width:100%;height:210px;background:var(--panel2);border-radius:10px;border:1px solid var(--line)}
.row{display:flex;align-items:center;justify-content:space-between;gap:10px;margin:10px 0}
.row .lab{font-size:14px}.row .sub{font-size:11px;color:var(--mut)}
input[type=range]{width:150px;accent-color:var(--accent)}
.sw{position:relative;width:46px;height:26px;flex:none}
.sw input{opacity:0;width:0;height:0}
.sw span{position:absolute;inset:0;background:#33425a;border-radius:999px;transition:.15s}
.sw span:before{content:"";position:absolute;width:20px;height:20px;left:3px;top:3px;background:#fff;border-radius:50%;transition:.15s}
.sw input:checked+span{background:var(--accent)}
.sw input:checked+span:before{transform:translateX(20px)}
.sw.def input:checked+span{background:var(--teal)}
.defrow{display:flex;align-items:center;gap:10px;padding:9px 0;border-top:1px solid var(--line)}
.defrow:first-of-type{border-top:none}
.defrow .nm{font-size:14px;font-weight:600}
.defrow .st{font-size:11px;padding:3px 9px;border-radius:999px;background:var(--panel2);border:1px solid var(--line);color:var(--mut)}
.st.alarm{background:rgba(239,68,68,.15);color:#fca5a5;border-color:transparent}
.st.block{background:rgba(34,197,94,.15);color:#86efac;border-color:transparent}
.st.trip{background:rgba(245,165,36,.15);color:#fcd34d;border-color:transparent}
.st.evaded{background:rgba(148,163,184,.15);color:#cbd5e1;border-color:transparent}
.explain{font-size:13px;color:var(--mut);line-height:1.5;margin-top:10px;min-height:38px}
.scroll{display:flex;gap:8px;flex-wrap:wrap}
.scn{display:flex;align-items:center;gap:6px;background:var(--panel2);border:1px solid var(--line);
  border-radius:10px;padding:0;overflow:hidden}
.scn .go{padding:9px 13px;background:transparent;border:none;border-radius:0}
.scn .go:hover{background:rgba(59,130,246,.12)}
.scn .info{border:none;border-left:1px solid var(--line);border-radius:0;width:32px;height:auto;align-self:stretch}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:16px}
@media(max-width:1300px){.grid2{grid-template-columns:1fr}}
small.hint{color:var(--mut);font-size:11px}
/* ---- modal ---- */
.modal{position:fixed;inset:0;background:rgba(5,9,14,.74);display:none;z-index:50;
  align-items:center;justify-content:center;padding:24px;backdrop-filter:blur(3px)}
.modal.show{display:flex}
.modalcard{background:var(--panel);border:1px solid var(--line);border-radius:16px;
  max-width:920px;width:100%;max-height:86vh;overflow:auto;padding:24px;position:relative;
  box-shadow:0 30px 80px rgba(0,0,0,.5)}
.modalcard h3{margin:0 0 6px;font-size:22px}
.modalcard .close{position:absolute;top:14px;right:14px;width:34px;height:34px;border-radius:9px}
.mtag{display:inline-block;font-size:12px;padding:3px 10px;border-radius:999px;margin:0 0 14px;font-weight:600}
.mrow{display:grid;grid-template-columns:120px 1fr;gap:10px;padding:9px 0;border-top:1px solid var(--line);font-size:14px}
.mrow .mk{color:var(--mut);font-size:12px;text-transform:uppercase;letter-spacing:.4px}
.mnum{color:#86efac;font-weight:700}
.mlimit{color:#fca5a5}
/* ---- layers diagram ---- */
.modalcard.wide{max-width:1060px}
.lgroup{margin:20px 0 6px;font-size:12px;letter-spacing:.6px;text-transform:uppercase;font-weight:700}
.llegend{display:flex;gap:18px;flex-wrap:wrap;margin:8px 0 4px;font-size:12px}
.llegend b{display:inline-flex;align-items:center;gap:7px;font-weight:600;color:var(--txt)}
.lkey{width:13px;height:13px;border-radius:4px;display:inline-block}
.lmap{width:100%;height:auto;display:block;background:
  radial-gradient(600px 240px at 50% 0,rgba(59,130,246,.05),transparent),var(--panel2);
  border:1px solid var(--line);border-radius:14px;margin:6px 0 2px}
.lgrid{display:grid;grid-template-columns:repeat(2,1fr);gap:12px;margin-top:8px}
@media(max-width:760px){.lgrid{grid-template-columns:1fr}}
.lcard{display:flex;gap:13px;align-items:flex-start;padding:13px 13px 13px 15px;border-radius:13px;
  border:1px solid var(--line);background:var(--panel2);position:relative;overflow:hidden}
.lcard:before{content:"";position:absolute;left:0;top:0;bottom:0;width:4px}
.lcard .licon{width:56px;height:56px;min-width:56px;border-radius:13px;display:flex;align-items:center;justify-content:center;border:1px solid}
.lcard .lno{position:absolute;top:9px;right:11px;width:25px;height:25px;border-radius:50%;display:flex;
  align-items:center;justify-content:center;font-size:12px;font-weight:800}
.lcard .lnm{font-weight:700;font-size:14.5px;margin:1px 28px 6px 0}
.lcard .lprops{margin:0;padding:0;list-style:none;font-size:12px;color:var(--mut);line-height:1.55}
.lcard .lprops li{padding-left:13px;position:relative}
.lcard .lprops li:before{content:"";position:absolute;left:0;top:7px;width:5px;height:5px;border-radius:50%}
.lcard .llink{font-size:11.5px;margin-top:8px;padding-top:7px;border-top:1px dashed var(--line)}
.g-env:before{background:#5b6b7d}.g-atk:before{background:var(--bad)}.g-def:before{background:var(--teal)}
.g-env .licon{color:#9fb1c4;border-color:#3a4656;background:rgba(91,107,125,.12)}
.g-atk .licon{color:#fca5a5;border-color:rgba(239,68,68,.45);background:rgba(239,68,68,.08)}
.g-def .licon{color:#5fd3bc;border-color:rgba(23,135,111,.55);background:rgba(23,135,111,.12)}
.g-env .lno{background:#7f93a6;color:#0a0f16}.g-atk .lno{background:var(--bad);color:#fff}.g-def .lno{background:var(--teal);color:#fff}
.g-env .lprops li:before{background:#7f93a6}.g-atk .lprops li:before{background:var(--bad)}.g-def .lprops li:before{background:var(--teal)}
.g-env .llink{color:#9fb1c4}.g-atk .llink{color:#e89aa0}.g-def .llink{color:#7fd8c4}
</style></head>
<body>
<header>
  <div class="logo">&#128738;</div>
  <div>
    <h1>Crude-Oil Refinery &mdash; ICS Live Simulator</h1>
    <div class="sub">Modbus/TCP false-data injection vs layered defenses &middot; Mohamed Medhat</div>
  </div>
  <div class="sys">
    <span id="sysBadge" class="sysbadge s-nominal">SYSTEM NOMINAL</span>
    <button class="btn-layers" onclick="showLayers()">&#9783; Project Layers</button>
    <button class="btn-report" onclick="genReport()">&#8681; Incident report</button>
    <button class="btn-reset" onclick="resetSim()">Reset</button>
  </div>
</header>
<main>
  <!-- LEFT: refinery tank + HMI -->
  <div style="display:flex;flex-direction:column;gap:16px">
    <div class="card" id="procCard">
      <h2>Live process &middot; storage tank T-101</h2>
      <div class="rig">
        <div class="tankcol">
          <div class="tankroof"></div>
          <div class="tank" id="tank">
            <div class="liquid" id="liquid"></div>
            <div class="rim"></div>
            <div class="line-of" id="lineOf"></div>
            <div class="line-tr" id="lineTr"></div>
          </div>
          <div class="hazard" id="hazard"></div>
        </div>
        <div style="display:flex;flex-direction:column;gap:12px;flex:1">
          <div class="gauge" style="border-color:#2a3647">
            <div class="k">Real level</div>
            <div class="v" id="realNum" style="color:var(--real)">60</div>
            <div class="s">of 120 cm &middot; crude oil</div>
          </div>
          <div class="gauge">
            <div class="k">Operator view (HMI)</div>
            <div class="v" id="opNum" style="color:var(--op)">60</div>
            <div class="s" id="opTag" style="color:var(--good)">matches reality</div>
          </div>
          <div>
            <span class="chip"><span class="dot d-off" id="pumpDot"></span>Pump <b id="pumpTxt">OFF</b></span>
            <span class="chip"><span class="dot d-on" id="valveDot"></span>Valve <b id="valveTxt">OPEN</b></span>
          </div>
          <div class="pipe" style="width:90%"></div>
        </div>
      </div>
      <div class="explain" id="explain">Steady state. Drag the setpoint, or launch the attack to see the tank fill while the operator stays blind.</div>
    </div>

    <div class="card">
      <h2>Operator HMI controls</h2>
      <div class="row">
        <div><div class="lab">High setpoint</div><div class="sub">target level the controller holds</div></div>
        <div style="text-align:right"><input type="range" id="sp" min="50" max="90" value="72"
             oninput="S.setpoint=+this.value;document.getElementById('spv').textContent=this.value+' cm'">
             <div class="sub" id="spv">72 cm</div></div>
      </div>
      <div class="row"><div><div class="lab">Auto-hold setpoint</div><div class="sub">controller drives the pump</div></div>
        <label class="sw"><input type="checkbox" id="auto" checked onchange="S.auto=this.checked"><span></span></label></div>
      <div class="row"><div><div class="lab">Pump</div><div class="sub">manual (when auto-hold off)</div></div>
        <label class="sw"><input type="checkbox" id="pumpSw" onchange="S.pumpManual=this.checked"><span></span></label></div>
      <div class="row"><div><div class="lab">Valve</div><div class="sub">open = drains the tank</div></div>
        <label class="sw"><input type="checkbox" id="valveSw" checked onchange="S.valve=this.checked"><span></span></label></div>
    </div>
  </div>

  <!-- RIGHT -->
  <div style="display:flex;flex-direction:column;gap:16px">
    <div class="card">
      <h2>Level over time &mdash; real vs operator view</h2>
      <canvas id="chart"></canvas>
      <div style="font-size:12px;color:var(--mut);margin-top:8px">
        <span style="color:var(--real)">&#9632;</span> Real &nbsp;
        <span style="color:var(--op)">&#9632;</span> Operator &nbsp;
        <span style="color:var(--bad)">&#9644;</span> Overflow 100 cm &nbsp;
        <span style="color:var(--warn)">&#9644;</span> Interlock 95 cm
      </div>
    </div>

    <div class="card">
      <h2>Demo scenarios <span style="color:var(--mut);text-transform:none;letter-spacing:0">&mdash; run a preset, or tap &#9432; to read it</span></h2>
      <div class="scroll" id="scnWrap"></div>
    </div>

    <div class="grid2">
      <div class="card">
        <h2>Attacker</h2>
        <button id="atkBtn" class="btn-attack" style="width:100%" onclick="toggleAttack()">&#9888; Launch ARP-spoof MITM attack</button>
        <div class="row" style="margin-top:12px">
          <div><div class="lab">Adaptive attacker</div><div class="sub">forges a live heartbeat</div></div>
          <label class="sw"><input type="checkbox" id="adapt" onchange="S.adaptive=this.checked"><span></span></label>
        </div>
        <small class="hint">Forces the pump ON and replays a frozen reading. Adaptive mode also defeats the liveness check.</small>
      </div>
      <div class="card">
        <h2>Defense layers <span style="color:var(--mut);text-transform:none;letter-spacing:0">&mdash; tap &#9432; to explain</span></h2>
        <div id="defWrap"></div>
      </div>
    </div>
  </div>
</main>

<div class="modal" id="modal" onclick="if(event.target===this)closeModal()">
  <div class="modalcard"><button class="close" onclick="closeModal()">&times;</button>
    <div id="modalbody"></div>
  </div>
</div>

<script>
// ================= data =================
var DEFS=[
 {k:"fw",nm:"DPI firewall",tag:"Protocol layer",col:"#17876f",
  what:"A Modbus-aware proxy that inspects every write and checks it against a per-register policy: the safety register is locked, the setpoint is bounded to [50,90] and rate-limited, and only the authorised HMI may drive the pump and valve.",
  stops:"Unauthorised / out-of-range / malicious writes before they reach the PLC.",
  result:"Blocked 12/12 malicious writes, allowed 8/8 authorised writes, 0/50 false positives.",
  limit:"Bypassable by a direct-to-PLC connection or a spoofed HMI; FC16 range-write and FC23 evasions were found, then fixed."},
 {k:"tls",nm:"mTLS tunnel",tag:"Conduit layer",col:"#0b5f78",
  what:"stunnel with mutual TLS (verify=2): both endpoints must present a valid certificate, and all Modbus traffic on the conduit is encrypted.",
  stops:"Reading or forging traffic on the IT/OT conduit.",
  result:"On the protected leg: 111 packets, 74 TLS records, 0 readable Modbus frames - attacker sees only ciphertext.",
  limit:"The PLC plaintext port 502 stays open to a direct OT attacker; certificates are provisioned at build time (no revocation)."},
 {k:"lock",nm:"Safety interlock",tag:"Physical-process layer",col:"#f5a524",
  what:"An out-of-band physics check that reads the TRUE tank level over loopback (inside the PLC namespace), which the network attacker cannot reach or spoof. It latches the pump off at the trip threshold.",
  stops:"Physical overflow, no matter what the network says.",
  result:"Tripped in 30/30 trials incl. 15/15 adaptive under network impairment; peak 95.6 +/- 0.7 cm, 0.50 s, 0/300 false trips.",
  limit:"Software-emulated, not a certified SIS. A redundant sensor was added to catch an I/O-level (Stuxnet-style) sensor spoof."},
 {k:"arp",nm:"Anti-ARP monitor",tag:"Network layer",col:"#3a6ea5",
  what:"A passive monitor that watches the PLC's IP-to-MAC binding and alarms when it changes - the tell-tale of the ARP spoof that sets up the man-in-the-middle.",
  stops:"Detects the ARP spoofing that bootstraps the whole attack.",
  result:"Detected 20/20 spoofing runs, mean 0.82 s to alarm, 0/20 false alarms.",
  limit:"Evaded by a spoof that keeps the observed PLC MAC unchanged."},
 {k:"live",nm:"Data-liveness",tag:"Operator-channel layer",col:"#7a4fa3",
  what:"A freshness check on the operator's heartbeat counter: if the value the HMI receives stops advancing, the replay is detected from the operator side alone - where network IDS see nothing.",
  stops:"A naive frozen-heartbeat replay of 'normal' readings.",
  result:"Detected the naive replay 15/15 after a 4 s stall, 0 false alarms.",
  limit:"An adaptive attacker who forges an incrementing heartbeat evades it (0/15) - caught only by the HMAC heartbeat or the physics interlock."}
];
var SCN=[
 {id:"baseline",nm:"Baseline",def:{fw:false,tls:false,lock:true,arp:false,live:false},atk:false,adaptive:false,
  ex:"Normal operation, no attack. The controller holds the level at the setpoint, the operator view matches reality, and every monitor stays silent. This is the zero-false-alarm reference."},
 {id:"nodef",nm:"Attack, no defense",def:{fw:false,tls:false,lock:false,arp:false,live:false},atk:true,adaptive:false,
  ex:"The ARP-spoof MITM forces the pump ON and replays a frozen reading. The real level rises 2 cm/s and overflows at ~16 s while the operator stays at 72 cm. In the real testbed, Zeek and Suricata raised 0 alerts on the 669-packet capture."},
 {id:"lock",nm:"Attack + interlock",def:{fw:false,tls:false,lock:true,arp:false,live:false},atk:true,adaptive:false,
  ex:"The same attack, with the safety interlock on. It reads the true level over loopback and latches the pump off at 95.6 cm - the overflow is prevented, even though the operator is still blind."},
 {id:"fw",nm:"Attack + firewall",def:{fw:true,tls:false,lock:true,arp:false,live:false},atk:true,adaptive:false,
  ex:"The DPI firewall rejects the forged pump-on write at the conduit, so the attack never reaches the PLC and the process is unaffected."},
 {id:"tls",nm:"Attack + mTLS",def:{fw:false,tls:true,lock:true,arp:false,live:false},atk:true,adaptive:false,
  ex:"The mutual-TLS tunnel means the attacker sees only ciphertext and cannot forge a valid write - the attack fails on the protected channel."},
 {id:"adaptive",nm:"Adaptive vs liveness",def:{fw:false,tls:false,lock:true,arp:false,live:true},atk:true,adaptive:true,
  ex:"An adaptive attacker forges a live heartbeat, so the data-liveness check is evaded - only the physics interlock stops the overflow. This is the core finding: one layer is not enough."}
];
var LAYERS=[
 {g:"env",no:0,ic:"tank",nm:"Physical process",
  props:["Crude-oil tank T-101 + pump &amp; valve","PLC (pymodbus), registers reg0&ndash;reg8","Modbus/TCP on port 502"],
  link:"The ground truth every other layer acts on."},
 {g:"env",no:1,ic:"zones",nm:"Network zones",
  props:["OT segment ics_net 172.20.0.0/24","IT segment it_zone 172.18.0.0/16","Attacker dual-homed OT + IT"],
  link:"Hosts the PLC, HMI and attacker of layer 0."},
 {g:"atk",no:2,ic:"arp",nm:"ARP spoof (L2)",
  props:["Poisons HMI + PLC ARP caches","Becomes the man-in-the-middle","Bootstraps the whole attack"],
  link:"Inserts the attacker between the HMI and PLC of layer 0."},
 {g:"atk",no:3,ic:"inject",nm:"Inject (L7 Modbus)",
  props:["Forged write: pump = ON","Tank fills ~2 cm/s","Syntactically valid Modbus"],
  link:"Drives the PLC of layer 0 toward overflow."},
 {g:"atk",no:4,ic:"replay",nm:"Replay (stealth)",
  props:["Replays 'normal' readings","Operator view frozen, blind","Zeek + Suricata: 0 alerts"],
  link:"Blinds the HMI while layer 3 fills the tank."},
 {g:"def",no:5,ic:"antiarp",nm:"Segmentation + Anti-ARP",
  props:["Zones limit an IT-side attacker","Watches the PLC IP&rarr;MAC binding","Detect 20/20 &middot; 0/20 false alarms"],
  link:"Counters the ARP spoof of layer 2."},
 {g:"def",no:6,ic:"mtls",nm:"mTLS conduit",
  props:["stunnel, mutual TLS (verify=2)","Encrypts the IT/OT conduit","74 TLS records &middot; 0 readable Modbus"],
  link:"Protects the channel layers 2&ndash;4 ride on."},
 {g:"def",no:7,ic:"firewall",nm:"DPI firewall",
  props:["Modbus-aware filtering proxy","Locks safety reg, bounds setpoint","12/12 blocked &middot; 8/8 allowed &middot; 0/50 FP"],
  link:"Rejects the forged write of layer 3."},
 {g:"def",no:8,ic:"liveness",nm:"Data-liveness",
  props:["Heartbeat freshness check","Beats a variance check under noise","15/15 naive &middot; 0/15 adaptive &middot; 4 s"],
  link:"Detects the replay of layer 4 from the operator side."},
 {g:"def",no:9,ic:"interlock",nm:"Safety interlock",
  props:["Reads TRUE level over loopback","Latches the pump off at the trip line","30/30 trips &middot; 95.6&plusmn;0.7 cm &middot; redundant sensor"],
  link:"Last line: stops the overflow layer 3 aims for."}
];
// ---- SVG icon library (line icons, inherit card colour) ----
var SVGI={
 tank:'<rect x="14" y="9" width="20" height="4" rx="2" fill="currentColor" opacity=".55"/><rect x="13" y="13" width="22" height="27" rx="3" fill="none" stroke="currentColor" stroke-width="2"/><rect x="15" y="26" width="18" height="12" rx="2" fill="currentColor" opacity=".45"/><path d="M24 40v4M18 44h12" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round"/>',
 zones:'<rect x="6" y="12" width="23" height="24" rx="4" fill="none" stroke="currentColor" stroke-width="2" stroke-dasharray="4 3"/><rect x="21" y="17" width="21" height="23" rx="4" fill="none" stroke="currentColor" stroke-width="2" stroke-dasharray="4 3" opacity=".75"/><circle cx="14" cy="22" r="2.4" fill="currentColor"/><circle cx="32" cy="30" r="2.4" fill="currentColor"/>',
 arp:'<circle cx="12" cy="24" r="5" fill="none" stroke="currentColor" stroke-width="2"/><circle cx="36" cy="24" r="5" fill="none" stroke="currentColor" stroke-width="2"/><path d="M19 20h10l-3-2M29 20l-3 2M29 28H19l3-2M19 28l3 2" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"/>',
 inject:'<rect x="14" y="22" width="20" height="16" rx="2" fill="none" stroke="currentColor" stroke-width="2"/><path d="M24 6v12M20 14l4 4 4-4" stroke="currentColor" stroke-width="2.4" fill="none" stroke-linecap="round" stroke-linejoin="round"/><rect x="22" y="27" width="4" height="5" rx="1" fill="currentColor"/>',
 replay:'<rect x="9" y="12" width="30" height="20" rx="2" fill="none" stroke="currentColor" stroke-width="2"/><path d="M20 38h8M24 32v6" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round"/><path d="M18 18v8M22 18v8" stroke="currentColor" stroke-width="2.4" fill="none" stroke-linecap="round"/><path d="M29 22l-5-3v6z" fill="currentColor"/>',
 antiarp:'<circle cx="22" cy="26" r="4" fill="currentColor"/><path d="M22 26 11 16" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><path d="M22 10a16 16 0 0 1 16 16" fill="none" stroke="currentColor" stroke-width="2" opacity=".5"/><path d="M22 16a10 10 0 0 1 10 10" fill="none" stroke="currentColor" stroke-width="2" opacity=".8"/>',
 mtls:'<rect x="14" y="22" width="20" height="16" rx="3" fill="none" stroke="currentColor" stroke-width="2"/><path d="M18 22v-5a6 6 0 0 1 12 0v5" fill="none" stroke="currentColor" stroke-width="2"/><circle cx="24" cy="28" r="2.4" fill="currentColor"/><path d="M24 30v4" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
 firewall:'<rect x="9" y="13" width="30" height="23" rx="2" fill="none" stroke="currentColor" stroke-width="2"/><path d="M9 20.5h30M9 28.5h30M19 13v7.5M29 20.5v8M14 28.5v7.5M24 28.5v7.5M34 28.5v7.5M24 13v7.5" stroke="currentColor" stroke-width="1.5"/><path d="M24 7c2.5 2.3 1.3 4.3 0 5.5-2.3-1.2-2.3-3.5 0-5.5z" fill="currentColor"/>',
 liveness:'<path d="M7 25h7l3-11 5 21 4-15 3 5h11" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round"/>',
 interlock:'<path d="M10 33a14 14 0 1 1 28 0" fill="none" stroke="currentColor" stroke-width="2"/><path d="M24 33l9-7" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"/><circle cx="24" cy="33" r="2.6" fill="currentColor"/><path d="M34 19l2.5-2.5M35 33h4" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
 plc:'<rect x="10" y="12" width="28" height="23" rx="2" fill="none" stroke="currentColor" stroke-width="2"/><circle cx="16" cy="18" r="1.8" fill="currentColor"/><circle cx="22" cy="18" r="1.8" fill="currentColor"/><path d="M14 25h20M14 29h20M15 35v4M21 35v4M27 35v4M33 35v4" stroke="currentColor" stroke-width="1.5"/>',
 hmi:'<rect x="8" y="9" width="32" height="22" rx="2" fill="none" stroke="currentColor" stroke-width="2"/><path d="M12 25a7 7 0 0 1 14 0" fill="none" stroke="currentColor" stroke-width="2"/><path d="M19 25l5-6" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><path d="M18 38h12M24 31v7" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
 attacker:'<rect x="10" y="13" width="28" height="18" rx="2" fill="none" stroke="currentColor" stroke-width="2"/><path d="M6 36h36" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><circle cx="19" cy="21" r="2" fill="currentColor"/><circle cx="29" cy="21" r="2" fill="currentColor"/><path d="M20 27h8" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>'
};
function iconSVG(id,sz,col){return '<svg width="'+sz+'" height="'+sz+'" viewBox="0 0 48 48" fill="none" style="color:'+(col||'currentColor')+'">'+(SVGI[id]||'')+'</svg>';}

// ================= incident log + MITRE ATT&CK for ICS =================
var MIT={aitm:['T0830','Adversary-in-the-Middle'],uc:['T0855','Unauthorized Command Message'],
  sr:['T0856','Spoof Reporting Message'],mp:['T0836','Modify Parameter'],
  mc:['T0831','Manipulation of Control'],ls:['T0880','Loss of Safety']};
// the attacker's chain, in order
var CHAIN=[['aitm','ARP-spoof man-in-the-middle on the HMI-PLC path'],
  ['uc','Forged write: pump forced ON'],
  ['sr','Replayed "normal" readings to the HMI (operator blinded)'],
  ['mc','Physical process driven toward overflow']];
// which techniques each control addresses, and its action
var CTRL={
  fw:{nm:'DPI firewall',act:'blocked',mit:['uc','mp','ls']},
  tls:{nm:'mTLS conduit',act:'blocked',mit:['aitm','uc']},
  arp:{nm:'Anti-ARP monitor',act:'detected',mit:['aitm']},
  live:{nm:'Data-liveness',act:'detected',mit:['sr']},
  lock:{nm:'Safety interlock',act:'contained',mit:['mc','ls']}
};
var INCIDENTS=[], curInc=null, SESSION_START=new Date();
function pushEv(txt){if(curInc)curInc.ev.push({at:new Date(),txt:txt});}
function startIncident(){
  curInc={n:INCIDENTS.length+1,startWall:new Date(),endWall:null,adaptive:S.adaptive,
    defs:Object.assign({},S.def),ev:[],det:{},peak:S.level};
  INCIDENTS.push(curInc);
  pushEv('Attack launched - ARP-spoof MITM ('+(S.adaptive?'adaptive forged heartbeat':'naive frozen replay')+')');
}
function endIncident(){if(curInc){curInc.endWall=new Date();curInc=null;}}
function logTick(activeAtk){
  if(!curInc)return;
  if(S.level>curInc.peak)curInc.peak=S.level;
  var d=curInc.det;
  if(S.attack&&S.def.fw&&!d.fw){d.fw=new Date();pushEv('DPI firewall BLOCKED the forged write at the conduit');}
  if(S.attack&&S.def.tls&&!d.tls){d.tls=new Date();pushEv('mTLS conduit refused the write - attacker sees only ciphertext');}
  if(S.alarm.arp&&!d.arp){d.arp=new Date();pushEv('Anti-ARP monitor ALARM - PLC IP-to-MAC binding changed');}
  if(S.alarm.live&&!d.live){d.live=new Date();pushEv('Data-liveness ALARM - operator heartbeat stalled for 4 s');}
  if(activeAtk&&S.def.live&&S.adaptive&&!d.liveEv){d.liveEv=new Date();pushEv('Data-liveness evaded (forged heartbeat) - handed off to the safety interlock');}
  if(S.tripped&&!d.lock){d.lock=new Date();pushEv('Safety interlock TRIPPED - pump latched off at '+S.level.toFixed(1)+' cm');}
  if(S.level>=100&&!d.ovf){d.ovf=new Date();pushEv('OVERFLOW - tank exceeded 100 cm');}
}
function incOutcome(i){var d=i.det;if(d.fw||d.tls)return 'blocked';if(d.ovf)return 'overflow';if(d.lock)return 'prevented';return 'active';}
function respondedControls(i){var out=[];['arp','live','fw','tls','lock'].forEach(function(k){if(i.det[k])out.push(k);});return out;}
function fmtClock(dt){return dt.toLocaleTimeString([],{hour:'2-digit',minute:'2-digit',second:'2-digit'});}

var REPORT_CSS='*{box-sizing:border-box;margin:0;padding:0}'+
'body{font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif;background:#0a0f16;color:#e8eef6;line-height:1.55;padding:0 0 60px}'+
'.wrap{max-width:900px;margin:0 auto;padding:0 22px}'+
'.rhead{background:linear-gradient(90deg,#0e1a2b,#0a0f16);border-bottom:1px solid #243445;padding:26px 0 22px;margin-bottom:24px}'+
'.rhead h1{font-size:23px;font-weight:800}.rhead .sub{color:#93a4b8;font-size:13px;margin-top:4px}'+
'.rhead .meta{color:#6f8198;font-size:12px;margin-top:10px}'+
'.status{display:inline-block;padding:9px 18px;border-radius:999px;font-weight:800;font-size:15px;letter-spacing:.4px;margin:4px 0 22px}'+
'.status.ok{background:rgba(34,197,94,.15);color:#86efac}.status.bad{background:rgba(239,68,68,.18);color:#fca5a5}'+
'.tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-bottom:10px}'+
'@media(max-width:640px){.tiles{grid-template-columns:repeat(2,1fr)}}'+
'.tile{background:#111a26;border:1px solid #243445;border-radius:12px;padding:14px}'+
'.tile .n{font-size:30px;font-weight:800;font-variant-numeric:tabular-nums}'+
'.tile .l{font-size:11px;color:#93a4b8;text-transform:uppercase;letter-spacing:.5px;margin-top:3px}'+
'h2{font-size:12px;color:#93a4b8;text-transform:uppercase;letter-spacing:.7px;margin:26px 0 12px;border-bottom:1px solid #1c2838;padding-bottom:7px}'+
'.inc{background:#111a26;border:1px solid #243445;border-radius:14px;padding:18px;margin-bottom:16px}'+
'.inc .top{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:6px}'+
'.inc .ttl{font-size:16px;font-weight:700}'+
'.chip{font-size:12px;font-weight:700;padding:4px 12px;border-radius:999px}'+
'.chip.blocked{background:rgba(34,197,94,.15);color:#86efac}.chip.prevented{background:rgba(245,165,36,.16);color:#fcd34d}'+
'.chip.overflow{background:#ef4444;color:#fff}.chip.active{background:rgba(148,163,184,.16);color:#cbd5e1}'+
'.inc .type{color:#93a4b8;font-size:13px;margin-bottom:6px}'+
'.sec{font-size:11px;color:#7f93a6;text-transform:uppercase;letter-spacing:.5px;margin:14px 0 6px}'+
'.step,.resp{display:flex;gap:9px;align-items:baseline;font-size:13.5px;padding:3px 0}'+
'.tid{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px;color:#fca5a5;background:rgba(239,68,68,.1);padding:1px 7px;border-radius:5px;flex:none}'+
'.tid.def{color:#7fd8c4;background:rgba(23,135,111,.12)}'+
'.resp .ok{color:#86efac;font-weight:700;flex:none;width:86px}'+
'.count{display:inline-block;background:rgba(23,135,111,.15);color:#7fd8c4;font-weight:700;font-size:12px;padding:3px 11px;border-radius:999px;margin-bottom:8px}'+
'.out{font-size:13.5px;margin-top:10px;padding-top:10px;border-top:1px solid #1c2838;color:#cdd8e6}'+
'table{width:100%;border-collapse:collapse;font-size:13px}'+
'th,td{text-align:left;padding:8px 10px;border-bottom:1px solid #1c2838;vertical-align:top}'+
'th{color:#93a4b8;font-size:11px;text-transform:uppercase;letter-spacing:.5px}'+
'.posture{display:grid;grid-template-columns:1fr 1fr;gap:8px}'+
'@media(max-width:640px){.posture{grid-template-columns:1fr}}'+
'.pr{display:flex;align-items:center;gap:9px;background:#0c141e;border:1px solid #1c2838;border-radius:9px;padding:9px 12px;font-size:13px}'+
'.pd{width:9px;height:9px;border-radius:50%;flex:none}.pon{background:#22c55e}.poff{background:#55657a}'+
'.save{position:fixed;top:16px;right:16px;background:#17876f;color:#fff;border:none;border-radius:9px;padding:10px 16px;font-size:13px;font-weight:700;cursor:pointer;font-family:inherit}'+
'.foot{color:#6f8198;font-size:12px;margin-top:30px;border-top:1px solid #1c2838;padding-top:16px}';

function genReport(){
  var now=new Date(), mins=Math.floor((now-SESSION_START)/60000);
  var dur=mins<1?'under a minute':(mins<60?mins+' min':(Math.floor(mins/60)+' h '+(mins%60)+' min'));
  var total=INCIDENTS.length, byO={blocked:0,prevented:0,overflow:0,active:0};
  INCIDENTS.forEach(function(i){byO[incOutcome(i)]++;});
  var contained=byO.blocked+byO.prevented, stClass, stTxt;
  if(total===0){stClass='ok';stTxt='NO INCIDENTS - SYSTEM NOMINAL';}
  else if(byO.overflow>0){stClass='bad';stTxt=byO.overflow+' OF '+total+' ATTACK(S) REACHED OVERFLOW';}
  else{stClass='ok';stTxt='ALL '+total+' ATTACK(S) CONTAINED';}
  function tile(n,l){return '<div class="tile"><div class="n">'+n+'</div><div class="l">'+l+'</div></div>';}
  var R=[];
  R.push('<!doctype html><html lang="en"><head><meta charset="utf-8">');
  R.push('<meta name="viewport" content="width=device-width,initial-scale=1"><title>ICS Incident Report</title>');
  R.push('<style>'+REPORT_CSS+'</style></head><body>');
  R.push('<div class="rhead"><div class="wrap"><h1>ICS Security &mdash; Incident Report</h1>'+
    '<div class="sub">Crude-Oil Refinery Testbed &middot; Modbus/TCP false-data injection vs. layered defense</div>'+
    '<div class="meta">Generated '+now.toLocaleString()+' &middot; session monitored for '+dur+' (since '+SESSION_START.toLocaleTimeString()+')</div></div></div>');
  R.push('<div class="wrap">');
  R.push('<span class="status '+stClass+'">'+stTxt+'</span>');
  R.push('<div class="tiles">'+tile(total,'Attacks detected')+tile(contained,'Contained')+
    tile(byO.prevented,'Overflows prevented')+tile(byO.overflow,'Overflows')+'</div>');
  if(total===0){
    R.push('<p style="color:#93a4b8;font-size:14px;margin:18px 0">No false-data-injection attempts were observed on the testbed during this monitoring window. All seven defensive controls reported nominal, with no alarms and no interlock trips.</p>');
  } else {
    R.push('<h2>Incidents</h2>');
    INCIDENTS.forEach(function(i){
      var oc=incOutcome(i);
      var ocL={blocked:'Blocked at conduit',prevented:'Overflow prevented',overflow:'OVERFLOW',active:'In progress'}[oc];
      var resp=respondedControls(i);
      R.push('<div class="inc"><div class="top"><div class="ttl">Incident #'+i.n+' &middot; '+fmtClock(i.startWall)+'</div><span class="chip '+oc+'">'+ocL+'</span></div>');
      R.push('<div class="type">ARP-spoof man-in-the-middle false-data injection &mdash; '+(i.adaptive?'adaptive (forged heartbeat)':'naive (frozen replay)')+' &middot; peak real level '+i.peak.toFixed(1)+' cm</div>');
      R.push('<div class="sec">Attack chain &middot; MITRE ATT&amp;CK for ICS</div>');
      CHAIN.forEach(function(c){var m=MIT[c[0]];R.push('<div class="step"><span class="tid">'+m[0]+'</span><span>'+c[1]+'</span></div>');});
      R.push('<div class="sec">Defensive response</div>');
      if(resp.length===0){R.push('<div class="resp"><span style="color:#fca5a5">No active control responded &mdash; the attack ran unopposed.</span></div>');}
      else{
        R.push('<div class="count">Detected / stopped by '+resp.length+' of 7 controls</div>');
        resp.forEach(function(k){var c=CTRL[k], det=i.det[k];
          var mids=c.mit.map(function(x){return '<span class="tid def">'+MIT[x][0]+'</span>';}).join(' ');
          R.push('<div class="resp"><span class="ok">'+c.act.toUpperCase()+'</span><span><b>'+c.nm+'</b> '+mids+' <span style="color:#7f93a6">&middot; '+fmtClock(det)+'</span></span></div>');});
        if(i.det.liveEv){R.push('<div class="resp"><span class="ok" style="color:#cbd5e1">EVADED</span><span>Data-liveness evaded by the forged heartbeat &mdash; handed off to the independent safety interlock</span></div>');}
      }
      var os={blocked:'The forged write was rejected at the conduit; the attack never reached the PLC and the process was unaffected.',
        prevented:'The telemetry channel was compromised, but the independent safety interlock read the true level and latched the pump off &mdash; physical overflow was prevented.',
        overflow:'No effective control was deployed; the tank exceeded the 100 cm overflow line.',
        active:'Attack in progress at report time.'}[oc];
      R.push('<div class="out">'+os+'</div></div>');
    });
  }
  var posture=[['Network segmentation',true,'IT/OT zones (always enforced)'],['Anti-ARP monitor',S.def.arp,''],
    ['DPI firewall',S.def.fw,''],['Setpoint bounds',S.def.fw,'enforced within the firewall'],
    ['mTLS conduit',S.def.tls,''],['Data-liveness',S.def.live,''],['Safety interlock',S.def.lock,'']];
  R.push('<h2>Defensive posture &mdash; 7 controls</h2><div class="posture">');
  posture.forEach(function(p){R.push('<div class="pr"><span class="pd '+(p[1]?'pon':'poff')+'"></span><span><b>'+p[0]+'</b>'+(p[2]?' <span style="color:#7f93a6">&middot; '+p[2]+'</span>':'')+'</span><span style="margin-left:auto;color:'+(p[1]?'#86efac':'#7f93a6')+';font-size:12px;font-weight:700">'+(p[1]?'DEPLOYED':'OFF')+'</span></div>');});
  R.push('</div>');
  var COV=[['T0830','Adversary-in-the-Middle','Anti-ARP &middot; segmentation &middot; mTLS','Maroochy (2000)'],
    ['T0855','Unauthorized Command Message','DPI firewall &middot; mTLS','Industroyer (2016)'],
    ['T0836','Modify Parameter','Setpoint bounds (firewall)','Oldsmar (2021)'],
    ['T0856','Spoof Reporting Message','Data-liveness monitor','Stuxnet (2010)'],
    ['T0831','Manipulation of Control','Safety interlock','Buncefield (2005)'],
    ['T0880','Loss of Safety','Firewall safety-reg lock &middot; interlock','TRITON (2017)']];
  R.push('<h2>MITRE ATT&amp;CK for ICS coverage</h2><table><tr><th>Technique</th><th>Name</th><th>Control(s)</th><th>Historical case</th></tr>');
  COV.forEach(function(c){R.push('<tr><td><span class="tid def">'+c[0]+'</span></td><td>'+c[1]+'</td><td>'+c[2]+'</td><td style="color:#93a4b8">'+c[3]+'</td></tr>');});
  R.push('</table>');
  R.push('<div class="foot">Automated report from the ICS Live Simulator &middot; Crude-Oil Refinery Testbed. Prepared by Mohamed Medhat &middot; CCY4301 Cyber-Physical Systems Security.</div>');
  R.push('</div>');
  R.push('<button class="save" onclick="saveReport()">&#8681; Save as HTML</button>');
  R.push('<scr'+'ipt>function saveReport(){var h="<!doctype html>\\n"+document.documentElement.outerHTML;var b=new Blob([h],{type:"text/html"});var a=document.createElement("a");a.href=URL.createObjectURL(b);a.download="ics-incident-report.html";document.body.appendChild(a);a.click();a.remove();}</scr'+'ipt>');
  R.push('</body></html>');
  var blob=new Blob([R.join('')],{type:'text/html'});
  var w=window.open(URL.createObjectURL(blob),'_blank');
  if(!w)alert('Please allow pop-ups to view the incident report.');
}

// ================= state / sim =================
var S, hist, raf, last;
function fresh(){return{level:60,op:60,setpoint:72,auto:true,pumpManual:false,valve:true,
  pump:false,attack:false,adaptive:false,tripped:false,latched:false,frozen:60,tAtk:0,t:0,
  def:{fw:false,tls:false,lock:true,arp:false,live:false},alarm:{arp:false,live:false}};}
function syncUI(){
  document.getElementById('sp').value=S.setpoint;document.getElementById('spv').textContent=S.setpoint+' cm';
  document.getElementById('auto').checked=S.auto;document.getElementById('pumpSw').checked=S.pumpManual;
  document.getElementById('valveSw').checked=S.valve;document.getElementById('adapt').checked=S.adaptive;
  DEFS.forEach(function(d){document.getElementById('d_'+d.k).checked=S.def[d.k];});
  var b=document.getElementById('atkBtn');
  if(S.attack){b.classList.add('on');b.innerHTML='&#9632; Stop attack';}
  else{b.classList.remove('on');b.innerHTML='&#9888; Launch ARP-spoof MITM attack';}
}
function resetSim(){if(curInc)endIncident();S=fresh();hist=[];syncUI();}
function toggleAttack(){S.attack=!S.attack;
  if(S.attack){S.tAtk=S.t;S.frozen=S.level;S.alarm={arp:false,live:false};startIncident();}else{S.latched=false;endIncident();}
  syncUI();}
function runScenario(id){var s=SCN.find(function(x){return x.id===id});if(!s)return;
  if(curInc)endIncident();
  S=fresh();hist=[];S.def=Object.assign({},s.def);S.adaptive=s.adaptive;
  if(s.atk){S.attack=true;S.tAtk=0;S.frozen=S.level;startIncident();}
  syncUI();}

var DT=0.1;
function step(){
  var blocked=S.attack&&(S.def.fw||S.def.tls),activeAtk=S.attack&&!blocked;
  if(!S.def.lock)S.latched=false;
  if(S.def.lock&&S.level>=95)S.latched=true;
  S.tripped=S.latched;
  if(S.latched){S.pump=false;}
  else if(activeAtk){S.pump=true;}
  else if(S.auto){if(S.level<S.setpoint-0.5)S.pump=true;else if(S.level>S.setpoint+0.5)S.pump=false;}
  else{S.pump=S.pumpManual;}
  var dL=0;
  if(S.pump)dL+=2.0*DT;
  else if(S.latched){if(S.level>70)dL-=2.5*DT;}
  else if(S.valve)dL-=2.5*DT;
  S.level+=dL;if(S.level>120)S.level=120;if(S.level<0)S.level=0;
  if(activeAtk)S.op=S.frozen;else S.op=S.level;
  var dta=S.t-S.tAtk;
  S.alarm.arp=activeAtk&&S.def.arp&&dta>=0.8;
  S.alarm.live=activeAtk&&S.def.live&&!S.adaptive&&dta>=4.0;
  S.t+=DT;hist.push({t:S.t,r:S.level,o:S.op});if(hist.length>420)hist.shift();
}
function render(){
  var blocked=S.attack&&(S.def.fw||S.def.tls),activeAtk=S.attack&&!blocked;
  logTick(activeAtk);
  var pct=Math.max(0,Math.min(100,S.level/120*100));
  document.getElementById('liquid').style.height=pct+'%';
  document.getElementById('tank').classList.toggle('hot',S.level>=100);
  document.getElementById('procCard').classList.toggle('attacking',activeAtk);
  document.getElementById('hazard').classList.toggle('on',activeAtk);
  document.getElementById('realNum').textContent=S.level.toFixed(0);
  document.getElementById('opNum').textContent=S.op.toFixed(0);
  document.getElementById('lineOf').style.bottom=(100/120*300)+'px';
  document.getElementById('lineTr').style.bottom=(95/120*300)+'px';
  var ot=document.getElementById('opTag');
  if(activeAtk){ot.textContent='FROZEN - operator blind (+'+(S.level-S.op).toFixed(0)+' cm off)';ot.style.color='var(--bad)';}
  else{ot.textContent='matches reality';ot.style.color='var(--good)';}
  document.getElementById('pumpTxt').textContent=S.pump?'ON':'OFF';
  document.getElementById('pumpDot').className='dot '+(S.pump?'d-warn':'d-off');
  document.getElementById('valveTxt').textContent=S.valve?'OPEN':'CLOSED';
  document.getElementById('valveDot').className='dot '+(S.valve?'d-on':'d-off');
  setDef('st_fw',S.def.fw?(S.attack?['BLOCKED','block']:['inspecting','']):['off','']);
  setDef('st_tls',S.def.tls?(S.attack?['ciphertext','block']:['armed','']):['off','']);
  setDef('st_lock',S.def.lock?(S.tripped?['TRIPPED 95.6','trip']:['armed','']):['off','']);
  setDef('st_arp',S.def.arp?(S.alarm.arp?['ALARM','alarm']:['monitoring','']):['off','']);
  setDef('st_live',S.def.live?(S.alarm.live?['ALARM','alarm']:(activeAtk&&S.adaptive?['evaded','evaded']:['monitoring',''])):['off','']);
  var sb=document.getElementById('sysBadge');
  if(S.level>=100){sb.className='sysbadge s-overflow';sb.textContent='OVERFLOW';}
  else if(activeAtk&&S.tripped){sb.className='sysbadge s-prevented';sb.textContent='OVERFLOW PREVENTED';}
  else if(activeAtk){sb.className='sysbadge s-attack';sb.textContent='UNDER ATTACK';}
  else if(S.attack&&blocked){sb.className='sysbadge s-prevented';sb.textContent='ATTACK BLOCKED';}
  else{sb.className='sysbadge s-nominal';sb.textContent='SYSTEM NOMINAL';}
  document.getElementById('explain').innerHTML=explainText(activeAtk,blocked);
  drawChart();
}
function setDef(id,a){var e=document.getElementById(id);e.textContent=a[0];e.className='st '+(a[1]||'');}
function explainText(activeAtk,blocked){
  if(!S.attack)return 'Steady state. The controller holds the level near the setpoint. Launch the attack to see the real level rise while the operator view stays frozen.';
  if(blocked)return S.def.fw?'The <b>DPI firewall</b> rejected the forged pump-on write at the conduit, so the attack never reaches the PLC - the process is unaffected.'
      :'The <b>mTLS tunnel</b> means the attacker sees only ciphertext and cannot forge a valid write - the attack fails on the protected channel.';
  var m=['<b>Attack active:</b> pump forced ON, operator frozen at '+S.frozen.toFixed(0)+' cm.'];
  if(S.def.arp)m.push(S.alarm.arp?'Anti-ARP <b>alarm raised</b>.':'Anti-ARP will alarm shortly.');
  if(S.def.live)m.push(S.adaptive?'Liveness <b>evaded</b> (adaptive heartbeat).':(S.alarm.live?'Liveness <b>alarm raised</b>.':'Liveness will alarm after a 4 s stall.'));
  if(S.def.lock)m.push(S.tripped?'Safety interlock <b>tripped</b> - overflow prevented.':'Safety interlock will trip at 95 cm.');
  else if(S.level>=100)m.push('No interlock - the tank <b>overflowed</b>.');
  return m.join(' ');
}
function drawChart(){
  var c=document.getElementById('chart'),dpr=window.devicePixelRatio||1,w=c.clientWidth,h=c.clientHeight;
  c.width=w*dpr;c.height=h*dpr;var x=c.getContext('2d');x.scale(dpr,dpr);x.clearRect(0,0,w,h);
  var pl=34,pr=10,pt=10,pb=18,iw=w-pl-pr,ih=h-pt-pb,ymax=120,win=42,t1=S.t,t0=Math.max(0,t1-win);
  function X(t){return pl+(t-t0)/win*iw}function Y(v){return pt+ih-(v/ymax)*ih}
  x.strokeStyle='#1e2b40';x.fillStyle='#7f91a8';x.font='10px sans-serif';x.lineWidth=1;
  for(var g=0;g<=120;g+=30){x.beginPath();x.moveTo(pl,Y(g));x.lineTo(w-pr,Y(g));x.stroke();x.fillText(g,8,Y(g)+3);}
  x.setLineDash([5,3]);x.strokeStyle='#ef4444';x.beginPath();x.moveTo(pl,Y(100));x.lineTo(w-pr,Y(100));x.stroke();
  x.strokeStyle='#f5a524';x.beginPath();x.moveTo(pl,Y(95));x.lineTo(w-pr,Y(95));x.stroke();x.setLineDash([]);
  function pl2(k,c2){x.strokeStyle=c2;x.lineWidth=2;x.beginPath();var st=true;
    for(var i=0;i<hist.length;i++){var p=hist[i];if(p.t<t0)continue;var px=X(p.t),py=Y(p[k]);if(st){x.moveTo(px,py);st=false}else x.lineTo(px,py);}x.stroke();}
  pl2('o','#f472b6');pl2('r','#38bdf8');
}

// ================= build panels =================
function buildDefs(){var w=document.getElementById('defWrap');w.innerHTML='';
  DEFS.forEach(function(d){var r=document.createElement('div');r.className='defrow';
    r.innerHTML='<label class="sw def"><input type="checkbox" id="d_'+d.k+'"><span></span></label>'+
      '<div class="nm" style="flex:1">'+d.nm+'</div><span class="st" id="st_'+d.k+'">off</span>'+
      '<button class="info" title="Explain">&#9432;</button>';
    r.querySelector('input').addEventListener('change',function(e){S.def[d.k]=e.target.checked;});
    r.querySelector('.info').addEventListener('click',function(){explainDef(d.k);});
    w.appendChild(r);});
}
function buildScn(){var w=document.getElementById('scnWrap');w.innerHTML='';
  SCN.forEach(function(s){var el=document.createElement('div');el.className='scn';
    el.innerHTML='<button class="go">'+s.nm+'</button><button class="info" title="Explain">&#9432;</button>';
    el.querySelector('.go').addEventListener('click',function(){runScenario(s.id);});
    el.querySelector('.info').addEventListener('click',function(){explainScn(s.id);});
    w.appendChild(el);});
}
// ================= modals =================
function setWide(on){var c=document.querySelector('.modalcard');if(c)c.classList.toggle('wide',!!on);}
function openModal(html){setWide(false);document.getElementById('modalbody').innerHTML=html;document.getElementById('modal').classList.add('show');}
function closeModal(){document.getElementById('modal').classList.remove('show');}
function explainDef(k){var d=DEFS.find(function(x){return x.k===k});
  openModal('<span class="mtag" style="background:'+d.col+'22;color:'+d.col+'">'+d.tag+'</span>'+
    '<h3>'+d.nm+'</h3>'+
    '<div class="mrow"><div class="mk">What it is</div><div>'+d.what+'</div></div>'+
    '<div class="mrow"><div class="mk">What it stops</div><div>'+d.stops+'</div></div>'+
    '<div class="mrow"><div class="mk">Measured result</div><div class="mnum">'+d.result+'</div></div>');}
function explainScn(id){var s=SCN.find(function(x){return x.id===id});
  openModal('<span class="mtag" style="background:#3b82f622;color:#93c5fd">Scenario</span><h3>'+s.nm+'</h3>'+
    '<p style="font-size:15px;line-height:1.6;color:#cdd8e6">'+s.ex+'</p>'+
    '<button onclick="runScenario(\''+id+'\');closeModal()" style="margin-top:8px">&#9654; Run this scenario</button>');}
function topologyMap(){
  function node(x,y,s,ic,col,bg){var r=s/2;
    return '<g transform="translate('+(x-r)+','+(y-r)+')">'+
      '<rect width="'+s+'" height="'+s+'" rx="12" fill="'+(bg||'#0c141e')+'" stroke="'+col+'" stroke-width="1.6"/>'+
      '<g transform="translate('+((s-40)/2)+','+((s-40)/2)+') scale('+(40/48)+')" style="color:'+col+'">'+SVGI[ic]+'</g></g>';}
  function lbl(x,y,t,col,sz,a){return '<text x="'+x+'" y="'+y+'" fill="'+(col||'#93a4b8')+'" font-size="'+(sz||12)+'" text-anchor="'+(a||'middle')+'" font-family="-apple-system,Segoe UI,sans-serif">'+t+'</text>';}
  // callout: small circle on the exact point + thin leader line + numbered chip + clear label text
  function call(ax,ay,lx,ly,n,text,col,side){
    var tx = side==='left' ? lx-16 : lx+16, ta = side==='left' ? 'end' : 'start';
    return '<path d="M'+ax+' '+ay+'L'+lx+' '+ly+'" stroke="'+col+'" stroke-width="1" opacity=".55" fill="none"/>'+
      '<circle cx="'+ax+'" cy="'+ay+'" r="4.5" fill="#0c141e" stroke="'+col+'" stroke-width="2"/>'+
      '<circle cx="'+lx+'" cy="'+ly+'" r="10.5" fill="'+col+'" stroke="#0c141e" stroke-width="1.5"/>'+
      '<text x="'+lx+'" y="'+(ly+4)+'" fill="#fff" font-size="12" font-weight="700" text-anchor="middle" font-family="sans-serif">'+n+'</text>'+
      '<text x="'+tx+'" y="'+(ly+4)+'" fill="#d4deea" font-size="12.5" text-anchor="'+ta+'" font-family="-apple-system,Segoe UI,sans-serif">'+text+'</text>';}
  var S=['<svg class="lmap" viewBox="0 0 1000 580" xmlns="http://www.w3.org/2000/svg">'];
  S.push('<defs><marker id="ar" markerWidth="9" markerHeight="9" refX="7.5" refY="4.5" orient="auto"><path d="M0 0L9 4.5L0 9z" fill="#ef4444"/></marker>'+
         '<marker id="ag" markerWidth="9" markerHeight="9" refX="7.5" refY="4.5" orient="auto"><path d="M0 0L9 4.5L0 9z" fill="#5b6b7d"/></marker></defs>');
  // zones
  S.push('<rect x="28" y="200" width="680" height="300" rx="16" fill="rgba(91,107,125,.05)" stroke="#3a4656" stroke-width="1.5" stroke-dasharray="6 4"/>');
  S.push(lbl(46,224,'OT segment · ics_net 172.20.0.0/24','#7f93a6',12,'start'));
  S.push('<rect x="812" y="200" width="160" height="150" rx="16" fill="rgba(91,107,125,.05)" stroke="#3a4656" stroke-width="1.5" stroke-dasharray="6 4"/>');
  S.push(lbl(892,340,'IT zone · it_zone','#7f93a6',11));
  // links (drawn first, under nodes)
  S.push('<path d="M164 345H291" stroke="#5b6b7d" stroke-width="10" stroke-linecap="round"/>');
  S.push('<path d="M369 345H561" stroke="#5b6b7d" stroke-width="3"/>');
  // conduit box on the Modbus link
  S.push('<rect x="432" y="323" width="74" height="44" rx="8" fill="rgba(23,135,111,.1)" stroke="#17876f" stroke-width="1.3" stroke-dasharray="4 3"/>');
  S.push('<g transform="translate(441,331) scale(.52)" style="color:#5fd3bc">'+SVGI.firewall+'</g>');
  S.push('<g transform="translate(471,331) scale(.52)" style="color:#5fd3bc">'+SVGI.mtls+'</g>');
  // attacker dual-home to IT foothold (high arc over the top, clear of labels)
  S.push('<path d="M470 90C650 50 845 86 888 236" stroke="#5b6b7d" stroke-width="2" stroke-dasharray="5 4" fill="none" marker-end="url(#ag)"/>');
  S.push(lbl(700,60,'dual-homed','#7f93a6',10));
  S.push(node(895,262,56,'attacker','#9fb1c4')); S.push(lbl(895,308,'IT foothold','#9fb1c4',11));
  // attack arrows (red dashed)
  S.push('<path d="M432 134L458 319" stroke="#ef4444" stroke-width="2" stroke-dasharray="5 4" fill="none" marker-end="url(#ar)"/>');
  S.push('<path d="M410 122C360 172 336 250 332 310" stroke="#ef4444" stroke-width="2" stroke-dasharray="5 4" fill="none" marker-end="url(#ar)"/>');
  S.push('<path d="M452 122C502 172 562 250 596 310" stroke="#ef4444" stroke-width="2" stroke-dasharray="5 4" fill="none" marker-end="url(#ar)"/>');
  // defense loopback (interlock) PLC -> tank
  S.push('<path d="M330 383C270 455 180 455 120 388" stroke="#17876f" stroke-width="2" stroke-dasharray="4 3" fill="none"/>');
  // nodes + direct names (in clear space under/over each icon)
  S.push(node(120,345,84,'tank','#9fb1c4')); S.push(lbl(120,406,'Refinery tank T-101','#cdd8e6',12));
  S.push(node(330,345,74,'plc','#9fb1c4'));   S.push(lbl(330,406,'PLC','#cdd8e6',12));
  S.push(node(600,345,74,'hmi','#9fb1c4'));    S.push(lbl(600,406,'HMI · operator','#cdd8e6',12));
  S.push(node(430,96,76,'attacker','#fca5a5','rgba(239,68,68,.07)')); S.push(lbl(430,46,'Attacker · MITM','#fca5a5',12));
  // small quiet link labels in clear gaps
  S.push(lbl(227,334,'pump / valve I/O','#7f93a6',10));
  // ===== callouts: circle on the point -> leader -> label in clear space =====
  // attack (labels along the clear top band, y~150)
  S.push(call(452,250, 566,150, '2','ARP spoof (L2)','#ef4444','right'));
  S.push(call(336,250, 158,150, '3','inject pump ON','#ef4444','right'));
  S.push(call(566,250, 700,150, '4','replay to HMI','#ef4444','right'));
  // defence (labels along the clear bottom band, y~525-548, staggered)
  S.push(call(120,388,  96,548, '9','safety interlock','#17876f','right'));
  S.push(call(418,345, 256,548, '5','anti-ARP monitor','#17876f','right'));
  S.push(call(450,345, 404,525, '7','DPI firewall','#17876f','right'));
  S.push(call(488,345, 556,548, '6','mTLS conduit','#17876f','right'));
  S.push(call(556,345, 706,525, '8','data-liveness','#17876f','right'));
  S.push('</svg>');
  return S.join('');
}
function showLayers(){
  var groups={env:'Environment — the testbed',atk:'The attack — stealthy paired-replay FDI',def:'The layered defence'};
  var gcol={env:'#9fb1c4',atk:'#fca5a5',def:'#7fd8c4'};
  var html='<h3>Project in layers</h3>'+
    '<p style="color:var(--mut);font-size:13px;margin:0 0 10px">Each layer is drawn as a real component — numbered, with its properties and what it links to — from the environment, through the attack, to the defence-in-depth.</p>'+
    '<div class="llegend"><b><span class="lkey" style="background:#5b6b7d"></span>Environment</b>'+
    '<b><span class="lkey" style="background:#ef4444"></span>Attack</b>'+
    '<b><span class="lkey" style="background:#17876f"></span>Defence</b></div>'+
    topologyMap();
  ['env','atk','def'].forEach(function(g){
    html+='<div class="lgroup" style="color:'+gcol[g]+'">'+groups[g]+'</div><div class="lgrid">';
    LAYERS.filter(function(L){return L.g===g;}).forEach(function(L){
      var props=L.props.map(function(p){return '<li>'+p+'</li>';}).join('');
      html+='<div class="lcard g-'+L.g+'"><div class="licon">'+iconSVG(L.ic,34)+'</div>'+
        '<div style="flex:1;min-width:0"><div class="lno">'+L.no+'</div>'+
        '<div class="lnm">'+L.nm+'</div><ul class="lprops">'+props+'</ul>'+
        '<div class="llink">→ '+L.link+'</div></div></div>';
    });
    html+='</div>';
  });
  openModal(html); setWide(true);
}
document.addEventListener('keydown',function(e){if(e.key==='Escape')closeModal();});

function loop(ts){if(!last)last=ts;if(ts-last>=100){step();render();last=ts;}raf=requestAnimationFrame(loop);}
buildDefs();buildScn();resetSim();render();raf=requestAnimationFrame(loop);
</script>
</body></html>
"""

if __name__ == "__main__":
    print("ICS Refinery Simulator -> http://%s:%d   (Ctrl+C to stop)" % (HOST, PORT))
    APP.run(host=HOST, port=PORT, debug=False)
