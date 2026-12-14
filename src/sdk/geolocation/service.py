import ipaddress
import logging
import os
from pathlib import Path
from typing import Optional

try:
    import geoip2.database
    import geoip2.errors
    GEOIP2_AVAILABLE = True
except ImportError:
    GEOIP2_AVAILABLE = False

from settings import Settings

from .models import LocationInfo
from .mobile_isps import is_mobile_isp

logger = logging.getLogger(__name__)


class GeolocationService:
    """Country and network of an IP address, read from the country and ASN databases"""

    # File names in db_path, as deps/downloads.lock puts them there.
    COUNTRY_DATABASE = "dbip-country-lite.mmdb"
    ASN_DATABASE = "dbip-asn-lite.mmdb"

    def __init__(self, db_path: str = "/opt/geoip"):
        self.db_path = Path(db_path)
        self.country_reader = None
        self.asn_reader = None
        self._initialize_readers()

    def _initialize_readers(self):
        """Open the readers of the country and ASN databases"""
        if not GEOIP2_AVAILABLE:
            logger.warning("geoip2 library not available. Location detection disabled.")
            return

        try:
            country_db = self.db_path / self.COUNTRY_DATABASE
            asn_db = self.db_path / self.ASN_DATABASE

            if country_db.exists():
                self.country_reader = geoip2.database.Reader(str(country_db))
                logger.info(f"Country database loaded: {country_db}")
            else:
                logger.warning(f"Country database not found: {country_db}")

            if asn_db.exists():
                self.asn_reader = geoip2.database.Reader(str(asn_db))
                logger.info(f"ASN database loaded: {asn_db}")
            else:
                logger.warning(f"ASN database not found: {asn_db}")

        except Exception as e:
            logger.error(f"Failed to initialize GeoIP readers: {e}")

    def _is_private_ip(self, ip: str) -> bool:
        """Check if IP address is private/local"""
        try:
            ip_obj = ipaddress.ip_address(ip)
            return ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local
        except ValueError:
            return True
    
    def get_location_info(self, ip: str) -> LocationInfo:
        """
        Get location information for an IP address.
        
        Args:
            ip: IP address string
            
        Returns:
            LocationInfo object with country, ISP, and mobile detection
        """
        if not ip or self._is_private_ip(ip):
            return LocationInfo.default(ip)
        
        if not GEOIP2_AVAILABLE or (not self.country_reader and not self.asn_reader):
            logger.debug("GeoIP not available")
            return LocationInfo.default(ip)
        
        country_code = "UNKNOWN"
        isp_name = "UNKNOWN"
        asn = None
        
        try:
            # Get country information
            if self.country_reader:
                try:
                    country_response = self.country_reader.country(ip)
                    country_code = country_response.country.iso_code or "UNKNOWN"
                except geoip2.errors.AddressNotFoundError:
                    logger.debug("Country not found for the address")
                except Exception as e:
                    logger.warning("Error getting country (%s)", type(e).__name__)
            
            # Get ISP/ASN information
            if self.asn_reader:
                try:
                    asn_response = self.asn_reader.asn(ip)
                    asn = asn_response.autonomous_system_number
                    isp_name = asn_response.autonomous_system_organization or "UNKNOWN"
                except geoip2.errors.AddressNotFoundError:
                    logger.debug("ASN not found for the address")
                except Exception as e:
                    logger.warning("Error getting ASN (%s)", type(e).__name__)
            
            # Determine if it's a mobile ISP
            mobile_isp = is_mobile_isp(isp_name, asn)
            
            return LocationInfo(
                country_code=country_code,
                isp=isp_name,
                is_mobile_isp=mobile_isp,
                ip_address=ip
            )
            
        except Exception as e:
            logger.error("Unexpected error getting location (%s)", type(e).__name__)
            return LocationInfo.default(ip)
    
    def close(self):
        """Close database readers"""
        try:
            if self.country_reader:
                self.country_reader.close()
            if self.asn_reader:
                self.asn_reader.close()
        except Exception as e:
            logger.warning(f"Error closing GeoIP readers: {e}")


# Global instance
_geolocation_service: Optional[GeolocationService] = None


def get_geolocation_service() -> GeolocationService:
    """Get global geolocation service instance"""
    global _geolocation_service
    if _geolocation_service is None:
        _geolocation_service = GeolocationService(os.path.join(Settings.PROJECT_ROOT, Settings.GEOIP_DIR))
    return _geolocation_service
