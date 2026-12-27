"""TLS: the library must fail closed. Never connect to a server it cannot verify."""

import pytest

from support.adapter import VSphereConnectionError
from support.certs import make_pki
from support.vcsim import VCSIM_PASSWORD, VCSIM_USERNAME, start_vcsim

pytestmark = pytest.mark.faults


def test_server_certificate_from_an_untrusted_ca_is_rejected(make_client, vcsim_server, tmp_path):
    # GIVEN a client that trusts a DIFFERENT CA than the one that signed vcsim's certificate
    other_ca = make_pki(tmp_path / "other", name="other").ca_cert
    # THEN connecting fails, instead of silently accepting the certificate
    with pytest.raises(VSphereConnectionError):
        make_client(ca_bundle=str(other_ca)).connect()


def test_no_ca_bundle_means_system_trust_and_rejects_a_private_ca(make_client, env):
    # The test CA is not in the system trust store, so with no ca_bundle this must fail.
    with pytest.raises(VSphereConnectionError):
        make_client(ca_bundle=None).connect()


def test_certificate_for_another_host_name_is_rejected(
    vcsim_binary, pki, tmp_path, make_client
):
    """The certificate is valid and signed by a trusted CA, but it is for 'other.example',
    not for the address we connect to (127.0.0.1)."""
    wrong_host_pki = make_pki(tmp_path / "wronghost", server_names=("other.example",), server_ips=())
    server = start_vcsim(vcsim_binary, wrong_host_pki, tmp_path / "wronghost-run")
    try:
        with pytest.raises(VSphereConnectionError):
            make_client(
                host=server.host,
                port=server.port,
                ca_bundle=str(wrong_host_pki.ca_cert),
                username=VCSIM_USERNAME,
                password=VCSIM_PASSWORD,
            ).connect()
    finally:
        server.stop()
