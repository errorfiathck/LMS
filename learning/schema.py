from drf_spectacular.extensions import OpenApiAuthenticationExtension

class CookieSessionScheme(OpenApiAuthenticationExtension):
    target_class = "learning.authentication.CsrfEnforcingAuthentication"
    name = "csrfProtectedSessionCookie"

    def get_security_definition(self, auto_schema):
        return {"type": "apiKey", "in": "cookie", "name": "sessionid"}
