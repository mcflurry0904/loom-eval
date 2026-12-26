from unittest.mock import Mock, call, patch

import httpx
import pytest

from run_virtual import wait_for_health


def test_health_waits_for_http_200():
    proc = Mock()
    proc.poll.return_value = None
    with patch("run_virtual.httpx.Client") as client, patch("run_virtual.time.sleep"):
        get = client.return_value.__enter__.return_value.get
        get.side_effect = [httpx.ConnectError("starting"), httpx.Response(503), httpx.Response(200)]
        assert wait_for_health(proc, 8770)
        assert get.call_args_list == [call("http://127.0.0.1:8770/health", timeout=1.0)] * 3


@pytest.mark.parametrize(("exit_code", "timeout"), [(1, 30), (None, 0)])
def test_health_aborts_on_exit_or_timeout(exit_code, timeout):
    proc = Mock()
    proc.poll.return_value = exit_code
    with patch("run_virtual.httpx.Client") as client:
        assert not wait_for_health(proc, 8760, timeout)
        client.return_value.__enter__.return_value.get.assert_not_called()
