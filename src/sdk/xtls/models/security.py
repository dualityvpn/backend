"""
Security configuration models for XTLS.
"""

from typing import Optional, List, Dict, Any, Union
from pydantic import Field, field_validator
from enum import Enum, StrEnum
from .base import XTLSBaseModel


class CertificateUsage(str, Enum):
    """Certificate usage types."""
    ENCIPHERMENT = "encipherment"
    VERIFY = "verify"
    ISSUE = "issue"


class TlsFingerprint(StrEnum):
    """uTLS client fingerprints Xray-core accepts as `tlsSettings.fingerprint`."""
    CHROME = "chrome"
    FIREFOX = "firefox"
    SAFARI = "safari"
    IOS = "ios"
    EDGE = "edge"
    BROWSER_360 = "360"
    QQ = "qq"
    RANDOM = "random"
    RANDOMIZED = "randomized"


class CertificateObject(XTLSBaseModel):
    """Certificate configuration."""
    
    usage: CertificateUsage = Field(
        default=CertificateUsage.ENCIPHERMENT,
        description="Certificate usage type"
    )
    
    certificate_file: Optional[str] = Field(
        default=None,
        alias="certificateFile",
        description="Path to certificate file"
    )
    
    certificate: Optional[List[str]] = Field(
        default=None,
        description="Certificate content as list of PEM strings"
    )
    
    key_file: Optional[str] = Field(
        default=None,
        alias="keyFile",
        description="Path to private key file"
    )
    
    key: Optional[List[str]] = Field(
        default=None,
        description="Private key content as list of PEM strings"
    )
    
    ocsp_stapling: Optional[int] = Field(
        default=None,
        alias="ocspStapling",
        description="OCSP stapling cache time in seconds"
    )
    
    one_time_loading: bool = Field(
        default=False,
        alias="oneTimeLoading",
        description="Load certificate only once at startup"
    )
    
    build_chain: bool = Field(
        default=False,
        alias="buildChain",
        description="Build certificate chain automatically"
    )


class TlsSettingsObject(XTLSBaseModel):
    """TLS security configuration."""
    
    server_name: Optional[str] = Field(
        default=None,
        alias="serverName",
        description="Server name for SNI"
    )
    
    allow_insecure: bool = Field(
        default=False,
        alias="allowInsecure",
        description="Allow insecure TLS connections"
    )
    
    allow_insecure_ciphers: bool = Field(
        default=False,
        alias="allowInsecureCiphers",
        description="Allow insecure cipher suites"
    )
    
    disable_system_root: bool = Field(
        default=False,
        alias="disableSystemRoot",
        description="Disable system root CA certificates"
    )
    
    enable_session_resumption: bool = Field(
        default=False,
        alias="enableSessionResumption",
        description="Enable TLS session resumption"
    )
    
    certificates: Optional[List[CertificateObject]] = Field(
        default=None,
        description="List of certificates for server mode"
    )
    
    alpn: Optional[List[str]] = Field(
        default=None,
        description="Application-Layer Protocol Negotiation"
    )
    
    min_version: Optional[str] = Field(
        default=None,
        alias="minVersion",
        description="Minimum TLS version (1.0, 1.1, 1.2, 1.3)"
    )
    
    max_version: Optional[str] = Field(
        default=None,
        alias="maxVersion", 
        description="Maximum TLS version (1.0, 1.1, 1.2, 1.3)"
    )
    
    cipher_suites: Optional[str] = Field(
        default=None,
        alias="cipherSuites",
        description="Allowed cipher suites"
    )
    
    fingerprint: Optional[str] = Field(
        default=None,
        description="uTLS client fingerprint: the browser ClientHello the TLS handshake imitates "
                    "(TlsFingerprint names it); absent, the Go TLS library's own"
    )
    
    reject_unknown_sni: bool = Field(
        default=False,
        alias="rejectUnknownSni",
        description="Reject connections with unknown SNI"
    )
    
    pinned_peer_certificate_chain_sha256: Optional[List[str]] = Field(
        default=None,
        alias="pinnedPeerCertificateChainSha256",
        description="Pinned peer certificate chain SHA256 fingerprints"
    )
    
    pinned_peer_certificate_public_key_sha256: Optional[List[str]] = Field(
        default=None,
        alias="pinnedPeerCertificatePublicKeySha256", 
        description="Pinned peer certificate public key SHA256 fingerprints"
    )
    
    master_key_log: Optional[str] = Field(
        default=None,
        alias="masterKeyLog",
        description="Path to TLS master key log file for debugging"
    )


class XtlsFlow(str, Enum):
    """XTLS flow control modes."""
    XTLS_RPRX_VISION = "xtls-rprx-vision"
    XTLS_RPRX_VISION_UDP443 = "xtls-rprx-vision-udp443"


