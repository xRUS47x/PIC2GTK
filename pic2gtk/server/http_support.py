"""Loopback HTTP helpers, origin checks and explicit address binding."""
import ipaddress, json, socket
from http.server import BaseHTTPRequestHandler

class Handler(BaseHTTPRequestHandler):
    server_version = 'PIC2GTK-1.0-RC4-P3'

    def setup(self):
        super().setup()
        self.connection.settimeout(30)

    def send_bytes(self, status, data, mime):
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, socket.timeout):
            pass

    def reply(self, status, data):
        self.send_bytes(status, json.dumps(data, ensure_ascii=False, allow_nan=False).encode(), 'application/json; charset=utf-8')

    def local(self, navigation=False):
        hosts = self.headers.get_all('Host', [])
        origins = self.headers.get_all('Origin', [])
        if len(hosts) != 1 or len(origins) > 1:
            return False
        host = hosts[0].lower()
        return host in self.server.allowed_hosts and (not origins or origins[0] == 'http://' + host) and (navigation or self.headers.get('Sec-Fetch-Site') != 'cross-site')

def bind_settings(host, allow_lan=False):
    """Use explicit addresses only; never bind to all interfaces implicitly."""
    if host.lower() == 'localhost':
        return ('localhost', '127.0.0.1', socket.AF_INET)
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        raise ValueError('Host must be localhost or an explicit IPv4/IPv6 address') from None
    if address.is_unspecified or address.is_multicast or getattr(address, 'scope_id', None) or (address.is_link_local and address.version == 6):
        raise ValueError('Specific unicast IP without an IPv6 zone identifier required; wildcard addresses are not allowed')
    if not address.is_loopback and (not allow_lan):
        raise ValueError('Non-loopback addresses require --allow-lan (no login or TLS)')
    return (str(address), str(address), socket.AF_INET6 if address.version == 6 else socket.AF_INET)

def authority(host, port):
    name = f'[{host}]' if ':' in host else host
    return name if port == 80 else f'{name}:{port}'
