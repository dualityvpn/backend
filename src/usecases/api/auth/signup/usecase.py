import uuid
from uuid import UUID
from datetime import timedelta
from typing import Self
from sdk.usecase.use_case import BaseUseCaseResponse
from model.account import UserAccount, UserSession
from model.account.account import is_deliverable_email
from settings import Settings
from sdk.web.public_url import public_host
from usecases.storage.shortcuts import get_user_storage
from usecases.api.auth.signup.response import SignUpResponse
from usecases.api.auth.signup.request import SignUpRequest, ChallengeRequest
from tasks.notifications.send_mail import SendEmailEvent
from adapters.notifications.message_factory import MessageFactory
from usecases.storage.shortcuts import cache_storage
from adapters.telegram.herald import get_herald
from ..base import BaseAuthUseCase
from ..exceptions import BaseSignUpException


class SignUpUseCase(BaseAuthUseCase):

    _MUST_COMPLETE_CHALLENGE: bool = Settings.SIGNUP_CHALLENGE_ENABLED

    async def __execute__(
        self: Self,
        request: SignUpRequest | ChallengeRequest,
    ) -> BaseUseCaseResponse[SignUpResponse]:
        if not Settings.SIGNUP_ENABLED:
            raise BaseSignUpException(message="Sign up is temporary disabled. We apologize for any inconvenience and appreciate your patience!", status=400)    # noqa

        if isinstance(request, ChallengeRequest):
            if await self.sign_up_challenge_complete(challenge_id=request.challenge_id):
                return BaseUseCaseResponse()
            raise BaseSignUpException(message="Challenge failed", status=400)

        if not is_deliverable_email(request.email):
            # The domain of Telegram accounts' placeholder addresses is not an email to sign up with.
            raise BaseSignUpException(message="Invalid email address", status=400)
        if not request.is_accepted_tos:
            raise BaseSignUpException(message="TOS must be accepted", status=400)
        if not request.is_accepted_privacy_policy:
            raise BaseSignUpException(message="Privacy policy must be accepted", status=400)
        existing_user: UserAccount | None = await self.find_user_by_email(request.email)
        if existing_user:
            return await self.sign_in_existing_user(existing_user, request)

        user: UserAccount = await self.create_user(request)
        session: UserSession = await self.create_session(
            user=user,
            fingerprint=request.fingerprint,
            scopes=self.user_granted_scopes
        )
        if self._MUST_COMPLETE_CHALLENGE:
            await self.sign_up_challenge(user)
        await get_user_storage().create(user)
        await self.account_registered(user)

        if Settings.TRAFFIC_DEFAULT_LIMIT_ENABLED:
            await self.give_welcome_package(user)

        # Process referral if provided
        referral_success = False
        if request.referral_code or request.referrer_user_id:
            try:
                from usecases.api.referral.usecases import ProcessReferralUseCase, ProcessReferralRequest
                referral_request = ProcessReferralRequest(
                    referral_code=request.referral_code,
                    referrer_user_id=request.referrer_user_id,
                    referred_user_id=user.uuid
                )
                referral_response = await ProcessReferralUseCase().execute(referral_request)
                referral_success = referral_response.value.success

                if referral_success:
                    self.logger.info(f"Referral processed successfully for user {user.uuid}")
                else:
                    self.logger.warning(f"Referral processing failed for user {user.uuid}: {referral_response.data.message}")

            except Exception as e:
                self.logger.error(f"Error processing referral for user {user.uuid}: {e}")
        
        await get_herald().send_server_event(
            f"signed up\n"
            f"confirmation challenged: {self._MUST_COMPLETE_CHALLENGE}\n"
            f"referral: {referral_success}\n"
            f"device: {request.device_repr()}\n"
            f"\n{user.uuid}"
        )
        return BaseUseCaseResponse(
            SignUpResponse(
                access_token=self.create_access_token(user.uuid, scopes=session.scopes),
                refresh_token=self.create_refresh_token(session.uuid),
                require_challenge=self._MUST_COMPLETE_CHALLENGE
            )
        )

    async def sign_in_existing_user(
        self: Self,
        user: UserAccount,
        request: SignUpRequest,
    ) -> BaseUseCaseResponse[SignUpResponse]:
        """Sign up with an already registered email: behave like login, mutate nothing.

        The account (credentials, email confirmation state) is left untouched.
        On a credential mismatch the conflict error is raised so clients fall
        back to the login screen.
        """
        if not user.is_valid_password(request.password):
            raise BaseSignUpException(message="User already exists", status=409)
        session: UserSession = await self.create_session(
            user=user,
            fingerprint=request.fingerprint,
            scopes=self.user_granted_scopes
        )
        return BaseUseCaseResponse(
            SignUpResponse(
                access_token=self.create_access_token(user.uuid, scopes=session.scopes),
                refresh_token=self.create_refresh_token(session.uuid),
                require_challenge=user.waiting_for_approval and not user.email_approved
            )
        )

    @classmethod
    async def sign_up_challenge(cls, user: UserAccount):
        # The confirmation link must point at the host of the environment the
        # account registered on: a test-stack signup has to receive a test-stack
        # challenge URL, otherwise the prod host rejects the token with 403 and
        # the account can never confirm its email. CONFIRMATION_BASE_URL is set
        # per environment in Vault; fall back to APP_DOMAIN when it is unset.
        confirmation_host: str = public_host()
        challenge_id: UUID = uuid.uuid4()
        link: str = f"https://{confirmation_host}/challenge/{challenge_id}"
        cache = cache_storage()
        user.waiting_for_approval = True
        name, value = f"challenge:{challenge_id}", str(user.uuid)
        await cache.set(name, value, ex=timedelta(days=7))
        await SendEmailEvent.raise_background(
            await MessageFactory().welcome(user.email, activation_link=link)
        )

    async def sign_up_challenge_complete(self, challenge_id: UUID | str) -> bool:
        cache = cache_storage()
        user_id: bytes | None = await cache.get(f"challenge:{challenge_id}")
        if not user_id:
            return False
        user_id: str = user_id.decode("utf-8")
        user: UserAccount = await self.find_user_by_uuid(user_id)   # noqa
        if not user:
            raise BaseSignUpException(message="User does not exist", status=404)
        if not user.waiting_for_approval:
            return True
        if user.email_approved:
            return True
        user.email_approved = True
        user.waiting_for_approval = False
        await self.update_user(user)
        if user.devices:
            from tasks.notifications.send_push import SendPushEvent, PushNotification
            await SendPushEvent.raise_background(PushNotification(
                account=user.uuid,
                device_id=user.devices[-1].device_id,
                title="Welcome!",
                message="You can now connect to servers."
            ))
        await get_herald().send_server_event(
            f"challenge completed:\n:{user.uuid}"
        )
        return True

    @classmethod
    async def create_user(cls, request: SignUpRequest) -> UserAccount:
        user: UserAccount = UserAccount.new(
            email=request.email.lower(),
            plain_password=request.password,
            is_accepted_tos=request.is_accepted_tos,
            is_accepted_privacy_policy=request.is_accepted_privacy_policy,
            is_accepted_bandwidth_policy=request.is_accepted_bandwidth_policy,
            must_complete_challenge=cls._MUST_COMPLETE_CHALLENGE,
            device=request.device
        )
        return user

    @classmethod
    async def update_user(cls, user: UserAccount):
        from sdk.repository.mongo.query_builder import QueryBuilder, AndQueryUnit
        q = AndQueryUnit()
        q.add(QueryBuilder({"uuid": str(user.uuid)}))
        await get_user_storage().update(user, spec=q)
