"""
Mobile ISP detection based on ASN patterns and known mobile operators.
This list includes major mobile operators worldwide.
"""

# Known mobile operators by ASN and patterns
MOBILE_ISP_PATTERNS = {
    # Russia
    "MTS", "Beeline", "MegaFon", "Tele2", "Yota", "Tinkoff Mobile",
    # USA
    "Verizon Wireless", "AT&T Mobility", "T-Mobile USA", "Sprint",
    # Europe
    "Vodafone", "Orange", "O2", "Three", "Telefonica", "Deutsche Telekom",
    "EE", "TIM", "Wind", "Telia", "Telenor", "Base", "SFR",
    # Asia
    "China Mobile", "China Unicom", "China Telecom", "NTT DoCoMo",
    "SoftBank", "KDDI", "Airtel", "Jio", "Vi", "BSNL",
    # Other regions
    "Rogers", "Bell Canada", "Telus", "Telstra", "Optus", "Claro",
    "Movistar", "Vivo", "Oi", "Tim Brasil"
}

# Keywords that indicate mobile service
MOBILE_KEYWORDS = {
    "mobile", "wireless", "cellular", "lte", "4g", "5g", "gsm", "umts",
    "cell", "radio", "broadband mobile", "wireless broadband"
}


def is_mobile_isp(isp_name: str, asn: int = None) -> bool:
    """
    Determine if an ISP is a mobile operator.
    
    Args:
        isp_name: Name of the ISP
        asn: Autonomous System Number (optional)
    
    Returns:
        True if the ISP is likely a mobile operator
    """
    if not isp_name:
        return False
    
    isp_lower = isp_name.lower()
    
    # Check against known mobile operators
    for pattern in MOBILE_ISP_PATTERNS:
        if pattern.lower() in isp_lower:
            return True
    
    # Check for mobile keywords
    for keyword in MOBILE_KEYWORDS:
        if keyword in isp_lower:
            return True
    
    return False
