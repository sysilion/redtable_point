"""공용 픽스처. 어떤 테스트도 실제 네트워크나 저장소의 data/ 를 건드리지 않는다."""

import socket

import pytest


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*_args, **_kwargs):
        raise AssertionError("테스트에서 네트워크 접근이 발생했습니다")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
