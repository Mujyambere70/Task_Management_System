"""
oidc.py - the sign-in helpers of the first part of TaskFlow 1.4 (Google and Microsoft only).

The launch part of 1.4 moved single sign-on to sso.py, which also knows Apple, Facebook, Yandex and GitHub. This file
only keeps the old names, so older scripts and tests that import oidc still work.
"""

from sso import PROVIDERS, SignInError, b64url, b64url_decode, check_claims, config, enabled, finish, start, verify_jwt  # noqa: F401

SSOError = SignInError


def verify_id_token(cfg, token, nonce, jwks, now=None):
    """Check the signature and the claims of an ID token; return the claims. Only a verified email is accepted."""
    claims = verify_jwt(token, jwks)
    who = check_claims(cfg, claims, nonce, now)
    if not who["verified"]:
        raise SignInError("The email address of this account is not confirmed.")
    return claims

__all__ = ['PROVIDERS','SSOError','b64url','b64url_decode','config','enabled','finish','start','verify_id_token']
