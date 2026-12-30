"""Dedicated macOS sign-in window and short-lived pipe session import.

Normal sign-in has no automation/debugging flags. The subsequent import owns
only its private profile and talks to Chromium over private anonymous pipes
(no open loopback TCP port, no third-party dependencies); the user's regular
browser is never terminated.
"""
import contextlib,json,os,re,select,shutil,signal,subprocess,time
from pathlib import Path

_processes={}

BROWSER_APPS=(
    'Google Chrome.app/Contents/MacOS/Google Chrome',
    'Chromium.app/Contents/MacOS/Chromium',
    'Brave Browser.app/Contents/MacOS/Brave Browser',
    'Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
)

BROWSER_BINS=('google-chrome','chromium','brave-browser','microsoft-edge')
MAX_CDP_MESSAGE=16*1024*1024


def browser():
    override=os.environ.get('ALISA_BROWSER')
    if override and Path(override).is_file():
        return Path(override)
    roots=(Path('/Applications'),Path.home()/'Applications')
    for root in roots:
        for relative in BROWSER_APPS:
            candidate=root/relative
            if candidate.is_file() and os.access(candidate,os.X_OK):
                return candidate
    for name in BROWSER_BINS:
        found=shutil.which(name)
        if found:
            return Path(found)
    return None


def browser_user_agent(executable):
    try:
        output=subprocess.run([str(executable),'--version'],capture_output=True,text=True,timeout=5).stdout.strip()
    except (OSError,subprocess.SubprocessError):
        return None
    match=re.search(r'(\d+)\.\d+\.\d+\.\d+',output)
    if not match:
        return None
    major=match.group(1)
    suffix=f' Edg/{major}.0.0.0' if 'edge' in Path(executable).name.lower() else ''
    return f'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{major}.0.0.0 Safari/537.36'+suffix


def missing(require_browser=True):
    problems=[tool for tool in ('ssh','ssh-keygen','ssh-keyscan') if not shutil.which(tool)]
    if require_browser and browser() is None:
        problems.append('Google Chrome или Chromium')
    return problems


def _command_for_pid(pid):
    try:
        result=subprocess.run(['ps','-p',str(int(pid)),'-o','command='],capture_output=True,text=True,timeout=3)
    except (OSError,ValueError,subprocess.SubprocessError):
        return None
    return result.stdout.strip() if result.returncode==0 and result.stdout.strip() else None


def _matches_profile_command(command,profile):
    if not command:
        return False
    head=command.split(' --',1)[0].lower()
    if not any(token in head for token in ('chrome','chromium','brave','edge','msedge')):
        return False
    if re.search(r'(?:^|\s)--type=',command):
        return False
    marker='--user-data-dir='+str(Path(profile).resolve())
    return bool(re.search(r'(?:^|\s)'+re.escape(marker)+r'(?=\s|$)',command))


def profile_pid(profile):
    resolved=Path(profile).resolve();key=str(resolved)
    process=_processes.get(key)
    if process is not None:
        if process.poll() is None:
            return process.pid
        _processes.pop(key,None)
    lock=resolved/'SingletonLock'
    try:
        pid=int(os.readlink(lock).rsplit('-',1)[1])
    except (OSError,ValueError,IndexError):
        return None
    command=_command_for_pid(pid)
    return pid if _matches_profile_command(command,resolved) else None


def close_profile(profile):
    resolved=Path(profile).resolve();key=str(resolved)
    process=_processes.get(key)
    pid=profile_pid(resolved)
    if pid is None:
        _processes.pop(key,None)
        return
    try:
        os.kill(pid,signal.SIGTERM)
    except ProcessLookupError:
        _processes.pop(key,None)
        return
    for _ in range(80):
        if process is not None and process.poll() is None:
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.wait(timeout=.1)
        else:
            time.sleep(.1)
        if profile_pid(resolved) is None:
            _processes.pop(key,None)
            return
    raise RuntimeError('Окно входа ещё закрывается. Дождитесь его закрытия и повторите вход; профиль сохранён.')


