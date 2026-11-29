from rest_framework.authentication import SessionAuthentication

class CsrfEnforcingAuthentication(SessionAuthentication):
    """Run Django's CSRF validation for anonymous credential submissions too."""
    def authenticate(self, request):
        self.enforce_csrf(request)
        return None
