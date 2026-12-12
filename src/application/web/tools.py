from fastapi import Request
from fastapi.templating import Jinja2Templates
from settings import Settings


NOT_FOUND_PAGE = "404.html"
ERROR_PAGE = "error.html"


def render(template: str, request: Request, status_code: int = 200):
    templates = Jinja2Templates(directory=Settings.WEB_TEMPLATE_DIR)
    return templates.TemplateResponse(request, template, status_code=status_code)


def not_found(request: Request):
    """The "page not found" page, answered as 404."""
    return render(NOT_FOUND_PAGE, request, status_code=404)
