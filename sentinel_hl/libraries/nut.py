import logging
import asyncio
import re

__all__ = ['Nut', 'NutError']

class NutError(Exception):
    pass

class Nut:
    def __init__(self, host: str, port: int, *, logger: logging.Logger | None = None):
        self._host: str = host
        self._port: int = port
        
        self._logger: logging.Logger = logger or logging.getLogger(__name__)
        
        self._connect_timeout: int = 2
        self._write_timeout: int = 2
        self._read_timeout: int = 2
        
        self._writer: asyncio.StreamWriter | None = None
        self._reader: asyncio.StreamReader | None = None
    
    @property
    def connected(self) -> bool:
        return self._writer is not None and not self._writer.is_closing()
    
    async def get_ups_vars(self, ups_id: str) -> dict:
        if not ups_id:
            raise ValueError('UPS ID must be provided')
        
        data = await self.communicate(f'LIST VAR {ups_id}')
        
        pattern = fr'VAR {re.escape(ups_id)} (\S+) "(.*?)"'
        
        ups_vars = {match.group(1): match.group(2) for match in re.finditer(pattern, data)}
        
        if not ups_vars:
            raise NutError(f'No data received for UPS "{ups_id}"')
        
        # only the charge is used, an invalid one counts as 0
        try:
            ups_vars['battery.charge'] = float(ups_vars.get('battery.charge', 0))
        except ValueError:
            ups_vars['battery.charge'] = 0.0
        
        ups_vars['ups.status'] = ups_vars.get('ups.status', '').split(' ')
        
        return ups_vars
    
    async def communicate(self, command: str) -> str:
        if not command:
            raise ValueError('Command cannot be empty')
        
        # a failure leaves the stream out of sync, so the connection is reset
        try:
            if not self.connected:
                await self._connect()
            
            self._logger.debug(f'UPS {self._host}:{self._port} sending command: {command}')
            
            self._writer.write(f'{command}\n'.encode('utf-8')) # type: ignore
            await asyncio.wait_for(self._writer.drain(), timeout=self._write_timeout) # type: ignore
            
            beginning = await self._readline()
            
            if beginning.startswith('ERR '):
                raise NutError(beginning.replace('ERR ', '', 1).strip())
            
            if beginning != f'BEGIN {command}':
                raise NutError(f'Unknown response from UPS: {beginning}')
            
            lines = []
            
            while (line := await self._readline()) != f'END {command}':
                lines.append(line)
            
            return '\n'.join(lines)
        except NutError:
            await self.disconnect()
            raise
        except Exception as e:
            await self.disconnect()
            raise NutError(f'{type(e).__name__}: {e}' if str(e) else type(e).__name__) from e
    
    async def disconnect(self) -> None:
        writer = self._writer
        
        self._reader = None
        self._writer = None
        
        if writer is None:
            return
        
        try:
            writer.close()
            await asyncio.wait_for(writer.wait_closed(), timeout=2.0)
        except Exception as e:
            self._logger.debug(f'Error during disconnect cleanup: {e}')
        
        self._logger.debug(f'Closed UPS connection at {self._host}:{self._port}')
    
    async def _connect(self) -> None:
        self._reader, self._writer = await asyncio.wait_for(asyncio.open_connection(self._host, self._port), timeout=self._connect_timeout)
        
        self._logger.debug(f'UPS connection at {self._host}:{self._port} established')
    
    async def _readline(self) -> str:
        line = await asyncio.wait_for(self._reader.readuntil(b'\n'), timeout=self._read_timeout) # type: ignore
        
        return line.decode('utf-8').strip()
