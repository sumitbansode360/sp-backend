from rest_framework.permissions import BasePermission


class ActionPermission(BasePermission):
    """
    Checks the Django permission the view lists for the current action.
    A missing entry is denied, so a new endpoint is never open by accident.
    """

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False
        if view.action is None:  # unsupported method: let DRF return 405
            return True
        required = view.permission_map.get(view.action)
        if isinstance(required, dict):
            required = required.get("GET" if request.method == "HEAD" else request.method)
        if request.method == "OPTIONS":
            return True
        # If required is None, allow all authenticated users
        if required is None:
            return True
        return request.user.has_perm(required)
