import socket, threading, sys, time, os
sys.path.insert(0, "/app")
from shared.config import (PLC_IP, MODBUS_PORT, HMI_IP,
                           REG_PUMP, REG_VALVE, REG_HIGH_SETPOINT, REG_SAFETY)
LISTEN_PORT = 502
WRITE_FCS = {5, 6, 15, 16, 23}        # FC23 now covered
ALLOWED_WRITE_REGS = {REG_PUMP, REG_VALVE, REG_HIGH_SETPOINT}
AUTHORIZED_WRITERS = {HMI_IP}
SETPOINT_MIN, SETPOINT_MAX = 50, 90
KEY_FILE = "/app/KEY"
LEVEL_REG = 0; HIGH_LEVEL = 85; MAX_SETPOINT_DELTA = 15
_last_setpoint = {"v": None}
def log(m): print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True)
def read_level():
    try:
        s=socket.create_connection((PLC_IP,MODBUS_PORT),timeout=1)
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
    if REG_HIGH_SETPOINT in regs:
        if not os.path.exists(KEY_FILE): return False,f"PLC LOCKED (RUN mode) from {src_ip}"
        if fc==6 and len(frame)>=12:
            val=int.from_bytes(frame[10:12],"big")
            if not (SETPOINT_MIN<=val<=SETPOINT_MAX): return False,f"OUT-OF-BOUNDS BLOCKED: setpoint={val}"
            last=_last_setpoint["v"]
            if last is not None and abs(val-last)>MAX_SETPOINT_DELTA: return False,f"RATE-LIMIT BLOCKED: setpoint {last}->{val}"
            _last_setpoint["v"]=val
    if REG_PUMP in regs and fc==6 and len(frame)>=12 and int.from_bytes(frame[10:12],"big")!=0:
        lvl=read_level()
        if lvl is not None and lvl>=HIGH_LEVEL: return False,f"SEMANTIC BLOCKED: pump-on refused, level={lvl}>={HIGH_LEVEL}"
    return True,""
def exception_reply(frame): return frame[0:2]+b"\x00\x00\x00\x03"+bytes([frame[6],frame[7]|0x80,0x01])
def handle(client,addr):
    src=addr[0]
    try: plc=socket.create_connection((PLC_IP,MODBUS_PORT))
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
    s.bind(("0.0.0.0",LISTEN_PORT)); s.listen(50)
    log(f"Modbus safety firewall up :{LISTEN_PORT} -> {PLC_IP}:{MODBUS_PORT}")
    log(f"hardened: full-range check, FC{{5,6,15,16,23}}, rate-limit {MAX_SETPOINT_DELTA}")
    while True:
        c,a=s.accept(); threading.Thread(target=handle,args=(c,a),daemon=True).start()
if __name__=="__main__": main()
