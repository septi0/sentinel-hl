import time
import asyncio
import logging
from typing import Coroutine
from sentinel_hl.libraries.datastore import Datastore
from sentinel_hl.libraries.host_discovery import HostDiscovery
from sentinel_hl.libraries.cmd_exec import CmdExec, CmdExecHost, CmdExecError
from sentinel_hl.models.host import HostModel
from sentinel_hl.models.hosts_policy import HostsPolicyModel
from sentinel_hl.services.wol import WolService

__all__ = ['HostService', 'HostUpdatePrereqError']

class HostUpdatePrereqError(Exception):
    pass

class HostService:
    def __init__(self, host: HostModel, policy: HostsPolicyModel, *, datastore: Datastore, wol: WolService, logger: logging.Logger):
        # discovery writes the found addresses into the model, so it gets its own copy of the config
        self._host: HostModel = host.model_copy()
        self._policy: HostsPolicyModel = policy
        
        self._datastore: Datastore = datastore
        self._wol: WolService = wol
        self._logger: logging.Logger = logger
        
        self._cache: dict = self._datastore.get(self._host.name, {})
        self._cache_ip: bool = bool(not self._host.ip)
        self._cache_mac: bool = bool(not self._host.mac)
        
        self._wake_locked: set[str] = set()
        self._wake_in_progress: bool = False
        self._shutdown_in_progress: bool = False
        self._dependency_services: list['HostService'] = []
        self._tasks: set[asyncio.Task] = set()
    
    @property
    def name(self) -> str:
        return self._host.name
    
    @property
    def ip(self) -> str:
        return self._host.ip
    
    @property
    def mac(self) -> str:
        return self._host.mac
    
    @property
    def dependencies(self) -> list[str]:
        return self._host.dependencies
    
    @property
    def status(self) -> str | None:
        return self._cache.get('status')
    
    @property
    def acknowledged(self) -> bool:
        return self._cache.get('ack', False)
    
    @property
    def shutdown_in_progress(self) -> bool:
        return self._shutdown_in_progress
    
    async def check(self) -> None:
        self._logger.debug(f'Checking host "{self.name}"...')
        
        if self.acknowledged:
            self._logger.debug(f'Host "{self._host.name}" is acknowledged as down. Skipping check')
            return
        
        # the MAC is only needed to wake
        if not self._host.ip:
            self._logger.warning(f'IP not discovered for "{self._host.name}". Skipping check')
            return
        
        if self._wake_in_progress or self._shutdown_in_progress:
            self._logger.debug(f'Host "{self._host.name}" is currently in wake or shutdown operation. Skipping check')
            return
        
        await self.update_status()
        
        if self.status == 'up':
            self._logger.debug(f'Host "{self._host.name}" is up')
        else:
            self._logger.info(f'Host "{self._host.name}" is down')
            
            await self.try_wake()
    
    async def discover(self) -> None:
        # acknowledged hosts are down, so they aren't looked up
        lookup = not self.acknowledged
        
        if self._cache_ip and self._host.hostname:
            if lookup and self._cache.get('ip_expiry', 0) <= time.time():
                self._logger.debug(f'Attempting to fetch IP address for "{self._host.name}" by hostname "{self._host.hostname}"...')
                
                try:
                    ip = await HostDiscovery.get_ip_by_hostname(self._host.hostname)
                    
                    self._logger.debug(f'Found IP address {ip} for "{self._host.name}"')
                    
                    self._cache['ip'] = ip
                    self._cache['ip_expiry'] = time.time() + self._policy.ip_cache_ttl
                except Exception as e:
                    self._logger.error(f'Failed to resolve IP for "{self._host.name}" by hostname "{self._host.hostname}": {e or type(e).__name__}')
            
            else:
                self._logger.debug(f'Using IP address {self._cache.get("ip")} from cache for "{self._host.name}"')
            
            self._host.ip = self._cache.get('ip', '')
        
        if self._cache_mac and self._host.ip:
            if lookup and self._cache.get('mac_expiry', 0) <= time.time():
                self._logger.debug(f'Attempting to fetch MAC address for "{self._host.name}" by IP address "{self._host.ip}"...')
                
                try:
                    mac = await HostDiscovery.get_mac_by_ip(self._host.ip)
                    
                    self._logger.debug(f'Found MAC address {mac} for "{self._host.name}"')
                    
                    self._cache['mac'] = mac
                    self._cache['mac_expiry'] = time.time() + self._policy.mac_cache_ttl
                except Exception as e:
                    if self._cache.get('mac'):
                        # keep the cached MAC and retry after a full period
                        self._cache['mac_expiry'] = time.time() + self._policy.mac_cache_ttl
                        self._logger.debug(f'Failed to refresh MAC for "{self._host.name}", keeping the cached one: {e}')
                    else:
                        self._logger.error(f'Failed to resolve MAC for "{self._host.name}" by IP address "{self._host.ip}": {e}')
            
            else:
                self._logger.debug(f'Using MAC address {self._cache.get("mac")} from cache for "{self._host.name}"')
            
            self._host.mac = self._cache.get('mac', '')
        
        self._persist_cache()
        
        self._logger.debug(f'Host details for "{self._host.name}": IP={self._host.ip}, MAC={self._host.mac}')
    
    async def is_up(self) -> bool:
        # one lost ping doesn't mean down
        for _ in range(3):
            try:
                await CmdExec.ping(self._host.ip, count=1, timeout=2)
                return True
            except CmdExecError:
                pass
        
        return False
    
    async def wake(self) -> None:
        if self._wake_in_progress:
            raise HostUpdatePrereqError(f'Wake operation for host is already in progress')
        
        if self.acknowledged:
            raise HostUpdatePrereqError(f'Host is acknowledged as down')
        
        if self.status is None or self.status == 'up':
            raise HostUpdatePrereqError(f'Invalid host status ({self.status}). Skipping wake')
        
        # check if locked
        if self._wake_locked:
            raise HostUpdatePrereqError(f'Host is locked: {sorted(self._wake_locked)}')
        
        # check if in backoff period
        if self._cache.get('wake_backoff', 0) > time.time():
            raise HostUpdatePrereqError(f'Host is in backoff')
        
        # check if all dependency hosts are up
        for dep in self._dependency_services:
            if dep.status != 'up':
                raise HostUpdatePrereqError(f'Dependency host "{dep.name}" is not up yet')
        
        if not self._host.mac:
            raise ValueError('MAC address unknown, set it in the config or let the host be discovered while it is up')
        
        self._logger.info(f'Waking up host "{self._host.name}" via Wake-on-LAN')
        
        # try to wake the host up using Wake-on-LAN
        self._wol.wake_host(self._host)
        self._logger.debug(f'Wake-on-LAN packet sent to {self._host.mac}')
        
        self._wake_in_progress = True
        self._start_task(self._poll_wake_ack())
    
    async def try_wake(self) -> None:
        try:
            await self.wake()
        except HostUpdatePrereqError as e:
            self._logger.debug(f'Cannot wake host "{self._host.name}": {e}')
        except Exception as e:
            self._logger.error(f'Could not wake host "{self._host.name}": {e}')
    
    async def shutdown(self) -> None:
        if self._shutdown_in_progress:
            raise HostUpdatePrereqError(f'Shutdown operation is already in progress')
        
        self._logger.info(f'Shutting down host "{self._host.name}"...')
        
        await CmdExec.exec(['shutdown', 'now'], host=CmdExecHost(host=self._host.ip, user=self._host.ssh_user, port=self._host.ssh_port), timeout=30)
        
        self._shutdown_in_progress = True
        self._start_task(self._poll_shutdown_ack())
    
    def set_dependencies(self, deps: list['HostService']) -> None:
        self._dependency_services = deps
    
    def lock_wake(self, token: str) -> None:
        self._wake_locked.add(token)
    
    def unlock_wake(self, token: str) -> None:
        self._wake_locked.discard(token)
    
    def clear_wake_backoff(self) -> None:
        if self._cache.pop('wake_backoff', None) is not None:
            self._persist_cache()
    
    def clear_discovery_cache(self) -> None:
        for key in ('ip', 'ip_expiry', 'mac', 'mac_expiry'):
            self._cache.pop(key, None)
        
        self._persist_cache()
    
    def ack(self) -> None:
        self._cache['ack'] = True
        self._persist_cache()
    
    def clear_ack(self) -> None:
        if self.acknowledged:
            del self._cache['ack']
            self._persist_cache()
        else:
            self._logger.warning(f'No acknowledgment found for host "{self._host.name}" to clear')
    
    def _start_task(self, coro: Coroutine) -> None:
        # asyncio keeps only weak references to tasks
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
    
    def _persist_cache(self) -> None:
        self._datastore.set(self._host.name, self._cache)
    
    async def update_status(self) -> bool:
        up = await self.is_up()
        
        self._cache['status'] = 'up' if up else 'down'
        self._persist_cache()
        
        return up
    
    async def _poll_wake_ack(self) -> None:
        updated = False
        
        self._logger.debug(f'Polling host "{self._host.name}" status to ack wake action...')
        
        try:
            for _ in range(self._policy.ack_status_retry):
                await asyncio.sleep(self._policy.ack_status_interval)
                await self.update_status()
                
                if self.status == 'up':
                    updated = True
                    self._logger.info(f'Host "{self._host.name}" confirmed up after wake')
                    break
        finally:
            self._wake_in_progress = False
        
        if not updated:
            self._cache['wake_backoff'] = time.time() + self._policy.wake_backoff
            self._persist_cache()
            
            self._logger.error(f'Host "{self._host.name}" did not confirm status after wake action. Considering it still down and backing off for {self._policy.wake_backoff}s')
    
    async def _poll_shutdown_ack(self) -> None:
        updated = False
        
        self._logger.debug(f'Polling host "{self._host.name}" status to ack shutdown action...')
        
        try:
            for _ in range(self._policy.ack_status_retry):
                await asyncio.sleep(self._policy.ack_status_interval)
                await self.update_status()
                
                if self.status == 'down':
                    updated = True
                    self._logger.info(f'Host "{self._host.name}" confirmed down after shutdown')
                    break
        finally:
            self._shutdown_in_progress = False
        
        if not updated:
            self._logger.error(f'Host "{self._host.name}" did not confirm status after shutdown action. Considering it still up')
