import sys,time
from pymodbus.client import ModbusTcpClient as M
host=sys.argv[1]; win=float(sys.argv[2]); out=sys.argv[3]
c=M(host,port=502,timeout=1,retries=0); c.connect(); t0=time.time()
f=open(out,"w"); f.write("t_rel,primary,redundant,pump,safety\n")
while time.time()-t0<win:
    try:
        r=c.read_holding_registers(0,count=7).registers
        f.write(f"{time.time()-t0:.2f},{r[0]},{r[6]},{r[1]},{r[4]}\n"); f.flush()
    except Exception as e:
        f.write(f"{time.time()-t0:.2f},ERR,{type(e).__name__},,\n"); f.flush()
    time.sleep(0.25)
f.close()
