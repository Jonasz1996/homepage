"""Ronde 7 nr. 6: een TCP-check met TLS (LDAPS, SMTPS, IMAPS): handshake, certificaat en vervaldatum."""

import asyncio
import ssl
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from pydantic import ValidationError

from app.monitoring.checks import check_tcp
from app.schemas import CheckIn

END = datetime(2031, 1, 1, tzinfo=timezone.utc)


def _cert(tmp_path):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "ldap.lan")])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(datetime.now(timezone.utc) - timedelta(days=1)).not_valid_after(END)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("ldap.lan")]), critical=False)
            .sign(key, hashes.SHA256()))
    crt, pem = tmp_path / "c.pem", tmp_path / "k.pem"
    crt.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    pem.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()))
    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ctx.load_cert_chain(crt, pem)
    return ctx


async def _close(reader, writer):
    writer.close()


async def test_tls(tmp_path):
    server = await asyncio.start_server(_close, "127.0.0.1", 0, ssl=_cert(tmp_path))
    port = server.sockets[0].getsockname()[1]
    async with server:
        ok = await check_tcp(f"127.0.0.1:{port}", 5, {"tls": True, "insecure": True})
        assert ok.ok and ok.cert_expires == END
        bad = await check_tcp(f"127.0.0.1:{port}", 5, {"tls": True})
        assert not bad.ok and bad.error.startswith("Certificaat niet vertrouwd")
        assert "naam op het certificaat" in bad.error  # op IP zonder tls_name
        bad = await check_tcp(f"127.0.0.1:{port}", 5, {"tls": True, "tls_name": "ldap.lan"})
        assert not bad.ok and "naam op het certificaat" not in bad.error  # zelfondertekend blijft niet vertrouwd
        # Zonder tls: gewoon verbinden, geen certificaat.
        plain = await check_tcp(f"127.0.0.1:{port}", 5, {})
        assert plain.ok and plain.cert_expires is None


async def test_tls_op_een_poort_zonder_tls():
    async def hello(reader, writer):
        writer.write(b"220 smtp.lan ESMTP\r\n")
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(hello, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with server:
        out = await check_tcp(f"127.0.0.1:{port}", 5, {"tls": True, "insecure": True})
    assert not out.ok and "spreekt deze poort wel TLS" in out.error


def test_schema():
    c = CheckIn(type="tcp", target="192.168.0.5:636", tls=True, tls_name="ldap.jbogaert.be")
    assert c.tls and c.tls_name == "ldap.jbogaert.be"
    assert CheckIn(type="http", tls=True, tls_name="x.be").tls is None
    with pytest.raises(ValidationError):
        CheckIn(type="tcp", target="a:1", tls=True, tls_name="geen spaties")
