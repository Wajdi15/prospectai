"""FastAPI dependencies. Everything comes from app.state, set by the app factory."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from prospectai.config import Settings
from prospectai.paths import AppPaths
from prospectai.services.http_client import SafeHttpClient
from prospectai.services.robots import RobotsCache
from prospectai.services.secrets import SecretStore


def get_session(request: Request) -> Iterator[Session]:
    with request.app.state.session_factory() as session:
        yield session


def get_paths(request: Request) -> AppPaths:
    return request.app.state.paths


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_secret_store(request: Request) -> SecretStore:
    return request.app.state.secret_store


def get_http_client(request: Request) -> SafeHttpClient:
    return request.app.state.http_client


def get_robots_cache(request: Request) -> RobotsCache:
    return request.app.state.robots_cache


SessionDep = Annotated[Session, Depends(get_session)]
PathsDep = Annotated[AppPaths, Depends(get_paths)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
SecretStoreDep = Annotated[SecretStore, Depends(get_secret_store)]
HttpDep = Annotated[SafeHttpClient, Depends(get_http_client)]

RobotsDep = Annotated[RobotsCache, Depends(get_robots_cache)]