class XtlsSettingsObject(XTLSBaseModel):
    """XTLS security configuration."""
    
    server_name: Optional[str] = Field(
        default=None,
        alias="serverName",
        description="Server name for SNI"
    )
    
    allow_insecure: bool = Field(
        default=False,
        alias="allowInsecure",
        description="Allow insecure XTLS connections"
    )
    
    allow_insecure_ciphers: bool = Field(
        default=False,
        alias="allowInsecureCiphers",
        description="Allow insecure cipher suites"
    )
    
    disable_system_root: bool = Field(
        default=False,
        alias="disableSystemRoot",
        description="Disable system root CA certificates"
    )
    
    certificates: Optional[List[CertificateObject]] = Field(
        default=None,
        description="List of certificates for server mode"
    )
    
    alpn: Optional[List[str]] = Field(
        default=None,
        description="Application-Layer Protocol Negotiation"
    )
    
    min_version: Optional[str] = Field(
        default=None,
        alias="minVersion",
        description="Minimum TLS version (1.0, 1.1, 1.2, 1.3)"
    )
    
    max_version: Optional[str] = Field(
        default=None,
        alias="maxVersion",
        description="Maximum TLS version (1.0, 1.1, 1.2, 1.3)"
    )
    
    cipher_suites: Optional[str] = Field(
        default=None,
        alias="cipherSuites",
        description="Allowed cipher suites"
    )
    
    fingerprint: Optional[str] = Field(
        default=None,
        description="uTLS client fingerprint: the browser ClientHello the TLS handshake imitates "
                    "(TlsFingerprint names it); absent, the Go TLS library's own"
    )
    
    reject_unknown_sni: bool = Field(
        default=False,
        alias="rejectUnknownSni",
        description="Reject connections with unknown SNI"
    )
    
    pinned_peer_certificate_chain_sha256: Optional[List[str]] = Field(
        default=None,
        alias="pinnedPeerCertificateChainSha256",
        description="Pinned peer certificate chain SHA256 fingerprints"
    )
    
    pinned_peer_certificate_public_key_sha256: Optional[List[str]] = Field(
        default=None,
        alias="pinnedPeerCertificatePublicKeySha256",
        description="Pinned peer certificate public key SHA256 fingerprints"
    )


class RealitySettingsObject(XTLSBaseModel):
    """Reality protocol security configuration."""
    
    dest: Optional[str] = Field(
        default=None,
        description="Destination address for Reality masquerading (host:port)"
    )
    
    xver: int = Field(
        default=0,
        description="PROXY protocol version (0-2)"
    )
    
    server_names: Optional[List[str]] = Field(
        default=None,
        alias="serverNames",
        description="List of valid server names for masquerading"
    )
    
    private_key: Optional[str] = Field(
        default=None,
        alias="privateKey",
        description="Private key for Reality protocol"
    )
    
    min_client_ver: Optional[str] = Field(
        default=None,
        alias="minClientVer",
        description="Minimum client version"
    )
    
    max_client_ver: Optional[str] = Field(
        default=None,
        alias="maxClientVer", 
        description="Maximum client version"
    )
    
    max_time_diff: int = Field(
        default=0,
        alias="maxTimeDiff",
        description="Maximum time difference in milliseconds"
    )
    
    short_ids: Optional[List[str]] = Field(
        default=None,
        alias="shortIds",
        description="List of short IDs for client identification"
    )
    
    # Server-side fields
    show: bool = Field(
        default=False,
        description="Show debug information"
    )
    
    public_key: Optional[str] = Field(
        default=None,
        alias="publicKey",
        description="Public key for Reality protocol"
    )
    
    spider_x: Optional[str] = Field(
        default=None,
        alias="spiderX",
        description="Spider X parameter"
    )
    
    spider_y: Optional[List[int]] = Field(
        default=None,
        alias="spiderY",
        description="Spider Y parameters"
    )
    
    fingerprint: Optional[str] = Field(
        default=None,
        description="TLS fingerprint for masquerading"
    )
    
    server_name: Optional[str] = Field(
        default=None,
        alias="serverName",
        description="Server name for client configuration"
    )


class SecurityType(str, Enum):
    """Security layer types."""
    NONE = "none"
    TLS = "tls"
    XTLS = "xtls"
    REALITY = "reality"


class SecuritySettingsUnion:
    """Union type for security settings."""
    
    @staticmethod
    def validate_security_settings(security: Optional[str], settings: Optional[Dict[str, Any]]) -> Optional[Union[TlsSettingsObject, XtlsSettingsObject, RealitySettingsObject]]:
        """Validate and convert security settings based on security type."""
        if not security or not settings:
            return None
            
        if security == SecurityType.TLS:
            return TlsSettingsObject(**settings)
        elif security == SecurityType.XTLS:
            return XtlsSettingsObject(**settings)
        elif security == SecurityType.REALITY:
            return RealitySettingsObject(**settings)
        else:
            return None