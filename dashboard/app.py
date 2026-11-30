import sys
sys.path.insert(0, "/app")
from flask import Flask, jsonify
from pymodbus.client import ModbusTcpClient
from shared.config import PLC_IP, MODBUS_PORT, TANK_MAX_CM

app = Flask(__name__)

PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ICS HMI Dashboard</title>
<style>
:root{--bg:#0a1c31;--panel:#0f2740;--cyan:#35d0e0;--ok:#36d399;--bad:#ef4444;--text:#e6f0f7;--muted:#8aa6bd}
*{box-sizing:border-box}body{margin:0;font-family:"Segoe UI",system-ui,sans-serif;background:var(--bg);color:var(--text)}
header{padding:18px 24px;border-bottom:1px solid #18354f;display:flex;align-items:center;justify-content:space-between}
h1{font-size:18px;margin:0}.sub{color:var(--muted);font-size:12px}
.wrap{display:grid;grid-template-columns:260px 1fr;gap:24px;padding:24px;max-width:900px;margin:0 auto}
.card{background:var(--panel);border:1px solid #18354f;border-radius:14px;padding:20px}
.tank{position:relative;width:120px;height:260px;margin:12px auto;border:3px solid #2b4d6e;border-radius:0 0 14px 14px;background:#08182a;overflow:hidden}
.water{position:absolute;bottom:0;left:0;right:0;height:0;background:linear-gradient(180deg,#2aa7e0,#1c6fb0);transition:height .4s,background .4s}
.redline{position:absolute;left:0;right:0;border-top:2px dashed var(--bad)}
.lvl{font-size:30px;font-weight:700;margin-top:8px;text-align:center}.lvl small{font-size:14px;color:var(--muted);font-weight:400}
.row{display:flex;gap:16px;flex-wrap:wrap}
.stat{flex:1;min-width:120px;background:#0c2036;border:1px solid #173650;border-radius:10px;padding:14px}
.stat .k{color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.5px}.stat .v{font-size:20px;font-weight:700;margin-top:4px}
.led{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:6px;vertical-align:middle}
.on{background:var(--ok);box-shadow:0 0 8px var(--ok)}.off{background:#44607c}
.banner{margin-top:18px;padding:14px 18px;border-radius:10px;font-weight:700;text-align:center}
.b-ok{background:rgba(54,211,153,.12);color:var(--ok);border:1px solid rgba(54,211,153,.4)}
.b-bad{background:rgba(239,68,68,.14);color:#ffb4b4;border:1px solid rgba(239,68,68,.5);animation:pulse 1s infinite}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.55}}.dot{color:var(--cyan)}
</style></head><body>
<header><div><h1><span class="dot">&#9679;</span> ICS HMI &mdash; Crude Oil Tank - Refinery</h1>
<div class="sub">Modbus/TCP &middot; live PLC telemetry</div></div>
<div class="sub" id="clock"></div></header>
<div class="wrap">
<div class="card"><div class="tank"><div class="redline" id="redline"></div><div class="water" id="water"></div></div>
<div class="lvl"><span id="level">--</span> <small>/ <span id="max">100</span> cm</small></div></div>
<div class="card"><div class="row">
<div class="stat"><div class="k">Pump</div><div class="v"><span class="led off" id="pumpled"></span><span id="pump">--</span></div></div>
<div class="stat"><div class="k">Valve</div><div class="v"><span class="led off" id="valveled"></span><span id="valve">--</span></div></div>
<div class="stat"><div class="k">Safety latch</div><div class="v"><span class="led off" id="safeled"></span><span id="safety">--</span></div></div>
<div class="stat"><div class="k">High setpoint</div><div class="v"><span id="setpoint">--</span> cm</div></div>
</div><div class="banner b-ok" id="banner">SYSTEM NOMINAL</div></div></div>
<script>
const $=id=>document.getElementById(id);
async function poll(){try{
const r=await fetch('/api/state');const d=await r.json();
if(d.error){$('banner').className='banner b-bad';$('banner').textContent='PLC UNREACHABLE';return;}
const max=d.max||100,pct=Math.max(0,Math.min(100,(d.level/max)*100)),high=d.level>=(max-5);
$('level').textContent=d.level;$('max').textContent=max;
const w=$('water');w.style.height=pct+'%';
w.style.background=high?'linear-gradient(180deg,#ef4444,#b01c1c)':'linear-gradient(180deg,#2aa7e0,#1c6fb0)';
$('redline').style.bottom=((max-5)/max*100)+'%';
$('pump').textContent=d.pump?'ON':'OFF';$('pumpled').className='led '+(d.pump?'on':'off');
$('valve').textContent=d.valve?'OPEN':'CLOSED';$('valveled').className='led '+(d.valve?'on':'off');
$('safety').textContent=d.safety?'TRIPPED':'armed';$('safeled').className='led '+(d.safety?'on':'off');
$('setpoint').textContent=d.setpoint;
const b=$('banner');
if(d.safety){b.className='banner b-bad';b.textContent='SAFETY INTERLOCK ENGAGED - EMERGENCY DRAIN';}
else if(d.level>=max){b.className='banner b-bad';b.textContent='TANK OVERFLOW - OIL SPILL';}
else if(high){b.className='banner b-bad';b.textContent='HIGH LEVEL WARNING';}
else{b.className='banner b-ok';b.textContent='SYSTEM NOMINAL';}
}catch(e){}}
setInterval(function(){$('clock').textContent=new Date().toLocaleTimeString();},1000);
setInterval(poll,500);poll();
</script></body></html>"""

@app.route("/")
def index():
    return PAGE

@app.route("/api/state")
def state():
    c = ModbusTcpClient(PLC_IP, port=MODBUS_PORT)
    try:
        c.connect()
        r = c.read_holding_registers(0, count=5).registers
        return jsonify(level=r[0], pump=r[1], valve=r[2],
                       setpoint=r[3], safety=r[4], max=TANK_MAX_CM)
    except Exception as e:
        return jsonify(error=str(e)), 500
    finally:
        c.close()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080)
