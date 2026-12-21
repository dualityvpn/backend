"""The uTLS client fingerprint of the configurations of /v4/vpn/config (docs/ROUTING.md, "TLS client fingerprint")."""
from sdk.xtls.models import TlsFingerprint

# The browser ClientHello the TLS handshakes of /v4/vpn/config imitate.
V4_TLS_FINGERPRINT = TlsFingerprint.FIREFOX
