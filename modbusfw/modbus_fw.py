import socket, threading, sys, time, os
sys.path.insert(0, "/app")
from shared.config import (PLC_IP, MODBUS_PORT, HMI_IP,
                           REG_PUMP, REG_VALVE, REG_HIGH_SETPOINT, REG_SAFETY)
LISTEN_PORT = int(os.environ.get("FW_LISTEN_PORT", "502"))
# Where the DPI listens and where it forwards. Defaults keep the original
# network-facing behaviour; the Phase 2.8 loopback-collapsed design sets listen
# to 127.0.0.1 and PLC target to 127.0.0.1 so the leg never touches the network.
FW_LISTEN_ADDR = os.environ.get("FW_LISTEN_ADDR", "0.0.0.0")
FW_PLC_HOST = os.environ.get("FW_PLC_HOST", PLC_IP)
FW_PLC_PORT = int(os.environ.get("FW_PLC_PORT", str(MODBUS_PORT)))
WRITE_FCS = {5, 6, 15, 16, 23}        # FC23 now covered
ALLOWED_WRITE_REGS = {REG_PUMP, REG_VALVE, REG_HIGH_SETPOINT}
# Authorized write sources. Defaults to the HMI IP; override with the
# AUTHORIZED_WRITERS env var (comma-separated) - e.g. in the Phase 2.8 chained
# deployment this is set to the stunnel-server IP, which is the only host allowed
# to reach the DPI once identity is enforced cryptographically upstream.
AUTHORIZED_WRITERS = set(
    w.strip() for w in os.environ.get("AUTHORIZED_WRITERS", HMI_IP).split(",") if w.strip()
)
SETPOINT_MIN, SETPOINT_MAX = 50, 90
KEY_FILE = "/app/KEY"
LEVEL_REG = 0; HIGH_LEVEL = 85; MAX_SETPOINT_DELTA = 15
_last_setpoint = {"v": None}
def log(m): print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True)
def read_level():
    try:
        s=socket.create_connection((FW_PLC_HOST,FW_PLC_PORT),timeout=1)
        s.sendall(b"\x00\x01\x00\x00\x00\x06\x01\x03"+LEVEL_REG.to_bytes(2,"big")+(1).to_bytes(2,"big"))
        r=s.recv(256); s.close()
        if len(r)>=11 and r[7]==0x03: return int.from_bytes(r[9:11],"big")
    except Exception: return None
    return None
def recv_exact(sock,n):
    buf=b""
    while len(buf)<n:
        c=sock.recv(n-len(buf))
        if not c: return None
        buf+=c
    return buf
def read_frame(sock):
    h=recv_exact(sock,6)
    if h is None: return None
    rest=recv_exact(sock,int.from_bytes(h[4:6],"big"))
    if rest is None: return None
    return h+rest
def regs_written(frame):
    fc=frame[7]
    try:
        if fc in (5,6): return [int.from_bytes(frame[8:10],"big")]
        if fc in (15,16):
            start=int.from_bytes(frame[8:10],"big"); qty=int.from_bytes(frame[10:12],"big")
            return list(range(start,start+qty))
        if fc==23:
            wstart=int.from_bytes(frame[12:14],"big"); wqty=int.from_bytes(frame[14:16],"big")
            return list(range(wstart,wstart+wqty))
    except Exception: return []
    return None
