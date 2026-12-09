import os
import time
import fcntl
import signal
import logging
import asyncio
import yaml
from typing import Awaitable, Callable
from logging.handlers import TimedRotatingFileHandler
from pydantic import ValidationError
from sentinel_hl.exceptions import SentinelHlRuntimeError, SentinelHlConfigError
from sentinel_hl.libraries.datastore import Datastore
from sentinel_hl.libraries.nut import Nut
from sentinel_hl.models.sentinel_hl import SentinelHlModel
from sentinel_hl.services.wol import WolService
from sentinel_hl.services.host import HostService
from sentinel_hl.services.ups import UpsService

__all__ = ['SentinelHlManager']

class SentinelHlManager:
    def __init__(self, *, log_file: str = '', log_level: str = '', config_file: str = '') -> None:
        self._config_file: str = config_file
        
        self._logger: logging.Logger = self._logger_factory(log_file, log_level)
        self._config: SentinelHlModel = self._load_model()
        
        self._pid_filepath: str = self._get_pid_filepath()
        self._hosts_datastore: Datastore = Datastore(self._get_datastore_filepath('hosts'))
        self._ups_datastore: Datastore = Datastore(self._get_datastore_filepath('ups'))
        
        self._hosts: list[HostService] = []
        self._ups_units: list[UpsService] = []
    
    def run_forever(self) -> bool:
        pid_file = self._acquire_pid_file()
        
        if pid_file is None:
            self._logger.error("Service is already running")
            return False
        
        self._logger.info(f'Sentinel-Hl daemon started with pid {os.getpid()}')
        
        try:
            while True:
                try:
                    action = asyncio.run(self._run_daemon())
                except Exception as e:
                    self._logger.exception(f'Service stopped: {e}')
                    return False
                
                if action == 'stop':
                    self._logger.info("Received termination signal")
                    return True
                
                self._logger.info("Received SIGHUP signal, reloading")
                
                try:
                    self._config = self._load_model()
                except SentinelHlRuntimeError as e:
                    self._logger.error(f'{e}\nKeeping the current configuration')
        finally:
            self._release_pid_file(pid_file)
    
    def reload(self) -> bool:
        if not self._send_reload_signal():
            self._logger.error("Service is not running")
            return False
        
        return True
    
    def clear_cache(self) -> bool:
        for host in self._hosts_factory():
            host.clear_discovery_cache()
        
        self._logger.info("Cached host addresses cleared")
        
        self._send_reload_signal()
        
        return True
    
    def ack_host(self, name: str, clear: bool = False) -> bool:
        host = next((host for host in self._hosts_factory() if host.name == name), None)
        
        if host is None:
            self._logger.error(f'Host "{name}" not found in configuration')
            return False
        
        if clear:
            host.clear_ack()
            self._logger.info(f'Host "{name}" acknowledgment cleared')
        else:
            host.ack()
            self._logger.info(f'Host "{name}" acknowledged down')
        
        self._send_reload_signal()
        
        return True
    
    def healthcheck(self) -> list[str]:
        return asyncio.run(self._healthcheck())
    
    def _load_model(self) -> SentinelHlModel:
        config = self._load_config(file=self._config_file)
        
        try:
            return SentinelHlModel(**config)
        except ValidationError as e:
            errors = '\n'.join(f"  - {'.'.join(str(x) for x in error['loc']) or 'general'}: {error['msg']}" for error in e.errors(include_url=False))
            raise SentinelHlConfigError(f'Configuration file contains {e.error_count()} error(s):\n{errors}') from None
    
    def _load_config(self, *, file: str = '') -> dict:
        config_files = [
            '/config/config.yml',
            '/etc/sentinel-hl/config.yml',
            '/etc/opt/sentinel-hl/config.yml',
            os.path.expanduser('~/.config/sentinel-hl/config.yml'),
        ]
        
        if file:
            config_files = [file]
        
        file_to_load = next((config_file for config_file in config_files if os.path.isfile(config_file)), None)
        
        if not file_to_load:
            raise SentinelHlConfigError("No config file found")
        
        with open(file_to_load, 'r') as f:
            try:
                config = yaml.safe_load(f)
            except yaml.YAMLError as e:
                raise SentinelHlConfigError(f"Failed to parse config file: {e}")
        
        if config is None:
            return {}
        
        if not isinstance(config, dict):
            raise SentinelHlConfigError("Config file must contain a mapping of settings")
        
        return config
    
    def _get_pid_filepath(self) -> str:
        if os.getuid() == 0:
            return '/var/run/sentinel-hl.pid'
        elif os.environ.get('XDG_RUNTIME_DIR'):
            return os.path.join(os.environ['XDG_RUNTIME_DIR'], 'sentinel-hl.pid')
        else:
            return os.path.expanduser('~/.sentinel-hl.pid')
    
    def _get_datastore_filepath(self, name: str) -> str:
        # not in the venv, which is rebuilt on Python upgrades
        if os.getenv('APP_ENV', '') == 'docker':
            filepath = f'/data/{name}.db'
        elif os.getuid() == 0:
            filepath = f'/var/opt/sentinel-hl/{name}.db'
        else:
            filepath = os.path.expanduser(f'~/.sentinel-hl/{name}.db')
        
        os.makedirs(os.path.dirname(filepath), exist_ok=True)
        
        return filepath
    
    def _logger_factory(self, log_file: str, log_level: str) -> logging.Logger:
        levels = {
            "DEBUG": logging.DEBUG,
            "INFO": logging.INFO,
            "WARNING": logging.WARNING,
            "ERROR": logging.ERROR,
            "CRITICAL": logging.CRITICAL,
        }
        
        format = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
        
        if not log_level in levels:
            log_level = "INFO"
        
        logger = logging.getLogger()
        logger.setLevel(levels[log_level])
        
        if log_file:
            directory = os.path.dirname(log_file)
            
            # a bare file name goes in the current folder, which has no folder part to create
            if directory:
                os.makedirs(directory, exist_ok=True)
            
            handler = TimedRotatingFileHandler(log_file, when="midnight", backupCount=4)
        else:
            handler = logging.StreamHandler()
        
        handler.setLevel(levels[log_level])
        handler.setFormatter(logging.Formatter(format))
        
        logger.addHandler(handler)
        
        return logger
    
    def _wol_factory(self) -> WolService:
        return WolService(self._config.wol)
    
    def _hosts_factory(self) -> list[HostService]:
        hosts_logger = self._logger.getChild('host')
        wol = self._wol_factory()
        
        instances = []
        
        for host in self._config.hosts:
            instances.append(HostService(host, self._config.hosts_policy, datastore=self._hosts_datastore, wol=wol, logger=hosts_logger))
        
        host_map = {h.name: h for h in instances}
        for host_service in instances:
            dep_services = [host_map[dep] for dep in host_service.dependencies]
            host_service.set_dependencies(dep_services)
            if dep_services:
                dep_names = ', '.join(dep.name for dep in dep_services)
                self._logger.debug(f'Host "{host_service.name}" depends on: {dep_names}')
        
        return instances
    
    def _ups_units_factory(self) -> list[UpsService]:
        ups_logger = self._logger.getChild('ups')
        
        instances = []
        
        for ups in self._config.ups:
            ups_hosts = [host for host in self._hosts if host.name in ups.hosts]
            
            if not ups_hosts:
                self._logger.warning(f'UPS "{ups.name}" has no hosts configured. Skipping')
                continue
            
            instances.append(UpsService(ups, ups_hosts, self._config.ups_units_policy, datastore=self._ups_datastore, logger=ups_logger))
        
        return instances
    
    def _acquire_pid_file(self) -> int | None:
        pid_file = os.open(self._pid_filepath, os.O_RDWR | os.O_CREAT, 0o644)
        
        # the lock is released by the kernel when the service dies, so a stale pid file never blocks a new service
        try:
            fcntl.flock(pid_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(pid_file)
            return None
        
        os.ftruncate(pid_file, 0)
        os.write(pid_file, str(os.getpid()).encode('utf-8'))
        
        return pid_file
    
    def _release_pid_file(self, pid_file: int) -> None:
        try:
            os.unlink(self._pid_filepath)
        except OSError as e:
            self._logger.error(f"Failed to remove pid file {self._pid_filepath}: {e}")
        
        os.close(pid_file)
    
    def _get_running_pid(self) -> int | None:
        try:
            pid_file = os.open(self._pid_filepath, os.O_RDONLY)
        except FileNotFoundError:
            return None
        
        # the running service holds an exclusive lock on its pid file
        try:
            fcntl.flock(pid_file, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            pid = os.read(pid_file, 32).decode('utf-8').strip()
            
            return int(pid) if pid.isdigit() else None
        finally:
            os.close(pid_file)
        
        return None
    
    def _send_reload_signal(self) -> bool:
        pid = self._get_running_pid()
        
        if pid is None:
            return False
        
        os.kill(pid, signal.SIGHUP)
        self._logger.info(f'Sent reload signal to process {pid}')
        
        return True
    
    async def _healthcheck(self) -> list[str]:
        problems = []
        
        if self._get_running_pid() is None:
            problems.append("Service is not running")
        
        for ups in self._config.ups:
            nut = Nut(ups.nut_host, ups.nut_port, logger=self._logger.getChild('ups'))
            
            try:
                await nut.get_ups_vars(ups.nut_id)
            except Exception as e:
                problems.append(f'UPS "{ups.name}" can\'t be reached: {e}')
            finally:
                await nut.disconnect()
        
        return problems
    
    async def _run_daemon(self) -> str:
        loop = asyncio.get_running_loop()
        received: asyncio.Future = loop.create_future()
        
        def on_signal(action: str) -> None:
            if not received.done():
                received.set_result(action)
        
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGQUIT):
            loop.add_signal_handler(sig, on_signal, 'stop')
        
        loop.add_signal_handler(signal.SIGHUP, on_signal, 'reload')
        
        self._hosts = self._hosts_factory()
        self._ups_units = self._ups_units_factory()
        
        try:
            work = asyncio.create_task(self._serve())
            
            await asyncio.wait([work, received], return_when=asyncio.FIRST_COMPLETED)
            
            if received.done():
                work.cancel()
                await asyncio.gather(work, return_exceptions=True)
                
                return received.result()
            
            # the work only ends with an error
            work.result()
            
            raise SentinelHlRuntimeError("Service stopped unexpectedly")
        finally:
            await self._disconnect_ups_units()
    
    async def _serve(self) -> None:
        await self._discover_hosts()
        await self._poll_ups_units()
        await self._check_hosts(run_discovery=False)
        
        self._logger.info("Polling for new events...")
        
        loops = [
            asyncio.create_task(self._every(self._config.ups_poll_interval, self._poll_ups_units, 'UPS poll')),
            asyncio.create_task(self._every(self._config.hosts_check_interval, self._check_hosts, 'hosts check')),
        ]
        
        try:
            done, _ = await asyncio.wait(loops, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in loops:
                task.cancel()
            
            await asyncio.gather(*loops, return_exceptions=True)
        
        # the loops never end on their own, so one that did failed
        for task in done:
            if task.exception() is not None:
                raise task.exception()
    
    async def _every(self, interval: int, job: Callable[[], Awaitable[None]], name: str) -> None:
        run_time = time.monotonic()
        
        while True:
            run_time += interval
            time_left = run_time - time.monotonic()
            
            if time_left > 0:
                self._logger.debug(f'Sleeping for {time_left:.1f}s until next {name}')
                await asyncio.sleep(time_left)
            else:
                self._logger.debug(f'Running {name} now')
                run_time = time.monotonic()
            
            await job()
    
    async def _discover_hosts(self) -> None:
        self._logger.info("Running initial hosts discovery...")
        
        await asyncio.gather(*(self._discover_host(host) for host in self._hosts))
    
    async def _discover_host(self, host: HostService) -> None:
        try:
            await host.discover()
            self._logger.info(f'Host "{host.name}" ip: {host.ip}, MAC: {host.mac}')
            
            if host.acknowledged:
                self._logger.warning(f'Host "{host.name}" is acknowledged as down. Won\'t check its status')
        except Exception as e:
            self._logger.warning(f'Discovery failed for host "{host.name}": {e}')
    
    async def _poll_ups_units(self) -> None:
        for ups in self._ups_units:
            try:
                await ups.poll()
            except Exception as e:
                self._logger.exception(e)
    
    async def _check_hosts(self, run_discovery: bool = True) -> None:
        # one after another, so the dependencies listed before a host have a fresh status when it's woken
        for host in self._hosts:
            try:
                if run_discovery:
                    await host.discover()
                
                await host.check()
            except Exception as e:
                self._logger.exception(e)
    
    async def _disconnect_ups_units(self) -> None:
        for ups in self._ups_units:
            await ups.disconnect()