def open_window(profile,proxy=None):
    profile=Path(profile).resolve();key=str(profile)
    existing=profile_pid(profile)
    if existing is not None:
        command=_command_for_pid(existing) or ''
        current_proxy=re.search(r'(?:^|\s)--proxy-server=([^\s]+)',command)
        if '--remote-debugging-' not in command and (current_proxy.group(1) if current_proxy else None)==proxy:
            return existing
        close_profile(profile)
    executable=browser()
    if not executable:
        raise RuntimeError('Для входа нужен Google Chrome, Chromium, Brave или Microsoft Edge.')
    profile.mkdir(parents=True,exist_ok=True,mode=0o700);profile.chmod(0o700)
    args=[str(executable),'--user-data-dir='+str(profile),'--no-first-run',
          '--no-default-browser-check','--disable-extensions','--disable-sync','--new-window']
    identity=browser_user_agent(executable)
    if identity:
        args.append('--user-agent='+identity)
    if proxy:
        args.append('--proxy-server='+proxy)
    process=subprocess.Popen(args+['https://chatgpt.com/auth/login'],stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
    _processes[key]=process;time.sleep(.3)
    if process.poll() is not None and profile_pid(profile) is None:
        _processes.pop(key,None)
        raise RuntimeError('Окно входа не открылось. Проверьте, не занят ли отдельный профиль браузера.')
    return process.pid


_PIPE_EXEC=(
    'import os,sys;'
    'r,w=int(sys.argv[1]),int(sys.argv[2]);'
    'w=os.dup(w) if w==3 else w;'
    'os.dup2(r,3);os.dup2(w,4);'
    'os.set_inheritable(3,True);os.set_inheritable(4,True);'
    '[os.close(fd) for fd in {r,w} if fd not in {3,4}];'
    'os.execv(sys.argv[3],sys.argv[3:])'
)


def _pipe_command(read_fd,write_fd,args):
    """Launch Chromium with anonymous pipes mapped to fds 3 (in) and 4 (out).

    CPython runs preexec_fn before close_fds, so remapping fds there loses any
    target fd outside pass_fds. A tiny execv trampoline avoids preexec_fn,
    keeps the same child PID after exec, and works with posix_spawn.
    """
    import sys
    return [sys.executable,'-c',_PIPE_EXEC,str(read_fd),str(write_fd),*args]


class PipeCDP:
    def __init__(self,write_fd,read_fd):
        self.write_fd=write_fd;self.read_fd=read_fd
        self.buffer=bytearray();self.counter=0

    def _send(self,payload):
        view=memoryview(payload)
        while view:
            written=os.write(self.write_fd,view)
            if written<=0:
                raise RuntimeError('Браузер закрыл канал проверки входа.')
            view=view[written:]

    def _recv_message(self,deadline):
        while True:
            zero=self.buffer.find(0)
            if zero!=-1:
                raw=bytes(self.buffer[:zero]);del self.buffer[:zero+1]
                return json.loads(raw.decode('utf-8'))
            remaining=deadline-time.monotonic()
            if remaining<=0:
                raise RuntimeError('Браузер не ответил на проверку входа.')
            ready,_,_=select.select([self.read_fd],[],[],remaining)
            if not ready:
                raise RuntimeError('Браузер не ответил на проверку входа.')
            chunk=os.read(self.read_fd,65536)
            if not chunk:
                raise RuntimeError('Отдельный браузер проверки входа завершился.')
            self.buffer.extend(chunk)
            if len(self.buffer)>MAX_CDP_MESSAGE:
                raise RuntimeError('Ответ браузера при проверке входа превышает допустимый размер.')

    def call(self,method,params=None,session=None,timeout=20):
        self.counter+=1;request={'id':self.counter,'method':method,'params':params or {}}
        if session:
            request['sessionId']=session
        self._send(json.dumps(request).encode('utf-8')+b'\0')
        deadline=time.monotonic()+timeout
        while True:
            response=self._recv_message(deadline)
            if response.get('id')==self.counter:
                if 'error' in response:
                    raise RuntimeError('Не удалось проверить отдельную сессию браузера.')
                return response.get('result',{})

    def close(self):
        for attr in ('write_fd','read_fd'):
            fd=getattr(self,attr,None)
            if fd is not None:
                setattr(self,attr,None)
                with contextlib.suppress(OSError):
                    os.close(fd)


def import_session(profile,destination,proxy=None):
    from .login_browser import session_cookies
    from .state import write_private
    profile=Path(profile).resolve();executable=browser()
    if profile_pid(profile):
        raise RuntimeError('Сначала закройте отдельное окно входа.')
    if not executable:
        raise RuntimeError('Google Chrome или Chromium не найден.')
    args=[str(executable),'--user-data-dir='+str(profile),'--headless=new',
          '--remote-debugging-pipe','--no-first-run','--no-default-browser-check',
          '--disable-extensions','--disable-sync']
    identity=browser_user_agent(executable)
    if identity:
        args.append('--user-agent='+identity)
    if proxy:
        args.append('--proxy-server='+proxy)
    cr_in_r,cr_in_w=os.pipe()
    cr_out_r,cr_out_w=os.pipe()
    process=None;connection=None
    try:
        try:
            process=subprocess.Popen(
                _pipe_command(cr_in_r,cr_out_w,args+['https://chatgpt.com/']),
                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                pass_fds=(cr_in_r,cr_out_w),start_new_session=True)
        finally:
            with contextlib.suppress(OSError):os.close(cr_in_r)
            with contextlib.suppress(OSError):os.close(cr_out_w)
        _processes[str(profile)]=process
        connection=PipeCDP(cr_in_w,cr_out_r);cr_in_w=cr_out_r=None
        session=None
        for _ in range(60):
            if process.poll() is not None:
                raise RuntimeError('Отдельный браузер проверки входа завершился.')
            pages=connection.call('Target.getTargets').get('targetInfos',[])
            page=next((p for p in pages if p.get('type')=='page' and p.get('url','').startswith('https://chatgpt.com/')),None)
            if page:
                session=connection.call('Target.attachToTarget',{'targetId':page['targetId'],'flatten':True})['sessionId']
                break
            time.sleep(.2)
        if not session:
            raise RuntimeError('Откройте чат после входа и повторите авторизацию.')
        expression="location.origin==='https://chatgpt.com'?fetch('/api/auth/session',{credentials:'include'}).then(r=>r.json()).catch(()=>null):null"
        data=None
        for _ in range(20):
            response=connection.call('Runtime.evaluate',{'expression':expression,'awaitPromise':True,'returnByValue':True},session)
            data=response.get('result',{}).get('value')
            if isinstance(data,dict) and data.get('accessToken'):
                break
            time.sleep(.5)
        if not isinstance(data,dict) or not data.get('accessToken'):
            raise RuntimeError('Сохранённый вход не подтверждён. Прежняя сессия не заменена.')
        cookies=connection.call('Network.getCookies',{'urls':['https://chatgpt.com/']},session).get('cookies',[])
        allowed=session_cookies(cookies)
        agent=connection.call('Runtime.evaluate',{'expression':'navigator.userAgent','returnByValue':True},session).get('result',{}).get('value')
        if isinstance(agent,str):
            agent=agent.replace('HeadlessChrome/','Chrome/')
        write_private(destination,{'access_token':data['accessToken'],'expires':data.get('expires'),
                                   'account_id':(data.get('account') or {}).get('id'),'cookies':allowed,'user_agent':agent})
    except (KeyboardInterrupt,RuntimeError):
        raise
    except Exception:
        raise RuntimeError('Не удалось проверить вход через отдельный браузер. Прежняя сессия сохранена.') from None
    finally:
        if connection:
            with contextlib.suppress(Exception):connection.call('Browser.close',timeout=3)
            with contextlib.suppress(Exception):connection.close()
        for fd in (cr_in_w,cr_out_r):
            if fd is not None:
                with contextlib.suppress(OSError):os.close(fd)
        if process is not None and process.poll() is None:
            try:process.wait(timeout=6)
            except subprocess.TimeoutExpired:
                process.terminate()
                with contextlib.suppress(subprocess.TimeoutExpired):process.wait(timeout=5)
        _processes.pop(str(profile),None)
