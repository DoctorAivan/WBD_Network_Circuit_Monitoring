import secrets

from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.http import HttpResponse, HttpResponseRedirect
from django.utils import timezone as dj_timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt

from onelogin.saml2.auth import OneLogin_Saml2_Auth
from onelogin.saml2.settings import OneLogin_Saml2_Settings
from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.response import Response
from rest_framework.views import APIView

from api.serializers import SignResponseSerializer


def normalize_x509_cert(raw_cert):
    """Strip PEM headers and whitespace from an X.509 certificate string."""
    if not raw_cert:
        return ""
    cleaned_lines = [
        line.strip()
        for line in raw_cert.splitlines()
        if line.strip() and "BEGIN CERTIFICATE" not in line and "END CERTIFICATE" not in line
    ]
    return "".join(cleaned_lines).replace(" ", "")


def get_saml_settings_dict():
    """Build the python3-saml settings dictionary from Django settings."""
    return {
        "strict": settings.SAML_STRICT,
        "debug": settings.DEBUG,
        "sp": {
            "entityId": settings.SAML_SP_ENTITY_ID,
            "assertionConsumerService": {
                "url": settings.SAML_SP_ACS_URL,
                "binding": "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST",
            },
            "NameIDFormat": "urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress",
        },
        "idp": {
            "entityId": settings.OKTA_IDP_ENTITY_ID,
            "singleSignOnService": {
                "url": settings.OKTA_SSO_URL,
                "binding": "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect",
            },
            "x509cert": normalize_x509_cert(settings.OKTA_X509_CERT),
        },
    }


def prepare_django_request(request):
    """Convert a Django request into the format expected by python3-saml."""
    return {
        "https": "on" if request.is_secure() else "off",
        "http_host": request.META.get("HTTP_X_FORWARDED_HOST") or request.get_host(),
        "script_name": request.META.get("PATH_INFO", ""),
        "get_data": request.GET.copy(),
        "post_data": request.POST.copy(),
    }


def extract_first_attr(attributes, candidate_keys, default=""):
    """Return the first non-empty attribute value matching any candidate key."""
    for key in candidate_keys:
        values = attributes.get(key)
        if values:
            return str(values[0]).strip()
    return default


def is_okta_configured():
    """Check whether required Okta IdP settings have been provided."""
    return bool(
        settings.OKTA_IDP_ENTITY_ID
        and settings.OKTA_SSO_URL
        and normalize_x509_cert(settings.OKTA_X509_CERT)
    )


class SamlMetadataView(APIView):
    authentication_classes = []
    permission_classes = []

    def get(self, request):
        saml_settings = OneLogin_Saml2_Settings(
            settings=get_saml_settings_dict(),
            sp_validation_only=True,
        )
        metadata = saml_settings.get_sp_metadata()
        errors = saml_settings.validate_metadata(metadata)
        if errors:
            return Response(
                {"error": "Invalid SAML SP metadata", "details": errors},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        return HttpResponse(content=metadata, content_type="text/xml")


class SamlLoginView(APIView):
    authentication_classes = []
    permission_classes = []

    def get(self, request):
        if not is_okta_configured():
            return Response(
                {"error": "Okta SAML is not configured yet"},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        req = prepare_django_request(request)
        auth = OneLogin_Saml2_Auth(req, old_settings=get_saml_settings_dict())
        return HttpResponseRedirect(auth.login())


@method_decorator(csrf_exempt, name="dispatch")
class SamlAcsView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        if not is_okta_configured():
            return HttpResponseRedirect(f"{settings.FRONTEND_URL}/?sso_error=not_configured")

        req = prepare_django_request(request)
        auth = OneLogin_Saml2_Auth(req, old_settings=get_saml_settings_dict())
        auth.process_response()
        errors = auth.get_errors()

        if errors or not auth.is_authenticated():
            return HttpResponseRedirect(f"{settings.FRONTEND_URL}/?sso_error=auth_failed")

        attributes = auth.get_attributes()
        email = extract_first_attr(
            attributes,
            ["email", "Email", "mail"],
            default=auth.get_nameid() or "",
        ).lower()

        if not email:
            return HttpResponseRedirect(f"{settings.FRONTEND_URL}/?sso_error=missing_email")

        first_name = extract_first_attr(attributes, ["first_name", "firstName", "givenName"])
        last_name = extract_first_attr(attributes, ["last_name", "lastName", "sn"])

        user, created = User.objects.get_or_create(
            username=email,
            defaults={
                "email": email,
                "first_name": first_name or email.split("@")[0],
                "last_name": last_name,
                "is_active": True,
                "is_staff": False,
                "is_superuser": False,
            },
        )

        if created:
            user.set_unusable_password()

        if not user.is_active:
            return HttpResponseRedirect(f"{settings.FRONTEND_URL}/?sso_error=user_inactive")

        if first_name:
            user.first_name = first_name
        if last_name:
            user.last_name = last_name
        user.last_login = dj_timezone.now()
        user.save()

        sso_code = secrets.token_urlsafe(32)
        cache.set(f"saml_sso_code:{sso_code}", user.id, timeout=60)

        return HttpResponseRedirect(f"{settings.FRONTEND_URL}/sso-callback?code={sso_code}")


class SamlExchangeView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        code = str(request.data.get("code", "")).strip()
        if not code:
            return Response({"error": "Missing SSO code"}, status=status.HTTP_400_BAD_REQUEST)

        cache_key = f"saml_sso_code:{code}"
        user_id = cache.get(cache_key)
        if not user_id:
            return Response({"error": "Invalid or expired SSO code"}, status=status.HTTP_400_BAD_REQUEST)

        cache.delete(cache_key)

        try:
            user = User.objects.get(id=user_id, is_active=True)
        except User.DoesNotExist:
            return Response({"error": "User not found"}, status=status.HTTP_403_FORBIDDEN)

        token, _ = Token.objects.get_or_create(user=user)
        full_name = f"{user.first_name} {user.last_name}".strip()
        response_payload = {
            "id": user.id,
            "name": full_name or user.email,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "token": token.key,
        }
        return Response(SignResponseSerializer(response_payload).data, status=status.HTTP_200_OK)
