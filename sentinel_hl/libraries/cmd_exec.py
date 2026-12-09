import logging
import asyncio
import shlex
from dataclasses import dataclass

__all__ = ['CmdExec', 'CmdExecHost', 'CmdExecError', 'CmdExecProcessError']

class CmdExecError(Exception):
    pass

class CmdExecProcessError(CmdExecError):
    def __init__(self, message: str, code: int | None = 0):
        super().__init__(message)
        self.code = code

@dataclass(frozen=True)
class CmdExecHost:
    host: str
    port: int | None = None
    user: str | None = None

class CmdExec:
    @classmethod
    async def exec(cls, cmd: list, *, host: CmdExecHost | None = None, timeout: float | None = None) -> str:
        if host:
            cmd = cls._gen_ssh_cmd(cmd, host)
        
        logging.debug(f'Executing command: {[*cmd]}')
        
        process = await asyncio.create_subprocess_exec(*cmd, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        
        try:
            out, err = await asyncio.wait_for(process.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            process.kill()
            await process.wait()
            raise CmdExecError(f'Command timed out after {timeout}s')
        
        if process.returncode != 0:
            raise CmdExecProcessError(err.decode('utf-8').strip(), process.returncode)
        
        return out.decode('utf-8').strip()
    
    @classmethod
    async def ping(cls, host: str, count: int = 3, timeout: int = 5) -> None:
        await cls.exec(['ping', '-c', str(count), '-W', str(timeout), host])
    
    @classmethod
    def _gen_ssh_cmd(cls, cmd: list, host: CmdExecHost) -> list:
        if not cmd or not host:
            raise CmdExecError("Command or host not specified")
        
        ssh_opts = ['-o', 'PasswordAuthentication=No', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10']
        
        if host.port is not None:
            ssh_opts += ['-p', str(host.port)]
        
        remote = host.host
        
        if host.user is not None:
            remote = f"{host.user}@{remote}"
        
        return ['ssh', *ssh_opts, remote, 'exec', shlex.join(cmd)]
