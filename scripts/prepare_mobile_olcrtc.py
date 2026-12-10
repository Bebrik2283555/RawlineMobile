"""Enforce RFC 1928 SOCKS5 method negotiation in olcrtc for RawlineMobile.

RawlineMobile probes bridge readiness by sending NO AUTH [5, 1, 0] first and
requiring [5, 255] before authenticating with username/password [5, 1, 2].
olcrtc previously ignored the offered methods slice and unconditionally chose
method 2 (or 0 when no SOCKS username was configured).
"""
from pathlib import Path
import sys

socks = Path(sys.argv[1]) / "internal/client/socks.go"
source = socks.read_text(encoding="utf-8")

old_import = '\t"net"\n'
new_import = '\t"net"\n\t"slices"\n'
if source.count(old_import) != 1:
    raise SystemExit("olcrtc socks.go import block changed; update prepare_mobile_olcrtc.py")

old_handshake = """\tif c.socksUser != "" {
\t\tif _, err := conn.Write([]byte{socksVersion, 2}); err != nil {
\t\t\treturn fmt.Errorf("write socks5 auth method: %w", err)
\t\t}
\t\treturn c.socks5UserPassAuth(conn)
\t}
\tif _, err := conn.Write([]byte{socksVersion, 0}); err != nil {
\t\treturn fmt.Errorf("write socks5 auth: %w", err)
\t}"""

new_handshake = """\tif c.socksUser != "" {
\t\tif !slices.Contains(methods, 2) {
\t\t\t_, _ = conn.Write([]byte{socksVersion, 0xff})
\t\t\treturn fmt.Errorf("unsupported socks5 auth method")
\t\t}
\t\tif _, err := conn.Write([]byte{socksVersion, 2}); err != nil {
\t\t\treturn fmt.Errorf("write socks5 auth method: %w", err)
\t\t}
\t\treturn c.socks5UserPassAuth(conn)
\t}
\tif !slices.Contains(methods, 0) {
\t\t_, _ = conn.Write([]byte{socksVersion, 0xff})
\t\treturn fmt.Errorf("unsupported socks5 auth method")
\t}
\tif _, err := conn.Write([]byte{socksVersion, 0}); err != nil {
\t\treturn fmt.Errorf("write socks5 auth: %w", err)
\t}"""

if source.count(old_handshake) != 1:
    raise SystemExit("olcrtc socks5Handshake changed; update prepare_mobile_olcrtc.py")

socks.write_text(
    source.replace(old_import, new_import, 1).replace(old_handshake, new_handshake, 1),
    encoding="utf-8",
    newline="\n",
)
