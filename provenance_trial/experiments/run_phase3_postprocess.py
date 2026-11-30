"""Wait for all inference, score, audit, and stop only this study's own server."""
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import ctypes
import os
import subprocess
import time
from experiments.phase3_common import load,save,utc

def stop_owned_server(run):
    launch=load(run/'service/launch.json')
    if launch['port']!=8768:raise ValueError('Not this study service')
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.OpenProcess.argtypes=[ctypes.c_uint32,ctypes.c_int,ctypes.c_uint32]
    kernel.OpenProcess.restype=ctypes.c_void_p
    kernel.QueryFullProcessImageNameW.argtypes=[ctypes.c_void_p,ctypes.c_uint32,ctypes.c_wchar_p,ctypes.POINTER(ctypes.c_uint32)]
    kernel.TerminateProcess.argtypes=[ctypes.c_void_p,ctypes.c_uint]
    kernel.CloseHandle.argtypes=[ctypes.c_void_p]
    handle=kernel.OpenProcess(0x1000|0x0001,False,launch['pid'])
    if not handle:return {'stopped':False,'reason':'process missing or permission unavailable','pid':launch['pid']}
    try:
        buffer=ctypes.create_unicode_buffer(32768);size=ctypes.c_uint32(len(buffer))
        if not kernel.QueryFullProcessImageNameW(handle,0,buffer,ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        if os.path.normcase(buffer.value)!=os.path.normcase(launch['executable']):
            return {'stopped':False,'reason':'PID executable changed; not touched'}
        ok=bool(kernel.TerminateProcess(handle,0))
        return {'stopped':ok,'pid':launch['pid'],'port':8768,'executable_verified':True,'error':None if ok else ctypes.get_last_error()}
    finally:kernel.CloseHandle(handle)

def main():
    run=ROOT/'runs/phase3_20261031'
    while not (run/'inference_complete.json').exists():time.sleep(10)
    assert load(run/'inference_complete.json')['completed']
    status=[]
    try:
        for name,script in [('analysis','experiments/analyze_phase3.py'),('audit','experiments/audit_phase3_streamed.py')]:
            print('POSTPROCESS_START',name,utc(),flush=True)
            with (run/(name+'.log')).open('w',encoding='utf-8') as stream:
                p=subprocess.run([sys.executable,'-B','-X','utf8',script],cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT)
            status.append({'stage':name,'returncode':p.returncode,'at':utc()})
            save(run/'postprocess_status.json',status)
            print('POSTPROCESS_FINISH',name,p.returncode,flush=True)
            if p.returncode:raise SystemExit(p.returncode)
        save(run/'postprocessing_complete.json',{'completed':True,'at':utc(),'stages':status})
    finally:
        try:stop=stop_owned_server(run)
        except Exception as exc:stop={'stopped':False,'reason':repr(exc)}
        save(run/'service/stop.json',stop)
        print('OWNED_SERVICE_CLEANUP',stop,flush=True)

if __name__=='__main__':main()
