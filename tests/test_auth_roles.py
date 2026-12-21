from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.api.dependencies import (
    CurrentUser,
    get_current_user,
    require_admin,
    require_instructor,
    require_student,
)
from app.core.exceptions import AppException, app_exception_handler


@pytest.fixture(
    params=[
        (require_student, "STUDENT", "AUTH_STUDENT_REQUIRED"),
        (require_instructor, "INSTRUCTOR", "AUTH_INSTRUCTOR_REQUIRED"),
        (require_admin, "ADMIN", "AUTH_ADMIN_REQUIRED"),
    ]
)
def protected_api(request):
    dependency, allowed_role, error_code = request.param
    app = FastAPI()
    app.add_exception_handler(AppException, app_exception_handler)

    @app.get("/protected")
    def protected(user: Annotated[CurrentUser, Depends(dependency)]):
        return {"id": user.id, "role": user.role}

    return app, allowed_role, error_code


@pytest.mark.parametrize("role", ["STUDENT", "INSTRUCTOR", "ADMIN"])
def test_role_dependency_allows_only_matching_role(protected_api, role):
    app, allowed_role, error_code = protected_api
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(id=7, role=role)

    with TestClient(app) as client:
        response = client.get("/protected")

    if role == allowed_role:
        assert response.status_code == 200
        assert response.json() == {"id": 7, "role": role}
    else:
        assert response.status_code == 403
        assert response.json()["code"] == error_code


def test_role_dependency_requires_authentication(protected_api):
    app, _, _ = protected_api

    with TestClient(app) as client:
        response = client.get("/protected")

    assert response.status_code == 401
    assert response.json()["code"] == "AUTH_REQUIRED"
    assert response.headers["WWW-Authenticate"] == "Bearer"
