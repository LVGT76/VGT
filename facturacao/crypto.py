"""Assinaturas digitais dos documentos.

Dois mecanismos, conforme o modelo usado:

1. Hash em cadeia (modelo clássico, SAF-T). Texto a assinar, separado por ";":
       InvoiceDate;SystemEntryDate;InvoiceNo;GrossTotal;HashAnterior
   RSA, SHA-1, PKCS#1 v1.5, resultado em Base64 numa só linha (172 caracteres
   com chave de 1024 bits). No documento impresso vão 4 caracteres do hash,
   nas posições 1, 11, 21 e 31, seguidos de "Processado por programa validado
   n.º <certificado>/AGT". Fonte: proposta de regras de validação de sistemas.
   Esse texto é uma PROPOSTA antiga: confirmar se ainda vale no modelo
   de facturação electrónica.

2. JWS RS256 (facturação electrónica, DE 683/25): jwsDocumentSignature (chave
   do emissor, sobre documentNo, taxRegistrationNumber, documentType,
   documentDate, customerTaxID, customerCountry, companyName, documentTotals)
   e jwsSoftwareSignature (chave do produtor, sobre softwareInfoDetail).
   O diploma não descreve a serialização. Usa-se JWS compacto padrão
   (cabeçalho.payload.assinatura em Base64URL). O diploma indica tamanho 256
   para o campo, o que não bate com um JWS compacto: CONFIRMAR em homologação.
"""
import base64
import json
from decimal import Decimal

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

HASH_CONTROL_POSITIONS = (0, 10, 20, 30)   # posições 1.ª, 11.ª, 21.ª e 31.ª


def generate_keypair(bits: int = 2048):
    """Devolve (chave privada PEM, chave pública PEM). A privada nunca sai do produtor."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=bits)
    private = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    public = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return private, public


def _private(pem: bytes):
    return serialization.load_pem_private_key(pem, password=None)


def _public(pem: bytes):
    return serialization.load_pem_public_key(pem)


def _money(value) -> str:
    return f"{Decimal(str(value)):.2f}"


# ---------- 1. Hash em cadeia (modelo clássico) ----------

def hash_message(invoice_date: str, system_entry_date: str, document_no: str, gross_total, previous_hash: str = "") -> str:
    return ";".join([invoice_date, system_entry_date, document_no, _money(gross_total), previous_hash or ""])


def sign_hash(private_pem: bytes, invoice_date: str, system_entry_date: str, document_no: str,
              gross_total, previous_hash: str = "") -> str:
    msg = hash_message(invoice_date, system_entry_date, document_no, gross_total, previous_hash)
    sig = _private(private_pem).sign(msg.encode("utf-8"), padding.PKCS1v15(), hashes.SHA1())
    return base64.b64encode(sig).decode("ascii")


def verify_hash(public_pem: bytes, signature: str, invoice_date: str, system_entry_date: str,
                document_no: str, gross_total, previous_hash: str = "") -> bool:
    msg = hash_message(invoice_date, system_entry_date, document_no, gross_total, previous_hash)
    try:
        _public(public_pem).verify(base64.b64decode(signature), msg.encode("utf-8"), padding.PKCS1v15(), hashes.SHA1())
        return True
    except InvalidSignature:
        return False


def hash_control(signature: str) -> str:
    """4 caracteres a imprimir: posições 1, 11, 21 e 31 do hash."""
    return "".join(signature[i] for i in HASH_CONTROL_POSITIONS)


def print_line(signature: str, validation_number: str) -> str:
    return f"{hash_control(signature)}-Processado por programa validado n.º {validation_number}/AGT"


# ---------- 2. JWS RS256 (facturação electrónica) ----------

def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64url(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _json_default(o):
    if isinstance(o, Decimal):
        return float(o)
    raise TypeError(f"Não serializável: {type(o)}")


def jws_sign(private_pem: bytes, payload: dict) -> str:
    header = _b64url(json.dumps({"alg": "RS256", "typ": "JWT"}, separators=(",", ":")).encode())
    body = _b64url(json.dumps(payload, separators=(",", ":"), ensure_ascii=False, default=_json_default).encode("utf-8"))
    signing_input = f"{header}.{body}".encode("ascii")
    sig = _private(private_pem).sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    return f"{header}.{body}.{_b64url(sig)}"


def jws_verify(public_pem: bytes, token: str):
    """Devolve o payload se a assinatura for válida; caso contrário None."""
    try:
        header, body, sig = token.split(".")
        _public(public_pem).verify(_unb64url(sig), f"{header}.{body}".encode("ascii"), padding.PKCS1v15(), hashes.SHA256())
        return json.loads(_unb64url(body))
    except (InvalidSignature, ValueError):
        return None


# ---------------- chaves privadas cifradas em repouso ----------------

def is_encrypted(pem: bytes) -> bool:
    return b"ENCRYPTED" in pem[:80]


def encrypt_pem(pem: bytes, passphrase: str) -> bytes:
    """Cifra uma chave privada PEM (PKCS#8, AES-256 com scrypt) com a palavra-passe indicada."""
    key = serialization.load_pem_private_key(pem, password=None)
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.BestAvailableEncryption(passphrase.encode()))


def decrypt_pem(pem: bytes, passphrase: str) -> bytes:
    """Devolve a chave em claro (só deve existir em memória). Falha se a palavra-passe estiver errada."""
    key = serialization.load_pem_private_key(pem, password=passphrase.encode() if passphrase else None)
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
