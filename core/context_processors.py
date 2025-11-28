import uuid

def csp_nonce(request):
    """
    Adds a CSP nonce to the request object and context
    """
    request.csp_nonce = getattr(request, 'csp_nonce', uuid.uuid4().hex)
    return {
        'nonce': request.csp_nonce,
    }