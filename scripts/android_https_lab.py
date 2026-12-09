"""Create a short-lived lab certificate and serve Android rehearsal over Wi-Fi."""
import argparse
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from ipaddress import IPv4Address
from pathlib import Path
from tempfile import TemporaryDirectory

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


def create_certificates(folder, address):
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    server_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'HLS Android Lab Temporary CA')])
    server_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, str(address))])
    now = datetime.now(timezone.utc)
    builder = (x509.CertificateBuilder().issuer_name(ca_name)
               .not_valid_before(now - timedelta(minutes=5))
               .not_valid_after(now + timedelta(days=1)))
    ca = (builder.subject_name(ca_name).public_key(ca_key.public_key())
          .serial_number(x509.random_serial_number())
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .sign(ca_key, hashes.SHA256()))
    server = (builder.subject_name(server_name).public_key(server_key.public_key())
              .serial_number(x509.random_serial_number())
              .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
              .add_extension(x509.SubjectAlternativeName([x509.IPAddress(address)]), critical=False)
              .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
              .sign(ca_key, hashes.SHA256()))
    ca_path, cert_path, key_path = (folder / name for name in ('HLS-Lab-CA.crt', 'server.pem', 'server-key.pem'))
    ca_path.write_bytes(ca.public_bytes(serialization.Encoding.DER))
    cert_path.write_bytes(server.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(server_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return ca_path, cert_path, key_path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ip', type=IPv4Address)
    args = parser.parse_args()
    with TemporaryDirectory(prefix='hls-android-') as temp:
        ca, cert, key = create_certificates(Path(temp), args.ip)
        print(f'File chung chi CA cong khai de chep sang Android: {ca}', flush=True)
        print('Giu cua so mo trong luc thu. Dung Ctrl+C va go CA HLS Android Lab Temporary CA sau khi thu.', flush=True)
        lab = Path(__file__).with_name('local_cache_lab.py')
        try:
            return subprocess.call([sys.executable, '-B', '-u', str(lab), '--study', '--lan-ip',
                                    str(args.ip), '--cert', str(cert), '--key', str(key)])
        except KeyboardInterrupt:
            return 130


if __name__ == '__main__':
    sys.exit(main())
