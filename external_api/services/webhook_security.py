"""Verificación de firmas HMAC-SHA256 para webhooks nativos de Shopify y WooCommerce."""

from __future__ import annotations

import base64
import hashlib
import hmac

from fastapi import status

from services.exceptions import APIError


def _verify_base64_hmac_sha256(
    *,
    raw_body: bytes,
    provided_signature: str | None,
    secret: str | None,
    platform_name: str,
    header_name: str,
) -> None:
    if not secret or not secret.strip():
        return

    if not provided_signature or not provided_signature.strip():
        raise APIError(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="firma_webhook_invalida",
            message=f"Falta la cabecera '{header_name}' requerida para autenticar el webhook de {platform_name}.",
        )

    digest = hmac.new(secret.strip().encode("utf-8"), raw_body, hashlib.sha256).digest()
    expected = base64.b64encode(digest).decode("ascii")
    if not hmac.compare_digest(provided_signature.strip(), expected):
        raise APIError(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="firma_webhook_invalida",
            message=f"La firma HMAC del webhook de {platform_name} no es válida.",
        )


def verify_shopify_hmac(
    raw_body: bytes,
    signature_header: str | None,
    secret: str | None,
) -> None:
    """Valida `X-Shopify-Hmac-Sha256` cuando `SHOPIFY_WEBHOOK_SECRET` está configurado."""
    _verify_base64_hmac_sha256(
        raw_body=raw_body,
        provided_signature=signature_header,
        secret=secret,
        platform_name="Shopify",
        header_name="X-Shopify-Hmac-Sha256",
    )


def verify_woocommerce_hmac(
    raw_body: bytes,
    signature_header: str | None,
    secret: str | None,
) -> None:
    """Valida `X-WC-Webhook-Signature` cuando `WOOCOMMERCE_WEBHOOK_SECRET` está configurado."""
    _verify_base64_hmac_sha256(
        raw_body=raw_body,
        provided_signature=signature_header,
        secret=secret,
        platform_name="WooCommerce",
        header_name="X-WC-Webhook-Signature",
    )
