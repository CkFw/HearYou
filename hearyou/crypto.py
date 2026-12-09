# ---------------------------------------------------------------- крипто


import hashlib
import hmac
import os
from hearyou.common import IDENT_DIR
def _pair(a, b):
    return "|".join(sorted([a or "", b or ""]))


def room_id(a, b):
    return hashlib.sha256(("hyv1|" + _pair(a, b)).encode("utf-8")).hexdigest()[:20]


def room_key(a, b):
    return hashlib.sha256(("hykey|" + _pair(a, b)).encode("utf-8")).digest()


# -*- coding: utf-8 -*-

# v3.2.5: настоящий E2E — эфемерный Диффи-Хеллман (RFC 3526, группа 14,
# 2048 бит) при первом контакте с пиром. Ключ сессии больше НЕ выводится
# из ников (раньше любой, зная два ника, расшифровывал переписку).
# Секрет чата (настройки) замешивается в ключ и защищает от подмены (MITM).
_KX_P = int(
    "FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74"
    "020BBEA63B139B22514A08798E3404DDEF9519B3CD3A431B302B0A6DF25F1437"
    "4FE1356D6D51C245E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7ED"
    "EE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3DC2007CB8A163BF05"
    "98DA48361C55D39A69163FA8FD24CF5F83655D23DCA3AD961C62F356208552BB"
    "9ED529077096966D670C354E4ABC9804F1746C08CA18217C32905E462E36CE3B"
    "E39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9DE2BCBF695581718"
    "3995497CEA956AE515D2261898FA051015728E5A8AACAA68FFFFFFFFFFFFFFFF", 16)
_KX_G = 2


def kx_pub(priv):
    return pow(_KX_G, priv, _KX_P)


def kx_pack(n):
    return n.to_bytes(256, "big")


def session_key(shared, a, b, secret):
    return hashlib.sha256(
        b"hykey2|" + shared.to_bytes(256, "big")
        + b"|" + _pair(a, b).encode("utf-8")
        + b"|" + str(secret or "").encode("utf-8")).digest()


# v3.2.6: аутентификация ника (TOFU). При первом запуске создаётся случайный
# токен ~/.hearyou_id/auth.key; устройство доказывает владение ником
# «подтверждением» p = HMAC(token, nick), которое ходит в presence и в
# конвертах ретранслятора. Пир запоминает p при первом контакте: если позже
# под ником появится другое p (чужой токен) — подмена видна, пакеты
# блокируются. Скопировать p недостаточно: у подменщика другой id устройства,
# а для чтения сообщений нужен ещё и секрет чата.
AUTH_PATH = os.path.join(IDENT_DIR, "auth.key")
_auth_token_cache = None
_auth_proof_cache = {}


def auth_token():
    global _auth_token_cache
    if _auth_token_cache is not None:
        return _auth_token_cache
    os.makedirs(IDENT_DIR, exist_ok=True)
    try:
        with open(AUTH_PATH, "rb") as fp:
            k = fp.read()
        if len(k) != 32:
            raise ValueError
    except Exception:
        k = os.urandom(32)
        with open(AUTH_PATH, "wb") as fp:
            fp.write(k)
        try:
            os.chmod(AUTH_PATH, 0o600)
        except Exception:
            pass
    _auth_token_cache = k
    return k


def auth_proof(nick):
    nick = str(nick or "")
    p = _auth_proof_cache.get(nick)
    if p is None:
        p = hmac.new(auth_token(), ("hyauth1|" + nick).encode("utf-8"),
                     hashlib.sha256).hexdigest()
        _auth_proof_cache[nick] = p
    return p

