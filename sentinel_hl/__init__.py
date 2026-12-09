import sys
import argparse
from sentinel_hl.manager import SentinelHlManager
from sentinel_hl.exceptions import SentinelHlRuntimeError, SentinelHlConfigError
from sentinel_hl.info import __app_name__, __version__, __description__

def main():
    # get args from command line
    parser = argparse.ArgumentParser(description=__description__)
    
    parser.add_argument('--config', dest='config_file', help='Alternative config file')
    parser.add_argument('--log', dest='log_file', help='Log file where to write logs')
    parser.add_argument('--log-level', dest='log_level', help='Log level', choices=['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'])
    parser.add_argument('--version', action='version', version=f'{__app_name__} {__version__}')
    
    subparsers = parser.add_subparsers(title="Commands", dest="command")
    
    subparsers.add_parser('daemon', help='Run as daemon')
    
    subparsers.add_parser('daemon-reload', help='Reload running daemon')
    
    subparsers.add_parser('clear-cache', help='Clear the cached IP and MAC addresses of the hosts')
    
    ack_parser = subparsers.add_parser('ack', help='Acknowledge host down')
    ack_parser.add_argument('host', help='Host to acknowledge down')
    
    clear_ack_parser = subparsers.add_parser('clear-ack', help='Clear acknowledged host')
    clear_ack_parser.add_argument('host', help='Host to clear acknowledgment')
    
    subparsers.add_parser('configtest', help='Test the configuration file')
    
    subparsers.add_parser('healthcheck', help='Check that the service is running and every UPS answers, for monitoring. Exits with 1 if a problem is found')
    
    args = parser.parse_args()
    
    if args.command is None:
        parser.print_help()
        sys.exit()
    
    try:
        sentinel_hl = SentinelHlManager(log_file=args.log_file, log_level=args.log_level, config_file=args.config_file)
    except SentinelHlConfigError as e:
        print(e)
        print("\nCheck documentation for more information on how to configure Sentinel-Hl")
        sys.exit(2)
    except (SentinelHlRuntimeError, OSError) as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)
    
    try:
        if args.command == 'configtest':
            print("Configuration file is valid")
            ok = True
        elif args.command == 'daemon':
            ok = sentinel_hl.run_forever()
        elif args.command == 'daemon-reload':
            ok = sentinel_hl.reload()
        elif args.command == 'clear-cache':
            ok = sentinel_hl.clear_cache()
        elif args.command == 'ack':
            ok = sentinel_hl.ack_host(args.host)
        elif args.command == 'clear-ack':
            ok = sentinel_hl.ack_host(args.host, clear=True)
        elif args.command == 'healthcheck':
            problems = sentinel_hl.healthcheck()
            print('\n'.join(problems) or "Service is running and every UPS answers")
            ok = not problems
    except (SentinelHlRuntimeError, OSError) as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    
    sys.exit(0 if ok else 1)
