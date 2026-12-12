from decimal import Decimal
from pydantic import BaseModel


class StripePackagePrice(BaseModel):
    """Response model for package price lookup."""
    package_id: str
    product_id: str
    price_id: str
    amount: Decimal
    currency: str

    class Config:
        json_encoders = {
            Decimal: lambda v: float(v)
        }
