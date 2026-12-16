from .services import NotificationService


def active_notifications(request):
    """
    Context processor supplying due unread in-app notifications (notification_time <= now)
    for any authenticated user across all pages (FR27, BR5).
    """
    if request.user.is_authenticated:
        due_notifications = list(NotificationService.get_due_notifications(request.user))
        return {
            'active_notifications': due_notifications,
            'active_notifications_count': len(due_notifications),
        }
    return {
        'active_notifications': [],
        'active_notifications_count': 0,
    }
