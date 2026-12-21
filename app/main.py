from fastapi import FastAPI

from app.api.router import api_router
from app.core.exceptions import AppException, app_exception_handler

app = FastAPI(title="AWSome API")
app.add_exception_handler(AppException, app_exception_handler)
app.include_router(api_router)
