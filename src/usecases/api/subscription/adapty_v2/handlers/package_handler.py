from uuid import UUID
from typing import Optional
import logging
from model.traffic.package import DataPackage, PackageID
from model.traffic.catalogue import package_factory
from model.traffic.package_code import UnknownPackageCode, package_code, package_of_code
from duality_config.catalog import CatalogEntry, InstalledConfig
from model.payment.product_package import ProductPackage
from interfaces import UserTrafficInterface
from sdk.usecase.use_case import ApplicationError

logger = logging.getLogger(__name__)


class InvalidPackageError(ApplicationError):
    """Error for invalid package operations."""
    pass


class PackageHandler:
    """Handles data package operations for Adapty processing."""
    
    def __init__(self, user_id: UUID):
        self.user_id = user_id
        self.traffic_interface = UserTrafficInterface(user_id=user_id)
    
    async def add_package(
        self, 
        package_id: PackageID,
        as_new: bool = False
    ) -> tuple[Optional[int], Optional[int]]:
        """
        Add a data package to the user.
        
        Args:
            package_id: The package ID to add
            as_new: Whether to add as new (replace current) or extend
            
        Returns:
            Tuple of (previous_limit, new_limit)
            
        Raises:
            InvalidPackageError: If package operation fails
        """
        try:
            # Get current limits before operation
            previous_limit = await self.traffic_interface.current_limit()
            
            # Create package instance
            package = package_factory(package_id)
            
            # Add package using existing interface
            await self.traffic_interface.add_package(package=package, as_new=as_new)
            
            # Get new limit after operation
            new_limit = await self.traffic_interface.current_limit()
            
            return previous_limit, new_limit
            
        except Exception as e:
            raise InvalidPackageError(
                status=400,
                message=f"Failed to add package {package_code(package_id)}: {str(e)}"
            )
    
    async def set_unlimited(self) -> tuple[Optional[int], Optional[int]]:
        """
        Set user to unlimited traffic.
        
        Returns:
            Tuple of (previous_limit, new_limit)
        """
        try:
            previous_limit = await self.traffic_interface.current_limit()
            await self.traffic_interface.set_unlimited()
            new_limit = await self.traffic_interface.current_limit()
            
            return previous_limit, new_limit
            
        except Exception as e:
            raise InvalidPackageError(
                status=500,
                message=f"Failed to set unlimited: {str(e)}"
            )
    
    async def reset_to_default(self) -> tuple[Optional[int], Optional[int]]:
        """
        Reset user to default package.
        
        Returns:
            Tuple of (previous_limit, new_limit)
        """
        try:
            previous_limit = await self.traffic_interface.current_limit()
            default_package = package_factory(PackageID.DEFAULT)
            await self.traffic_interface.add_package(package=default_package, as_new=True)
            new_limit = await self.traffic_interface.current_limit()
            
            return previous_limit, new_limit
            
        except Exception as e:
            raise InvalidPackageError(
                status=500,
                message=f"Failed to reset to default package: {str(e)}"
            )
    
    async def current_package(self) -> DataPackage:
        """
        Get current user package.
        
        Returns:
            The current data package
        """
        return await self.traffic_interface.current_package()
    
    async def can_extend_current_package(self) -> bool:
        """
        Check if current package can be extended.
        
        Returns:
            True if current package can be extended
        """
        current = await self.current_package()
        extendable_packages = {PackageID.SMALL, PackageID.MEDIUM, PackageID.DEFAULT}
        return current.id in extendable_packages
    
    @classmethod
    def resolve_product(
        cls,
        vendor_product_id: str,
        store: str,
        base_plan_id: Optional[str] = None
    ) -> CatalogEntry:
        """
        Resolve a product using vendor product ID and store.

        Args:
            vendor_product_id: Product ID from the store (App Store, Play Store, Stripe)
            store: Store identifier (app_store, play_store, stripe)
            base_plan_id: Optional base plan ID (Stripe price ID or Google Play base plan)

        Returns:
            CatalogEntry with resolved product information

        Raises:
            InvalidPackageError: If product cannot be resolved
        """
        # Log product resolution attempt
        logger.info(
            f"Resolving product: vendor_product_id='{vendor_product_id}', "
            f"store='{store}', base_plan_id='{base_plan_id or 'N/A'}'"
        )

        product = InstalledConfig.catalog().resolve_product(
            vendor_product_id=vendor_product_id,
            store=store,
            base_plan_id=base_plan_id
        )

        if not product:
            # Log detailed information for debugging unknown products
            error_details = f"vendor_product_id='{vendor_product_id}', store='{store}'"
            if base_plan_id:
                error_details += f", base_plan_id='{base_plan_id}'"

            logger.error(f"Unknown product encountered: {error_details}")

            raise InvalidPackageError(
                status=400,
                message=f"Unknown product: {error_details}"
            )

        # Log successful resolution
        logger.info(
            f"Product resolved successfully: package_id={ProductPackage.of(product).name}, "
            f"access_level={product.access_level}, store={store}"
        )

        return product

    @classmethod
    def validate_package_id(cls, package_id: str) -> PackageID:
        """
        Validate and convert a package code (model.traffic.package_code).

        DEPRECATED: Use resolve_product() for webhook processing.
        This method is kept for backward compatibility with direct PackageID usage.

        Args:
            package_id: The package code

        Returns:
            Validated PackageID enum

        Raises:
            InvalidPackageError: If package ID is invalid
        """
        try:
            return package_of_code(package_id)
        except UnknownPackageCode:
            raise InvalidPackageError(
                status=400,
                message=f"Invalid package ID: {package_id}"
            )

    @classmethod
    def resolve_and_validate(
        cls,
        vendor_product_id: str,
        store: str,
        base_plan_id: Optional[str] = None
    ) -> tuple[CatalogEntry, PackageID]:
        """
        Resolve product and validate it.

        This is the recommended method for webhook processing as it handles
        multi-store product mapping and validation in one call.

        Args:
            vendor_product_id: Product ID from the store
            store: Store identifier
            base_plan_id: Optional base plan ID (Stripe price ID)

        Returns:
            Tuple of (CatalogEntry, PackageID)

        Raises:
            InvalidPackageError: If product cannot be resolved or validated
        """
        product = cls.resolve_product(vendor_product_id, store, base_plan_id)

        # Manual grants from Adapty dashboard grant packages that expire
        if product.is_manual_grant:
            logger.info(
                f"Manual grant detected: access_level={product.access_level}, "
                f"package_id={ProductPackage.of(product).name}, expires at subscription_expires_at"
            )

        return product, ProductPackage.of(product)