def vals_written(frame):
    # Phase 2.2 fix: map each written holding-register -> value, for FC6/16/23
    # (and coil FC5/15 as 0/1), so value/semantic checks apply to ALL write FCs,
    # not just single-register FC6.
    fc=frame[7]; out={}
    try:
        if fc==6:  out[int.from_bytes(frame[8:10],"big")]=int.from_bytes(frame[10:12],"big")
        elif fc==5: out[int.from_bytes(frame[8:10],"big")]=1 if frame[10:12]==b"\xff\x00" else 0
        elif fc==16:
            start=int.from_bytes(frame[8:10],"big"); qty=int.from_bytes(frame[10:12],"big"); d=frame[13:13+2*qty]
            for i in range(qty): out[start+i]=int.from_bytes(d[2*i:2*i+2],"big")
        elif fc==15:
            start=int.from_bytes(frame[8:10],"big"); qty=int.from_bytes(frame[10:12],"big"); d=frame[13:]
            for i in range(qty): out[start+i]=(d[i//8]>>(i%8))&1 if i//8<len(d) else 0
        elif fc==23:
            wstart=int.from_bytes(frame[12:14],"big"); wqty=int.from_bytes(frame[14:16],"big"); d=frame[17:17+2*wqty]
            for i in range(wqty): out[wstart+i]=int.from_bytes(d[2*i:2*i+2],"big")
    except Exception: return {}
    return out
def check(frame, src_ip):
    if len(frame)<8: return True,""
    fc=frame[7]
    if fc not in WRITE_FCS: return True,""
    if src_ip not in AUTHORIZED_WRITERS: return False,f"unauthorized write (FC{fc}) from {src_ip}"
    regs=regs_written(frame)
    if regs is None: return True,""
    for reg in regs:
        if reg==REG_SAFETY: return False,f"SIS TAMPER BLOCKED (anti-TRITON): FC{fc} range hits safety reg from {src_ip}"
        if reg not in ALLOWED_WRITE_REGS: return False,f"protected-register write ({reg}) via FC{fc} from {src_ip}"
    vals=vals_written(frame)   # Phase 2.2 fix: value/semantic checks now cover FC6/16/23
    if REG_HIGH_SETPOINT in regs:
        if not os.path.exists(KEY_FILE): return False,f"PLC LOCKED (RUN mode) from {src_ip}"
        val=vals.get(REG_HIGH_SETPOINT)
        if val is not None:
            if not (SETPOINT_MIN<=val<=SETPOINT_MAX): return False,f"OUT-OF-BOUNDS BLOCKED: setpoint={val} via FC{fc}"
            last=_last_setpoint["v"]
            if last is not None and abs(val-last)>MAX_SETPOINT_DELTA: return False,f"RATE-LIMIT BLOCKED: setpoint {last}->{val} via FC{fc}"
            _last_setpoint["v"]=val
    if REG_PUMP in regs and vals.get(REG_PUMP) not in (None,0):
        lvl=read_level()
        if lvl is not None and lvl>=HIGH_LEVEL: return False,f"SEMANTIC BLOCKED: pump-on refused via FC{fc}, level={lvl}>={HIGH_LEVEL}"
    return True,""
def exception_reply(frame): return frame[0:2]+b"\x00\x00\x00\x03"+bytes([frame[6],frame[7]|0x80,0x01])
def handle(client,addr):
    src=addr[0]
    try: plc=socket.create_connection((FW_PLC_HOST,FW_PLC_PORT))
    except Exception: client.close(); return
    def p2c():
        try:
            while True:
                f=read_frame(plc)
                if f is None: break
                client.sendall(f)
        except Exception: pass
        finally:
            try: client.close()
            except Exception: pass
    threading.Thread(target=p2c,daemon=True).start()
    try:
        while True:
            f=read_frame(client)
            if f is None: break
            ok,why=check(f,src)
            if ok: plc.sendall(f)
            else: log(f"BLOCKED  {why}"); client.sendall(exception_reply(f))
    except Exception: pass
    finally:
        for s in (plc,client):
            try: s.close()
            except Exception: pass
def main():
    s=socket.socket(socket.AF_INET,socket.SOCK_STREAM); s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
    s.bind((FW_LISTEN_ADDR,LISTEN_PORT)); s.listen(50)
    log(f"Modbus safety firewall up :{LISTEN_PORT} -> {PLC_IP}:{MODBUS_PORT}")
    log(f"hardened: full-range check, FC{{5,6,15,16,23}}, rate-limit {MAX_SETPOINT_DELTA}")
    while True:
        c,a=s.accept(); threading.Thread(target=handle,args=(c,a),daemon=True).start()
if __name__=="__main__": main()
