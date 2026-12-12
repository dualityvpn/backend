from firebase_admin import auth, exceptions
from settings import Settings
from sdk.lock import Lock
from usecases.storage.lock import DMELock
from usecases.api.auth.firebase_auth.identity import FirebaseIdentity
from usecases.api.auth.firebase_auth.request import FirebaseLoginRequest
from usecases.api.auth.base import BaseAuthUseCase
from sdk.usecase.use_case import BaseUseCaseResponse
from usecases.api.auth.firebase_auth.response import FirebaseLoginResponse
from model.account import UserAccount
from usecases.storage.shortcuts import get_user_storage
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from sdk.usecase import ApplicationError
from adapters.telegram import get_herald
import string
import random
from uuid import UUID


class FirebaseLoginUseCase(BaseAuthUseCase):

    async def __execute__(self, request: FirebaseLoginRequest) -> BaseUseCaseResponse[FirebaseLoginResponse]:
        user_storage = get_user_storage()
        identity: FirebaseIdentity = await self.verify_token(request.id_token)
        email: str = identity.email
        uid: str = identity.uid

        lock: Lock = DMELock.create_lock(
            resource=str(uid),
            timeout=30,
            blocking=False,
        )
        async with lock as _lock:
            assert await _lock.owned()
            if user := await self.find_user_by_firebase_uid(uid):
                return await self.login_user(user, request.fingerprint)

            if not identity.email_verified:
                # From here the e-mail decides which account the caller gets: an existing one
                # with this address, or a new one that takes the address. Only a verified
                # e-mail proves the caller owns it.
                raise ApplicationError(status=403, message="The e-mail of this sign-in is not verified")

            user: UserAccount | None = await self.find_user_by_email(email)
            if not user:
                user: UserAccount = UserAccount.new(
                    email=email,
                    plain_password=self.generate_random_password(),
                    must_complete_challenge=False,
                    firebase_uid=uid,
                    is_accepted_tos=False,
                    is_accepted_privacy_policy=False,
                    is_accepted_bandwidth_policy=False
                )
                await user_storage.create(user)
                await self.account_registered(user)

                # Assign welcome package
                if Settings.TRAFFIC_DEFAULT_LIMIT_ENABLED:
                    from interfaces.user.traffic import UserTrafficInterface
                    from model.traffic.package import PackageID
                    from model.traffic.catalogue import package_factory
                    traffic_interface = UserTrafficInterface(user_id=user.uuid)
                    welcome_package = package_factory(PackageID.WELCOME)
                    await traffic_interface.add_package(welcome_package, as_new=True)

                # Process referral if provided
                referral = await self._process_referral(
                    referral_code=request.referral_code,
                    referrer_user_id=request.referrer_user_id,
                    referred_user_id=user.uuid
                )
                await get_herald().send_server_event(
                    f"signed up"
                    f"\nconfirmation challenged: no:firebase"
                    f"\nreferral: {referral}"
                    f"\n{user.uuid}"
                )
                return await self.login_user(user, request.fingerprint)


            # If user found by email, update firebase uid
            user.firebase_uid = uid
            spec = AndQueryUnit()
            spec.add(QueryBuilder({"uuid": str(user.uuid)}))
            await user_storage.update(user, spec)
            return await self.login_user(user, request.fingerprint)

    async def verify_token(self, id_token: str) -> FirebaseIdentity:
        if not id_token:
            raise ApplicationError(status=400, message="Token is required")

        try:
            decoded_token = auth.verify_id_token(id_token, check_revoked=True)
        except exceptions.FirebaseError as e:
            raise ApplicationError(
                status=403,
                message="Invalid Firebase token: " + str(e)
            )
        if decoded_token is None:
            raise ApplicationError(status=400, message="Invalid token format")

        uid: str = decoded_token.get('uid')
        email: str = decoded_token.get('email')
        # Validate required fields
        if not uid:
            raise ApplicationError(status=400, message="UID not found in token")
        if not email:
            raise ApplicationError(status=400, message="Email not found in token")
        try:
            normalized_email = self.normalize_email(email)
        except ValueError:
            raise ApplicationError(status=400, message="Invalid email format in token")
        if not normalized_email:
            raise ApplicationError(status=400, message="Invalid email format in token")
        return FirebaseIdentity(
            uid=uid,
            email=normalized_email,
            email_verified=decoded_token.get('email_verified') is True,
        )

    @staticmethod
    def normalize_email(email: str) -> str:
        """Normalize email to lowercase and strip whitespace"""
        if not email or "@" not in email:
            raise ValueError("Invalid email format")
        return email.strip().lower()

    async def login_user(
            self,
            user: UserAccount, fingerprint: str | None = None
    ) -> BaseUseCaseResponse[FirebaseLoginResponse]:
        session = await self.create_session(
            user=user,
            fingerprint=fingerprint,
            scopes=self.user_granted_scopes
        )
        refresh_token = self.create_refresh_token(session.uuid)
        access_token = self.create_access_token(user.uuid, session.scopes)
        return BaseUseCaseResponse(FirebaseLoginResponse(
            access_token=access_token,
            refresh_token=refresh_token
        ))

    @staticmethod
    def generate_random_password(length: int = 12):
        characters = string.ascii_letters + string.digits
        return ''.join(random.choice(characters) for _ in range(length))

    async def _process_referral(
        self,
        referral_code: str | None,
        referrer_user_id: UUID | None,
        referred_user_id: UUID
    ) -> bool:
        """
        Process referral for a new user during Firebase authentication.
        Returns True if referral was successfully processed, False otherwise.
        """
        if not referral_code and not referrer_user_id:
            return False

        referral_success = False
        try:
            from usecases.api.referral.usecases import ProcessReferralUseCase, ProcessReferralRequest
            referral_request = ProcessReferralRequest(
                referral_code=referral_code,
                referrer_user_id=referrer_user_id,
                referred_user_id=referred_user_id
            )
            referral_response = await ProcessReferralUseCase().execute(referral_request)
            referral_success = referral_response.value.success

            if referral_success:
                self.logger.info(f"Referral processed successfully for user {referred_user_id}")
            else:
                self.logger.warning(
                    f"Referral processing failed for user {referred_user_id}: "
                    f"{getattr(referral_response.data, 'message', 'Unknown error')}"
                )

        except Exception as e:
            self.logger.error(f"Error processing referral for user {referred_user_id}: {e}")

        return referral_success
