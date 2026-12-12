from sdk.usecase.response import BaseUseCaseResponseData


class SubscribeDualityNodesListResponse(BaseUseCaseResponseData):
    links: list[str]
