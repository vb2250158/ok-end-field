"""Private attempt transport for the official finite-sanity task.

Manager owns every permission. This file publishes native evidence and checks
short-lived permissions; it does not persist the authoritative budget.
"""
import ctypes
from ctypes import wintypes
from datetime import datetime,timezone
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from uuid import uuid4
import json,os,time
from PIL import Image
from src.core.battle_outcome import BattleOutcomeError


def digest(value):
    return sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def require(value,code):
    if not value:raise BattleOutcomeError('endfield_natural_'+code)


class NaturalContinuationTransport:
    def __init__(self,task):
        from EndfieldNaturalContract import validate
        name=os.environ.get('YEYU_GAMER_ENDFIELD_NATURAL_REQUEST')
        require(bool(name),'private_request_required')
        path=Path(name)
        require(path.is_file() and not path.is_symlink() and path.stat().st_size<=65536,'request_file')
        for component in (path,*path.parents):
            require(not component.is_symlink() and not getattr(component.lstat(),'st_file_attributes',0)&0x400,
                    'request_reparse_point')
        self.request=json.loads(path.read_text(encoding='utf-8'));self.scope=validate(self.request)
        require(self.scope is not None,'scope_required')
        self.staging=path.parent;self.task=task;self.client=None
        self.images=0;self.bytes=0;self.input_count=0;self.nodes=set()
        self.claim_permit=None;self.claim_controls=set()

    def emit(self,state,detail):
        from EndfieldYeYuBridge import _emit
        operation='claim-daily-reward' if self.scope['phase'] in {'observe_daily','claim_daily'} else 'spend-sanity'
        _emit(os.environ['YEYU_GAMER_STAGE_FILE'],operation,state,
              json.dumps(detail,ensure_ascii=False) if isinstance(detail,dict) else detail)

    def identity(self):
        method=self.task.executor.method
        require(type(method).__module__=='ok.device.capture_methods.windows_graphics'
                and type(method).__name__=='WindowsGraphicsCaptureMethod','capture_backend')
        hwnd=method.capture_hwnd
        k=ctypes.WinDLL('kernel32',use_last_error=True);u=ctypes.WinDLL('user32',use_last_error=True)
        u.GetWindowThreadProcessId.argtypes=[wintypes.HWND,ctypes.POINTER(wintypes.DWORD)]
        k.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD];k.OpenProcess.restype=wintypes.HANDLE
        k.GetProcessTimes.argtypes=[wintypes.HANDLE,*([ctypes.POINTER(wintypes.FILETIME)]*4)]
        k.QueryFullProcessImageNameW.argtypes=[wintypes.HANDLE,wintypes.DWORD,wintypes.LPWSTR,ctypes.POINTER(wintypes.DWORD)]
        k.CloseHandle.argtypes=[wintypes.HANDLE]
        pid=wintypes.DWORD();u.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
        require(pid.value>0,'capture_owner')
        handle=k.OpenProcess(0x1000,False,pid.value);require(bool(handle),'client_unreadable')
        try:
            a,b,c,d=(wintypes.FILETIME() for _ in range(4))
            require(k.GetProcessTimes(handle,*map(ctypes.byref,(a,b,c,d))),'client_birth')
            size=wintypes.DWORD(32768);buffer=ctypes.create_unicode_buffer(size.value)
            require(k.QueryFullProcessImageNameW(handle,0,buffer,ctypes.byref(size)),'client_path')
            exe=Path(buffer.value)
            require(exe.name.casefold()=='endfield.exe' and exe.is_relative_to(Path('D:/Game')),'client_path_scope')
            return {'pid':pid.value,'createdAt':a.dwHighDateTime<<32|a.dwLowDateTime,
                    'executable':str(exe),'windowHandle':hwnd}
        finally:k.CloseHandle(handle)

    def guard(self,foreground=True):
        now=datetime.now(timezone.utc)
        require(not (self.staging/'endfield-natural.cancel').exists()
                and now<datetime.fromisoformat(self.request['expiresAt']),'stopped_or_expired')
        current=self.identity()
        require(self.client is None or current==self.client,'client_changed')
        if foreground:
            u=ctypes.WinDLL('user32',use_last_error=True);u.GetForegroundWindow.restype=wintypes.HWND
            require(u.GetForegroundWindow()==current['windowHandle'],'foreground_changed')
        return current

    def attach(self):
        self.client=self.guard(False)
        window=self.task.executor.method.hwnd_window
        require(window.hwnd==self.client['windowHandle'] and window.top_hwnd in (0,None,window.hwnd)
                and window.bring_to_front(),'foreground_acquisition')
        self.guard()

    def native_frame(self):
        self.guard();require(self.task.executor.can_capture(),'capture_not_ready')
        pair=self.task.executor.method.get_frame_with_provenance().copy();self.guard()
        require(pair.frame is not None and pair.provenance is not None,'capture_time_unknown')
        meta=pair.provenance.to_metadata();captured=datetime.fromisoformat(meta['capturedAt']);now=datetime.now(timezone.utc)
        require(datetime.fromisoformat(self.request['issuedAt'])<=captured<=now
                and (now-captured).total_seconds()<=5,'capture_stale')
        return pair.frame,meta

    def snapshot(self,node):
        allowed={'account-before','index-before','stage-before','claim-before','reward-after',
                 'account-after','index-after','daily-before','daily-after'}
        require(node in allowed and node not in self.nodes,'frame_node')
        self.nodes.add(node)
        frame,provenance=self.native_frame();h,w=frame.shape[:2]
        require(640<=w<=3840 and 360<=h<=2160,'capture_geometry')
        encoded=BytesIO();Image.fromarray(frame[:,:,:3][:,:,::-1]).save(encoded,format='PNG');raw=encoded.getvalue()
        require(self.images<16 and len(raw)<=20*1024*1024 and self.bytes+len(raw)<=128*1024*1024,'capture_budget')
        name='endfield-natural-'+uuid4().hex+'.png';metadata=name+'.json'
        meta={'schemaVersion':1,'contract':'endfield.natural-native@1','node':node,
              'runId':self.request['runId'],'runAttemptId':self.request['runAttemptId'],
              'todoInstanceId':self.scope['todoInstanceId'],'sourceRunId':self.scope['sourceRunId'],
              'sourceAttemptId':self.scope['sourceAttemptId'],'scopeSha256':digest(self.scope),
              'inputImageSha256':sha256(raw).hexdigest(),'imageSize':[w,h],'client':self.client,
              'observedAt':datetime.now(timezone.utc).isoformat(),'frameCaptureTimeKnown':True,
              'frameCapturedAt':provenance['capturedAt'],'captureProvenance':provenance,'inputCount':self.input_count}
        (self.staging/name).write_bytes(raw);(self.staging/metadata).write_text(json.dumps(meta),encoding='utf-8')
        self.images+=1;self.bytes+=len(raw)
        for file,kind in ((name,'game-ui-recognition-raw'),(metadata,'official-recognition-metadata')):
            self.emit('step_artifact',f'file={file};kind={kind};capturedAt={meta["frameCapturedAt"]}')
        self.emit('natural_frame',{'node':node,'imageFile':name,'metadataFile':metadata,
                                   'sha256':meta['inputImageSha256']})
        return frame,meta

    def permission(self,action,frame):
        require(action in {'battle','claim','reward-seen','settled','daily','daily-settled'},'permission_action')
        path=self.staging/('endfield-natural-'+action+'.json');deadline=time.monotonic()+60
        while not path.exists():
            self.guard();require(time.monotonic()<deadline,'permission_timeout');self.task.sleep(.1)
        require(path.is_file() and not path.is_symlink() and path.stat().st_size<=65536,'permission_file')
        self.guard()
        permit=json.loads(path.read_text(encoding='utf-8'))
        expires=datetime.fromisoformat(permit['expiresAt'])
        require(expires.utcoffset() is not None and expires<=datetime.fromisoformat(self.request['expiresAt'])
                and 0<(expires-datetime.now(timezone.utc)).total_seconds()<=60,'permission_lifetime')
        require(permit.get('contract')=='endfield.natural-permit@1' and permit.get('action')==action
                and permit.get('runId')==self.request['runId'] and permit.get('runAttemptId')==self.request['runAttemptId']
                and permit.get('scopeSha256')==digest(self.scope)
                and permit.get('inputImageSha256')==frame['inputImageSha256']
                and permit.get('clientSha256')==digest(self.client)
                and permit.get('fencingTokenSha256')==sha256(self.request['fencingToken'].encode()).hexdigest()
                and datetime.now(timezone.utc)<datetime.fromisoformat(permit['expiresAt']),'permission_owner')
        self.guard()
        if action in {'battle','claim','daily'}:
            with (self.staging/('endfield-natural-'+action+'.consuming')).open('xb') as stream:
                stream.write(permit['permitId'].encode());stream.flush();os.fsync(stream.fileno())
        return permit
